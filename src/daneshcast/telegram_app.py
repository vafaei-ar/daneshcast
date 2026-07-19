"""Private local Telegram bot and single-worker job queue."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
from contextlib import suppress
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import FSInputFile, Message
from pydantic import ValidationError

from daneshcast.config import Settings
from daneshcast.domain import (
    LearningRequest,
    LearningResult,
    ResumeState,
    SourceReference,
)
from daneshcast.jobs import Job, JobRepository, JobState
from daneshcast.providers import NotebookLMBackend

logger = logging.getLogger(__name__)
_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_TELEGRAM_TOKEN_PATTERN = re.compile(r"bot\d+:[A-Za-z0-9_-]+", re.IGNORECASE)


class _RedactingFormatter(logging.Formatter):
    """Remove Telegram bot tokens from fully rendered log records."""

    def format(self, record: logging.LogRecord) -> str:
        return _TELEGRAM_TOKEN_PATTERN.sub("bot[REDACTED]", super().format(record))


def build_router(
    settings: Settings,
    repository: JobRepository,
    job_queue: asyncio.Queue[str],
    active_tasks: dict[str, asyncio.Task[None]],
) -> Router:
    router = Router(name="daneshcast")

    @router.message(CommandStart())
    async def start(message: Message) -> None:
        if not _is_allowed(message, settings):
            await _deny(message)
            return
        await message.answer(
            "سلام! من دانش‌کست هستم. موضوعی بفرست تا درباره‌اش تحقیق کنم و یک "
            "پادکست فارسی بسازم.\n\n"
            "حالت کم‌مصرف: /learn موضوع\n"
            "تحقیق عمیق‌تر: /deep موضوع\n"
            "وضعیت آخرین درخواست: /status\n"
            "تلاش دوباره: /retry | لغو محلی: /cancel"
        )

    @router.message(Command("help"))
    async def help_message(message: Message) -> None:
        if not _is_allowed(message, settings):
            await _deny(message)
            return
        await message.answer(
            "موضوع را مستقیماً بفرست یا از /learn استفاده کن. این حالت تحقیق سریع "
            "و فایل صوتی کوتاه می‌سازد. /deep از سهمیه محدود Deep Research و صوت "
            "استاندارد استفاده می‌کند. در هر زمان فقط یک درخواست فعال مجاز است."
        )

    @router.message(Command("status"))
    async def status(message: Message) -> None:
        if not _is_allowed(message, settings):
            await _deny(message)
            return
        user_id = _user_id(message)
        job = await repository.latest_for_user(user_id)
        if job is None:
            await message.answer("هنوز درخواستی ثبت نشده است.")
            return
        detail = f"\nخطا: {job.error}" if job.error else ""
        await message.answer(
            f"وضعیت: {job.state.value}\nمرحله: {job.progress}\nموضوع: {job.topic}{detail}"
        )

    @router.message(Command("resend"))
    async def resend(message: Message) -> None:
        if not _is_allowed(message, settings):
            await _deny(message)
            return
        job = await repository.latest_for_user(_user_id(message))
        if job is None or job.state is not JobState.COMPLETED:
            await message.answer("آخرین درخواست کامل‌شده‌ای برای ارسال دوباره پیدا نشد.")
            return
        try:
            result = _result_from_job(job)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("Could not restore job artifacts: %s", exc)
            await message.answer("فایل‌های آخرین درخواست روی این دستگاه کامل نیستند.")
            return
        await _deliver(bot=message.bot, job=job, result=result)
        await message.answer("فایل‌های آخرین درخواست دوباره ارسال شدند.")

    @router.message(Command("retry"))
    async def retry(message: Message) -> None:
        if not _is_allowed(message, settings):
            await _deny(message)
            return
        user_id = _user_id(message)
        if await repository.has_active_job(user_id):
            await message.answer("یک درخواست فعال داری؛ ابتدا آن را تمام یا لغو کن.")
            return
        previous = await repository.latest_for_user(user_id)
        if previous is None or previous.state not in {
            JobState.FAILED,
            JobState.CANCELLED,
        }:
            await message.answer("درخواست ناموفق یا لغوشده‌ای برای تلاش دوباره نیست.")
            return
        if not await repository.requeue_for_retry(previous.id):
            await message.answer("وضعیت درخواست تغییر کرده؛ دوباره /status را بررسی کن.")
            return
        status_message = await message.answer(
            "تلاش دوباره با استفاده از مراحل ذخیره‌شده در صف قرار گرفت."
        )
        await repository.set_status_message(previous.id, status_message.message_id)
        await job_queue.put(previous.id)

    @router.message(Command("cancel"))
    async def cancel(message: Message) -> None:
        if not _is_allowed(message, settings):
            await _deny(message)
            return
        job = await repository.latest_for_user(_user_id(message))
        if job is None or job.state not in {JobState.QUEUED, JobState.RUNNING}:
            await message.answer("درخواست فعالی برای لغو وجود ندارد.")
            return
        task = active_tasks.get(job.id)
        if task is not None:
            task.cancel()
        else:
            await repository.set_cancelled(job.id)
        await message.answer(
            "پردازش محلی لغو شد. اگر NotebookLM ساخت فایل را آغاز کرده باشد، ممکن "
            "است آن کار در حساب گوگل ادامه پیدا کند."
        )

    @router.message(Command("learn"))
    async def learn(message: Message) -> None:
        if not _is_allowed(message, settings):
            await _deny(message)
            return
        topic = _command_argument(message)
        if not topic:
            await message.answer("بعد از /learn موضوع را بنویس.")
            return
        await _submit(
            message,
            topic,
            settings=settings,
            repository=repository,
            job_queue=job_queue,
            research_mode="fast",
            audio_length="short",
        )

    @router.message(Command("deep"))
    async def deep(message: Message) -> None:
        if not _is_allowed(message, settings):
            await _deny(message)
            return
        topic = _command_argument(message)
        if not topic:
            await message.answer("بعد از /deep موضوع را بنویس.")
            return
        await _submit(
            message,
            topic,
            settings=settings,
            repository=repository,
            job_queue=job_queue,
            research_mode="deep",
            audio_length="default",
        )

    @router.message(F.text)
    async def plain_text(message: Message) -> None:
        topic = (message.text or "").strip()
        if topic.startswith("/"):
            return
        await _submit(
            message,
            topic,
            settings=settings,
            repository=repository,
            job_queue=job_queue,
            research_mode="fast",
            audio_length="short",
        )

    return router


async def _submit(
    message: Message,
    topic: str,
    *,
    settings: Settings,
    repository: JobRepository,
    job_queue: asyncio.Queue[str],
    research_mode: str,
    audio_length: str,
) -> None:
    if not _is_allowed(message, settings):
        await _deny(message)
        return
    topic = topic.strip()
    if not 3 <= len(topic) <= 2000:
        await message.answer("موضوع باید بین ۳ تا ۲۰۰۰ نویسه باشد.")
        return
    user_id = _user_id(message)
    if await repository.has_active_job(user_id):
        await message.answer("یک درخواست فعال داری. برای دیدن آن /status را بزن.")
        return

    job = await repository.create(
        telegram_user_id=user_id,
        telegram_chat_id=message.chat.id,
        topic=topic,
        research_mode=research_mode,
        audio_length=audio_length,
    )
    status_message = await message.answer(
        "درخواست ثبت شد و در صف محلی قرار گرفت. ممکن است ساخت صوت چند دقیقه طول بکشد."
    )
    await repository.set_status_message(job.id, status_message.message_id)
    await job_queue.put(job.id)


async def worker(
    bot: Bot,
    settings: Settings,
    repository: JobRepository,
    job_queue: asyncio.Queue[str],
    active_tasks: dict[str, asyncio.Task[None]],
) -> None:
    while True:
        job_id = await job_queue.get()
        try:
            job = await repository.get(job_id)
            if job is None or job.state is not JobState.QUEUED:
                continue
            process_task = asyncio.create_task(
                _process_job(bot, settings, repository, job)
            )
            active_tasks[job_id] = process_task
            try:
                await process_task
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
                await repository.set_cancelled(job_id)
                await _edit_status(bot, job, "پردازش محلی لغو شد.")
            finally:
                active_tasks.pop(job_id, None)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Unexpected job worker failure", extra={"job_id": job_id})
            with suppress(Exception):
                await repository.set_failed(job_id, "Unexpected local worker failure")
        finally:
            job_queue.task_done()


async def _process_job(
    bot: Bot,
    settings: Settings,
    repository: JobRepository,
    job: Job,
) -> None:
    await repository.set_running(job.id, "Starting NotebookLM")
    progress_queue: asyncio.Queue[str | None] = asyncio.Queue()
    reporter = asyncio.create_task(
        _report_progress(bot, repository, job, progress_queue)
    )
    backend = NotebookLMBackend(
        profile=settings.notebooklm_profile,
        progress=progress_queue.put_nowait,
        checkpoint=lambda field, value: repository.set_checkpoint(
            job.id, field, value
        ),
    )
    try:
        result = await backend.create(
            LearningRequest(
                topic=job.topic,
                output_dir=settings.daneshcast_data_dir / "jobs" / job.id,
                research_mode=job.research_mode,
                audio_length=job.audio_length,
                max_sources=20,
            ),
            resume=ResumeState(
                notebook_id=job.notebook_id,
                research_task_id=job.research_task_id,
                research_imported=job.research_imported,
                lesson_created=job.lesson_created,
                audio_task_id=job.audio_task_id,
            ),
        )
        await _deliver(bot, job, result)
        await repository.set_completed(
            job.id,
            notebook_id=result.notebook_id,
            audio_path=str(result.audio_path),
            lesson_path=str(result.lesson_path),
            sources_path=str(result.sources_path),
        )
        await _edit_status(bot, job, "انجام شد و فایل‌ها ارسال شدند.")
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.exception("DaneshCast job failed", extra={"job_id": job.id})
        public_error = _safe_error(exc)
        await repository.set_failed(job.id, public_error)
        await _edit_status(
            bot,
            job,
            f"درخواست ناموفق بود: {public_error}\nبرای بررسی وضعیت /status را بزن.",
        )
    finally:
        progress_queue.put_nowait(None)
        with suppress(Exception):
            await reporter


async def _report_progress(
    bot: Bot,
    repository: JobRepository,
    job: Job,
    progress_queue: asyncio.Queue[str | None],
) -> None:
    while (progress := await progress_queue.get()) is not None:
        await repository.set_progress(job.id, progress)
        await _edit_status(bot, job, _progress_fa(progress))


async def _deliver(bot: Bot, job: Job, result: LearningResult) -> None:
    await bot.send_audio(
        chat_id=job.telegram_chat_id,
        audio=FSInputFile(result.audio_path),
        title=result.notebook_title,
        performer="DaneshCast",
        caption=(
            "پادکست آموزشی فارسی آماده شد. این محتوا آموزشی است و جایگزین نظر "
            "پزشک، وکیل یا متخصص مربوطه نیست."
        ),
    )
    await bot.send_document(
        chat_id=job.telegram_chat_id,
        document=FSInputFile(result.lesson_path),
        caption="متن فارسی همراه با ارجاع‌ها",
    )
    await bot.send_document(
        chat_id=job.telegram_chat_id,
        document=FSInputFile(result.sources_path),
        caption="فهرست منابع استفاده‌شده در پژوهش",
    )
    for chunk in _source_chunks(result):
        await bot.send_message(job.telegram_chat_id, chunk)


def _source_chunks(result: LearningResult, limit: int = 3900) -> list[str]:
    lines = ["منابع استفاده‌شده در پژوهش:"] + [
        f"[{source.number}] {source.title}\n{source.url}" for source in result.sources
    ]
    chunks: list[str] = []
    current = ""
    for line in lines:
        candidate = f"{current}\n\n{line}".strip()
        if current and len(candidate) > limit:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def _result_from_job(job: Job) -> LearningResult:
    required_paths = (job.audio_path, job.lesson_path, job.sources_path)
    if any(path is None for path in required_paths):
        raise ValueError("completed job is missing artifact paths")
    audio_path = Path(job.audio_path or "")
    lesson_path = Path(job.lesson_path or "")
    sources_path = Path(job.sources_path or "")
    for path in (audio_path, lesson_path, sources_path):
        if not path.is_file():
            raise OSError(f"artifact does not exist: {path}")
    payload = json.loads(sources_path.read_text(encoding="utf-8"))
    sources = tuple(
        SourceReference(
            number=int(source["number"]),
            title=str(source["title"]),
            url=str(source["url"]),
        )
        for source in payload
    )
    return LearningResult(
        notebook_id=job.notebook_id or "unknown",
        notebook_title=f"DaneshCast — {job.topic[:80]}",
        audio_path=audio_path,
        lesson_path=lesson_path,
        research_path=lesson_path.with_name("research.md"),
        sources_path=sources_path,
        sources=sources,
    )


async def _edit_status(bot: Bot, job: Job, text: str) -> None:
    if job.status_message_id is None:
        return
    try:
        await bot.edit_message_text(
            text=text,
            chat_id=job.telegram_chat_id,
            message_id=job.status_message_id,
        )
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            logger.warning("Could not edit Telegram status message: %s", exc)


def _progress_fa(progress: str) -> str:
    translations = {
        "Creating NotebookLM notebook": "در حال ساخت دفتر پژوهش…",
        "Writing the Persian lesson": "در حال نوشتن درس فارسی…",
        "Resuming existing NotebookLM notebook": "در حال ادامهٔ دفتر پژوهش ذخیره‌شده…",
        "Reusing imported research sources": "در حال استفاده از منابع ذخیره‌شده…",
        "Reusing the saved Persian lesson": "در حال استفاده از درس فارسی ذخیره‌شده…",
        "Generating the Persian Audio Overview": "در حال ساخت پادکست فارسی…",
        "Downloading the podcast": "در حال دریافت فایل صوتی…",
        "Done": "پردازش کامل شد؛ در حال ارسال فایل‌ها…",
    }
    if progress.startswith("Running "):
        return "در حال پژوهش در وب…"
    if progress.startswith("Importing "):
        return "در حال بررسی و افزودن منابع…"
    return translations.get(progress, progress)


def _command_argument(message: Message) -> str:
    text = (message.text or "").strip()
    return text.partition(" ")[2].strip()


def _user_id(message: Message) -> int:
    if message.from_user is None:
        raise ValueError("Telegram message has no user")
    return message.from_user.id


def _is_allowed(message: Message, settings: Settings) -> bool:
    return (
        message.from_user is not None
        and message.from_user.id in settings.allowed_telegram_user_ids
    )


async def _deny(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else "unknown"
    await message.answer(
        f"این ربات خصوصی است. شناسهٔ تلگرام شما: {user_id}"
    )


def _safe_error(exc: Exception) -> str:
    text = str(exc).replace("\n", " ").strip()
    return (text or type(exc).__name__)[:300]


async def run(settings: Settings) -> None:
    settings.daneshcast_data_dir.mkdir(parents=True, exist_ok=True)
    repository = JobRepository(settings.daneshcast_data_dir / "daneshcast.sqlite3")
    await repository.initialize()
    interrupted = await repository.recover_interrupted()
    if interrupted:
        logger.warning("Requeued %d interrupted jobs for checkpoint resume", interrupted)

    queue: asyncio.Queue[str] = asyncio.Queue()
    for job in await repository.queued():
        queue.put_nowait(job.id)

    bot = Bot(token=settings.telegram_bot_token.get_secret_value())
    dispatcher = Dispatcher()
    active_tasks: dict[str, asyncio.Task[None]] = {}
    dispatcher.include_router(
        build_router(settings, repository, queue, active_tasks)
    )
    worker_task = asyncio.create_task(
        worker(bot, settings, repository, queue, active_tasks)
    )
    try:
        await dispatcher.start_polling(bot)
    finally:
        worker_task.cancel()
        with suppress(asyncio.CancelledError):
            await worker_task
        await bot.session.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format=_LOG_FORMAT,
    )
    for handler in logging.getLogger().handlers:
        handler.setFormatter(_RedactingFormatter(_LOG_FORMAT))
    for noisy_logger in ("httpx", "httpcore", "aiohttp.client"):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)
    try:
        settings = Settings()
    except ValidationError as exc:
        print("DaneshCast configuration is incomplete:", file=sys.stderr)
        for error in exc.errors(include_url=False, include_input=False):
            location = ".".join(str(part) for part in error["loc"])
            print(f"- {location}: {error['msg']}", file=sys.stderr)
        print("Copy .env.example to .env and fill in the required values.", file=sys.stderr)
        raise SystemExit(2) from None
    asyncio.run(run(settings))


if __name__ == "__main__":
    main()
