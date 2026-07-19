from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from daneshcast.domain import LearningRequest, ResumeState
from daneshcast.providers.notebooklm import NotebookLMBackend


class FakeResearch:
    async def start(self, notebook_id, query, *, source, mode):
        return SimpleNamespace(task_id="research-1")

    async def wait_for_completion(self, notebook_id, *, task_id, timeout, initial_interval):
        return SimpleNamespace(
            task_id=task_id,
            status="completed",
            report="# Research report",
            summary="summary",
            sources=(
                SimpleNamespace(title="Source A", url="https://example.com/a"),
                SimpleNamespace(title="Source B", url="https://example.com/b"),
            ),
        )

    async def import_sources(self, notebook_id, task_id, sources):
        return [{"id": "source-1", "title": sources[0].title}]


class FakeArtifacts:
    async def wait_for_completion(self, notebook_id, task_id, *, timeout, initial_interval):
        return SimpleNamespace(is_complete=True, status="completed")

    async def download_audio(self, notebook_id, output_path):
        Path(output_path).write_bytes(b"fake mp3")
        return output_path


class FakeClient:
    def __init__(self):
        self.notebooks = SimpleNamespace(
            create=self.create_notebook,
            get=self.get_notebook,
        )
        self.research = FakeResearch()
        self.chat = SimpleNamespace(ask=self.ask)
        self.sources = SimpleNamespace(list=self.list_sources)
        self.artifacts = FakeArtifacts()

    async def create_notebook(self, title):
        return SimpleNamespace(id="notebook-1")

    async def get_notebook(self, notebook_id):
        return SimpleNamespace(id=notebook_id)

    async def ask(self, notebook_id, prompt):
        return SimpleNamespace(
            answer="درس فارسی [115]",
            references=[SimpleNamespace(citation_number=115, source_id="source-1")],
        )

    async def list_sources(self, notebook_id):
        return [
            SimpleNamespace(
                id="source-1",
                title="Source A",
                url="https://example.com/a",
            )
        ]


class FakeClientWithoutStructuredReferences(FakeClient):
    async def ask(self, notebook_id, prompt):
        return SimpleNamespace(
            answer="درس فارسی [۱۱۵، ۱۳۰]",
            references=[],
        )


@pytest.mark.asyncio
async def test_backend_writes_normalized_artifacts(tmp_path, monkeypatch) -> None:
    @asynccontextmanager
    async def client_factory():
        yield FakeClient()

    backend = NotebookLMBackend(client_factory=client_factory)

    async def fake_generate_audio(client, notebook_id, request):
        return SimpleNamespace(task_id="audio-1")

    monkeypatch.setattr(backend, "_generate_audio", fake_generate_audio)

    result = await backend.create(
        LearningRequest(topic="آزمون", output_dir=tmp_path, max_sources=1)
    )

    assert result.notebook_id == "notebook-1"
    assert result.audio_path.name == "podcast-fa.m4a"
    assert result.audio_path.read_bytes() == b"fake mp3"
    assert result.lesson_path.read_text(encoding="utf-8") == "درس فارسی [1]\n"
    assert result.research_path.read_text(encoding="utf-8") == "# Research report\n"
    assert len(result.sources) == 1
    assert '"number": 1' in result.sources_path.read_text(encoding="utf-8")
    assert '"https://example.com/a"' in result.sources_path.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_backend_falls_back_to_bibliography(tmp_path, monkeypatch) -> None:
    @asynccontextmanager
    async def client_factory():
        yield FakeClientWithoutStructuredReferences()

    backend = NotebookLMBackend(client_factory=client_factory)

    async def fake_generate_audio(client, notebook_id, request):
        return SimpleNamespace(task_id="audio-1")

    monkeypatch.setattr(backend, "_generate_audio", fake_generate_audio)
    result = await backend.create(
        LearningRequest(topic="آزمون", output_dir=tmp_path, max_sources=1)
    )

    assert result.lesson_path.read_text(encoding="utf-8") == "درس فارسی\n"
    assert len(result.sources) == 1


@pytest.mark.asyncio
async def test_backend_resumes_saved_lesson_and_audio_task(tmp_path, monkeypatch) -> None:
    client = FakeClient()

    @asynccontextmanager
    async def client_factory():
        yield client

    (tmp_path / "lesson-fa.md").write_text("saved lesson\n", encoding="utf-8")
    (tmp_path / "sources.json").write_text(
        '[{"number": 1, "title": "Source A", "url": "https://example.com/a"}]',
        encoding="utf-8",
    )
    backend = NotebookLMBackend(client_factory=client_factory)

    async def fail_if_generating(*args, **kwargs):
        raise AssertionError("audio generation should not be restarted")

    monkeypatch.setattr(backend, "_generate_audio", fail_if_generating)
    result = await backend.create(
        LearningRequest(topic="آزمون", output_dir=tmp_path),
        resume=ResumeState(
            notebook_id="notebook-1",
            research_task_id="research-1",
            research_imported=True,
            lesson_created=True,
            audio_task_id="audio-1",
        ),
    )

    assert result.lesson_path.read_text(encoding="utf-8") == "saved lesson\n"
    assert result.audio_path.is_file()
