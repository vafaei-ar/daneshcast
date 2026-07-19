import logging
from pathlib import Path

from daneshcast.domain import LearningResult, SourceReference
from daneshcast.jobs import Job, JobState
from daneshcast.telegram_app import (
    _RedactingFormatter,
    _result_from_job,
    _source_chunks,
)


def test_source_messages_are_numbered_and_chunked() -> None:
    result = LearningResult(
        notebook_id="notebook",
        notebook_title="title",
        audio_path=Path("audio.m4a"),
        lesson_path=Path("lesson.md"),
        research_path=Path("research.md"),
        sources_path=Path("sources.json"),
        sources=(
            SourceReference(number=1, title="First", url="https://example.com/1"),
            SourceReference(number=2, title="Second", url="https://example.com/2"),
        ),
    )

    chunks = _source_chunks(result, limit=80)

    assert len(chunks) == 2
    assert "[1] First" in chunks[0]
    assert "[2] Second" in chunks[1]


def test_completed_job_can_restore_artifacts(tmp_path: Path) -> None:
    audio = tmp_path / "podcast.m4a"
    lesson = tmp_path / "lesson.md"
    sources = tmp_path / "sources.json"
    audio.write_bytes(b"audio")
    lesson.write_text("lesson", encoding="utf-8")
    sources.write_text(
        '[{"number": 1, "title": "Source", "url": "https://example.com"}]',
        encoding="utf-8",
    )
    job = Job(
        id="job",
        telegram_user_id=1,
        telegram_chat_id=2,
        topic="topic",
        research_mode="fast",
        audio_length="short",
        state=JobState.COMPLETED,
        progress="Delivered",
        status_message_id=3,
        notebook_id="notebook",
        research_task_id="research",
        research_imported=True,
        lesson_created=True,
        audio_task_id="audio",
        audio_path=str(audio),
        lesson_path=str(lesson),
        sources_path=str(sources),
        error=None,
        created_at="now",
        updated_at="now",
    )

    result = _result_from_job(job)

    assert result.audio_path == audio
    assert result.sources[0].number == 1


def test_log_formatter_redacts_telegram_bot_tokens() -> None:
    formatter = _RedactingFormatter("%(message)s")
    record = logging.LogRecord(
        name="test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="request failed at https://api.telegram.org/bot123456:secret_TOKEN/getMe",
        args=(),
        exc_info=None,
    )

    rendered = formatter.format(record)

    assert "secret_TOKEN" not in rendered
    assert "bot[REDACTED]" in rendered
