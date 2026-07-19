"""NotebookLM-backed research and podcast generation."""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Any, Protocol

from daneshcast.citations import bibliography_fallback, normalize_citations
from daneshcast.domain import (
    LearningRequest,
    LearningResult,
    ResumeState,
    SourceReference,
)

ProgressCallback = Callable[[str], None]
CheckpointCallback = Callable[[str, object], Awaitable[None]]


class ClientFactory(Protocol):
    def __call__(self) -> AbstractAsyncContextManager[Any]: ...


class NotebookLMBackendError(RuntimeError):
    """Raised when NotebookLM returns a non-successful terminal result."""


class NotebookLMBackend:
    """Create one researched Persian lesson and podcast in NotebookLM."""

    def __init__(
        self,
        *,
        client_factory: ClientFactory | None = None,
        profile: str | None = None,
        progress: ProgressCallback | None = None,
        checkpoint: CheckpointCallback | None = None,
    ) -> None:
        self._client_factory = client_factory or self._default_client_factory(profile)
        self._progress = progress or (lambda _message: None)
        self._checkpoint_callback = checkpoint

    async def create(
        self,
        request: LearningRequest,
        *,
        resume: ResumeState | None = None,
    ) -> LearningResult:
        resume = resume or ResumeState()
        output_dir = request.output_dir.expanduser().resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        notebook_title = request.notebook_title or _notebook_title(request.topic)
        lesson_path = output_dir / "lesson-fa.md"
        research_path = output_dir / "research.md"
        sources_path = output_dir / "sources.json"
        audio_path = output_dir / "podcast-fa.m4a"

        async with self._client_factory() as client:
            if resume.notebook_id:
                notebook_id = resume.notebook_id
                self._progress("Resuming existing NotebookLM notebook")
                await client.notebooks.get(notebook_id)
            else:
                self._progress("Creating NotebookLM notebook")
                notebook = await client.notebooks.create(notebook_title)
                notebook_id = notebook.id
                await self._checkpoint("notebook_id", notebook_id)

            research = None
            if resume.research_imported:
                self._progress("Reusing imported research sources")
            else:
                self._progress(f"Running {request.research_mode} web research")
                research_task_id = resume.research_task_id
                if research_task_id is None:
                    research_start = await client.research.start(
                        notebook_id,
                        request.topic,
                        source="web",
                        mode=request.research_mode,
                    )
                    research_task_id = research_start.task_id
                    await self._checkpoint("research_task_id", research_task_id)
                research = await client.research.wait_for_completion(
                    notebook_id,
                    task_id=research_task_id,
                    timeout=1800,
                    initial_interval=5,
                )
                if research.status != "completed":
                    raise NotebookLMBackendError(
                        f"research ended with status {research.status!s}"
                    )

                selected_sources = list(research.sources)[: request.max_sources]
                if not selected_sources:
                    raise NotebookLMBackendError(
                        "research completed without usable sources"
                    )

                self._progress(f"Importing {len(selected_sources)} research sources")
                await client.research.import_sources(
                    notebook_id,
                    research.task_id,
                    selected_sources,
                )
                await self._checkpoint("research_imported", True)

            imported_sources = await client.sources.list(notebook_id)
            if resume.lesson_created and lesson_path.is_file() and sources_path.is_file():
                self._progress("Reusing the saved Persian lesson")
                references = _load_sources(sources_path)
            else:
                self._progress("Writing the Persian lesson")
                lesson = await client.chat.ask(
                    notebook_id,
                    _lesson_prompt(request.topic),
                )
                sources_by_id = {source.id: source for source in imported_sources}
                if lesson.references:
                    normalized_lesson, references = normalize_citations(
                        lesson.answer,
                        lesson.references,
                        sources_by_id,
                    )
                else:
                    normalized_lesson, references = bibliography_fallback(
                        lesson.answer,
                        imported_sources,
                    )
                lesson_path.write_text(normalized_lesson + "\n", encoding="utf-8")
                research_path.write_text(
                    _research_markdown(research), encoding="utf-8"
                )
                _write_sources(sources_path, references)
                await self._checkpoint("lesson_created", True)

            self._progress("Generating the Persian Audio Overview")
            audio_task_id = resume.audio_task_id
            if audio_task_id is None:
                audio_status = await self._generate_audio(client, notebook_id, request)
                if audio_status is None:
                    raise NotebookLMBackendError(
                        "NotebookLM did not create an audio task"
                    )
                audio_task_id = audio_status.task_id
                await self._checkpoint("audio_task_id", audio_task_id)
            final_audio = await client.artifacts.wait_for_completion(
                notebook_id,
                audio_task_id,
                timeout=1200,
                initial_interval=5,
            )
            if not final_audio.is_complete:
                raise NotebookLMBackendError(
                    f"audio generation ended with status {final_audio.status!s}"
                )

            self._progress("Downloading the podcast")
            # NotebookLM currently returns AAC audio in an M4A/MP4 container.
            # Use the truthful extension; Telegram accepts M4A audio directly.
            if audio_path.is_file():
                downloaded_path = str(audio_path)
            else:
                downloaded_path = await client.artifacts.download_audio(
                    notebook_id,
                    str(audio_path),
                )

        self._progress("Done")
        return LearningResult(
            notebook_id=notebook_id,
            notebook_title=notebook_title,
            audio_path=Path(downloaded_path).resolve(),
            lesson_path=lesson_path,
            research_path=research_path,
            sources_path=sources_path,
            sources=references,
        )

    async def _checkpoint(self, field: str, value: object) -> None:
        if self._checkpoint_callback is not None:
            await self._checkpoint_callback(field, value)

    async def _generate_audio(
        self,
        client: Any,
        notebook_id: str,
        request: LearningRequest,
    ) -> Any:
        from notebooklm import AudioFormat, AudioLength
        from notebooklm.artifacts import with_rate_limit_retry

        formats = {
            "deep-dive": AudioFormat.DEEP_DIVE,
            "brief": AudioFormat.BRIEF,
            "critique": AudioFormat.CRITIQUE,
            "debate": AudioFormat.DEBATE,
        }
        lengths = {
            "short": AudioLength.SHORT,
            "default": AudioLength.DEFAULT,
            "long": AudioLength.LONG,
        }
        return await with_rate_limit_retry(
            lambda: client.artifacts.generate_audio(
                notebook_id,
                instructions=_audio_prompt(request.topic),
                audio_format=formats[request.audio_format],
                audio_length=lengths[request.audio_length],
                language=request.language,
            ),
            max_retries=2,
            initial_delay=30,
            max_delay=120,
        )

    @staticmethod
    def _default_client_factory(profile: str | None) -> ClientFactory:
        def factory() -> AbstractAsyncContextManager[Any]:
            from notebooklm import NotebookLMClient

            return NotebookLMClient.from_storage(profile=profile)

        return factory


def _notebook_title(topic: str) -> str:
    compact = re.sub(r"\s+", " ", topic).strip()
    return f"DaneshCast — {compact[:80]}"


def _lesson_prompt(topic: str) -> str:
    return f"""
بر اساس تمام منابع این دفتر، یک درس جامع و روان به زبان فارسی دربارهٔ موضوع زیر بنویس:

{topic}

مخاطب هیچ دانش تخصصی قبلی ندارد. از مثال‌های ملموس استفاده کن، اصطلاحات مهم انگلیسی
را در نخستین کاربرد داخل پرانتز بیاور، میان واقعیت و اختلاف‌نظر تمایز بگذار، و ارجاع‌های
منابع را حفظ کن. متن را با یک خلاصهٔ کوتاه و سپس بخش‌بندی روشن ارائه بده.
""".strip()


def _audio_prompt(topic: str) -> str:
    return f"""
یک گفت‌وگوی آموزشی طبیعی و جذاب برای مخاطب فارسی‌زبان دربارهٔ «{topic}» بساز.
فرض کن شنونده دانش تخصصی قبلی ندارد. موضوع را قدم‌به‌قدم، با مثال‌های روزمره و بدون
ترجمهٔ تحت‌اللفظی توضیح بده. نکات نامطمئن یا مورد اختلاف را صریح بیان کن.
""".strip()


def _research_markdown(research: Any) -> str:
    if research is None:
        return "Research sources were imported in an earlier session.\n"
    content = research.report or research.summary or "No research report was returned."
    return content.strip() + "\n"


def _write_sources(path: Path, references: tuple[SourceReference, ...]) -> None:
    path.write_text(
        json.dumps(
            [
                {
                    "number": source.number,
                    "title": source.title,
                    "url": source.url,
                }
                for source in references
            ],
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _load_sources(path: Path) -> tuple[SourceReference, ...]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return tuple(
        SourceReference(
            number=int(source["number"]),
            title=str(source["title"]),
            url=str(source["url"]),
        )
        for source in payload
    )
