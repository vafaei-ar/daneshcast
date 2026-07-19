from pathlib import Path

import pytest

from daneshcast.jobs import JobRepository, JobState


@pytest.mark.asyncio
async def test_job_lifecycle_is_persisted(tmp_path: Path) -> None:
    repository = JobRepository(tmp_path / "jobs.sqlite3")
    await repository.initialize()

    job = await repository.create(
        telegram_user_id=123,
        telegram_chat_id=456,
        topic="dementia",
    )
    assert job.state is JobState.QUEUED
    assert await repository.has_active_job(123)

    await repository.set_running(job.id, "Researching")
    await repository.set_completed(
        job.id,
        notebook_id="notebook-1",
        audio_path="podcast.m4a",
        lesson_path="lesson.md",
        sources_path="sources.json",
    )

    saved = await repository.get(job.id)
    assert saved is not None
    assert saved.state is JobState.COMPLETED
    assert saved.notebook_id == "notebook-1"
    assert not await repository.has_active_job(123)


@pytest.mark.asyncio
async def test_interrupted_job_is_requeued_with_checkpoints(tmp_path: Path) -> None:
    repository = JobRepository(tmp_path / "jobs.sqlite3")
    await repository.initialize()
    job = await repository.create(
        telegram_user_id=123,
        telegram_chat_id=456,
        topic="test",
    )
    await repository.set_running(job.id, "Generating audio")
    await repository.set_checkpoint(job.id, "notebook_id", "notebook-1")
    await repository.set_checkpoint(job.id, "audio_task_id", "audio-1")

    assert await repository.recover_interrupted() == 1
    saved = await repository.get(job.id)
    assert saved is not None
    assert saved.state is JobState.QUEUED
    assert saved.notebook_id == "notebook-1"
    assert saved.audio_task_id == "audio-1"
    assert "restart" in saved.progress.lower()


@pytest.mark.asyncio
async def test_retry_preserves_provider_checkpoints(tmp_path: Path) -> None:
    repository = JobRepository(tmp_path / "jobs.sqlite3")
    await repository.initialize()
    job = await repository.create(
        telegram_user_id=7,
        telegram_chat_id=8,
        topic="retry topic",
    )
    await repository.set_checkpoint(job.id, "notebook_id", "notebook")
    await repository.set_checkpoint(job.id, "audio_task_id", "audio-task")
    await repository.set_failed(job.id, "temporary failure")

    assert await repository.requeue_for_retry(job.id) is True
    restored = await repository.get(job.id)

    assert restored is not None
    assert restored.state is JobState.QUEUED
    assert restored.notebook_id == "notebook"
    assert restored.audio_task_id == "audio-task"
    assert restored.error is None
    assert await repository.requeue_for_retry(job.id) is False
