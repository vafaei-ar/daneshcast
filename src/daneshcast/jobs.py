"""Durable SQLite job records for Telegram requests."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

import aiosqlite

from daneshcast.domain import AudioLengthName, ResearchMode


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class Job:
    id: str
    telegram_user_id: int
    telegram_chat_id: int
    topic: str
    research_mode: ResearchMode
    audio_length: AudioLengthName
    state: JobState
    progress: str
    status_message_id: int | None
    notebook_id: str | None
    research_task_id: str | None
    research_imported: bool
    lesson_created: bool
    audio_task_id: str | None
    audio_path: str | None
    lesson_path: str | None
    sources_path: str | None
    error: str | None
    created_at: str
    updated_at: str


class JobRepository:
    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path

    async def initialize(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.database_path) as database:
            await database.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    telegram_user_id INTEGER NOT NULL,
                    telegram_chat_id INTEGER NOT NULL,
                    topic TEXT NOT NULL,
                    research_mode TEXT NOT NULL,
                    audio_length TEXT NOT NULL,
                    state TEXT NOT NULL,
                    progress TEXT NOT NULL,
                    status_message_id INTEGER,
                    notebook_id TEXT,
                    research_task_id TEXT,
                    research_imported INTEGER NOT NULL DEFAULT 0,
                    lesson_created INTEGER NOT NULL DEFAULT 0,
                    audio_task_id TEXT,
                    audio_path TEXT,
                    lesson_path TEXT,
                    sources_path TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            await _migrate_columns(database)
            await database.execute(
                """
                CREATE INDEX IF NOT EXISTS jobs_user_created
                ON jobs (telegram_user_id, created_at DESC)
                """
            )
            await database.commit()

    async def create(
        self,
        *,
        telegram_user_id: int,
        telegram_chat_id: int,
        topic: str,
        research_mode: ResearchMode = "fast",
        audio_length: AudioLengthName = "short",
    ) -> Job:
        now = _now()
        job = Job(
            id=str(uuid.uuid4()),
            telegram_user_id=telegram_user_id,
            telegram_chat_id=telegram_chat_id,
            topic=topic,
            research_mode=research_mode,
            audio_length=audio_length,
            state=JobState.QUEUED,
            progress="Waiting in the local queue",
            status_message_id=None,
            notebook_id=None,
            research_task_id=None,
            research_imported=False,
            lesson_created=False,
            audio_task_id=None,
            audio_path=None,
            lesson_path=None,
            sources_path=None,
            error=None,
            created_at=now,
            updated_at=now,
        )
        async with aiosqlite.connect(self.database_path) as database:
            await database.execute(
                """
                INSERT INTO jobs (
                    id, telegram_user_id, telegram_chat_id, topic,
                    research_mode, audio_length, state, progress,
                    status_message_id, notebook_id, research_task_id,
                    research_imported, lesson_created, audio_task_id,
                    audio_path, lesson_path, sources_path, error,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                _job_values(job),
            )
            await database.commit()
        return job

    async def get(self, job_id: str) -> Job | None:
        return await self._fetch_one("SELECT * FROM jobs WHERE id = ?", (job_id,))

    async def latest_for_user(self, telegram_user_id: int) -> Job | None:
        return await self._fetch_one(
            """
            SELECT * FROM jobs WHERE telegram_user_id = ?
            ORDER BY created_at DESC LIMIT 1
            """,
            (telegram_user_id,),
        )

    async def has_active_job(self, telegram_user_id: int) -> bool:
        async with aiosqlite.connect(self.database_path) as database:
            cursor = await database.execute(
                """
                SELECT 1 FROM jobs
                WHERE telegram_user_id = ? AND state IN (?, ?)
                LIMIT 1
                """,
                (telegram_user_id, JobState.QUEUED, JobState.RUNNING),
            )
            return await cursor.fetchone() is not None

    async def queued(self) -> list[Job]:
        return await self._fetch_all(
            "SELECT * FROM jobs WHERE state = ? ORDER BY created_at",
            (JobState.QUEUED,),
        )

    async def set_status_message(self, job_id: str, message_id: int) -> None:
        await self._update(job_id, status_message_id=message_id)

    async def set_running(self, job_id: str, progress: str) -> None:
        await self._update(
            job_id,
            state=JobState.RUNNING,
            progress=progress,
            error=None,
        )

    async def set_progress(self, job_id: str, progress: str) -> None:
        await self._update(job_id, progress=progress)

    async def set_checkpoint(self, job_id: str, field: str, value: object) -> None:
        allowed = {
            "notebook_id",
            "research_task_id",
            "research_imported",
            "lesson_created",
            "audio_task_id",
        }
        if field not in allowed:
            raise ValueError(f"unsupported checkpoint field: {field}")
        await self._update(job_id, **{field: value})

    async def set_completed(
        self,
        job_id: str,
        *,
        notebook_id: str,
        audio_path: str,
        lesson_path: str,
        sources_path: str,
    ) -> None:
        await self._update(
            job_id,
            state=JobState.COMPLETED,
            progress="Delivered",
            notebook_id=notebook_id,
            audio_path=audio_path,
            lesson_path=lesson_path,
            sources_path=sources_path,
            error=None,
        )

    async def set_failed(self, job_id: str, error: str) -> None:
        await self._update(
            job_id,
            state=JobState.FAILED,
            progress="Failed",
            error=error[:1000],
        )

    async def set_cancelled(self, job_id: str) -> None:
        await self._update(
            job_id,
            state=JobState.CANCELLED,
            progress="Cancelled locally",
            error=None,
        )

    async def requeue_for_retry(self, job_id: str) -> bool:
        """Requeue a terminal job without discarding its provider checkpoints."""

        async with aiosqlite.connect(self.database_path) as database:
            cursor = await database.execute(
                """
                UPDATE jobs
                SET state = ?, progress = ?, error = ?, updated_at = ?
                WHERE id = ? AND state IN (?, ?)
                """,
                (
                    JobState.QUEUED,
                    "Queued for checkpoint retry",
                    None,
                    _now(),
                    job_id,
                    JobState.FAILED,
                    JobState.CANCELLED,
                ),
            )
            await database.commit()
            return cursor.rowcount == 1

    async def recover_interrupted(self) -> int:
        """Requeue in-flight jobs so saved NotebookLM task IDs can resume."""

        async with aiosqlite.connect(self.database_path) as database:
            cursor = await database.execute(
                """
                UPDATE jobs
                SET state = ?, progress = ?, error = ?, updated_at = ?
                WHERE state = ?
                """,
                (
                    JobState.QUEUED,
                    "Recovered after application restart",
                    None,
                    _now(),
                    JobState.RUNNING,
                ),
            )
            await database.commit()
            return cursor.rowcount

    async def _update(self, job_id: str, **values: object) -> None:
        if not values:
            return
        values["updated_at"] = _now()
        assignments = ", ".join(f"{column} = ?" for column in values)
        parameters = [*values.values(), job_id]
        async with aiosqlite.connect(self.database_path) as database:
            await database.execute(
                f"UPDATE jobs SET {assignments} WHERE id = ?",  # noqa: S608
                parameters,
            )
            await database.commit()

    async def _fetch_one(self, query: str, parameters: tuple[object, ...]) -> Job | None:
        rows = await self._fetch_all(query, parameters)
        return rows[0] if rows else None

    async def _fetch_all(self, query: str, parameters: tuple[object, ...]) -> list[Job]:
        async with aiosqlite.connect(self.database_path) as database:
            database.row_factory = aiosqlite.Row
            cursor = await database.execute(query, parameters)
            return [_job_from_row(row) for row in await cursor.fetchall()]


def _job_from_row(row: aiosqlite.Row) -> Job:
    return Job(
        id=row["id"],
        telegram_user_id=row["telegram_user_id"],
        telegram_chat_id=row["telegram_chat_id"],
        topic=row["topic"],
        research_mode=row["research_mode"],
        audio_length=row["audio_length"],
        state=JobState(row["state"]),
        progress=row["progress"],
        status_message_id=row["status_message_id"],
        notebook_id=row["notebook_id"],
        research_task_id=row["research_task_id"],
        research_imported=bool(row["research_imported"]),
        lesson_created=bool(row["lesson_created"]),
        audio_task_id=row["audio_task_id"],
        audio_path=row["audio_path"],
        lesson_path=row["lesson_path"],
        sources_path=row["sources_path"],
        error=row["error"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _job_values(job: Job) -> tuple[object, ...]:
    return (
        job.id,
        job.telegram_user_id,
        job.telegram_chat_id,
        job.topic,
        job.research_mode,
        job.audio_length,
        job.state,
        job.progress,
        job.status_message_id,
        job.notebook_id,
        job.research_task_id,
        int(job.research_imported),
        int(job.lesson_created),
        job.audio_task_id,
        job.audio_path,
        job.lesson_path,
        job.sources_path,
        job.error,
        job.created_at,
        job.updated_at,
    )


def _now() -> str:
    return datetime.now(UTC).isoformat()


async def _migrate_columns(database: aiosqlite.Connection) -> None:
    cursor = await database.execute("PRAGMA table_info(jobs)")
    existing = {row[1] for row in await cursor.fetchall()}
    migrations = {
        "research_task_id": "TEXT",
        "research_imported": "INTEGER NOT NULL DEFAULT 0",
        "lesson_created": "INTEGER NOT NULL DEFAULT 0",
        "audio_task_id": "TEXT",
    }
    for column, definition in migrations.items():
        if column not in existing:
            await database.execute(
                f"ALTER TABLE jobs ADD COLUMN {column} {definition}"  # noqa: S608
            )
