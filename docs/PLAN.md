# DaneshCast project plan

## Product goal

A user asks a question in Telegram. DaneshCast researches reliable sources,
creates a source-backed explanation for a lay audience in Persian, turns the
explanation into a natural podcast, and sends the audio, text, and citations
back through Telegram.

The first release is for one trusted user. Multi-user operation and public
hosting come after the core pipeline is reliable.

## Operating modes

### 1. Local app with cloud AI APIs — MVP default

- Run the Python bot on a laptop, desktop, Raspberry Pi, or home server.
- Receive Telegram updates with long polling; no public URL is required.
- Use the experimental NotebookLM backend for the shortest personal workflow,
  with a supported Gemini API backend planned as the fallback.
- Store jobs and cache entries in local SQLite.
- Use FFmpeg locally to assemble and compress the final MP3.

This is the simplest and cheapest mode for personal use. The computer must be
awake and the process must be running for reliable availability.

### 2. Cloud-hosted app with cloud AI APIs — optional

- Run the same container on a VPS or container service.
- Use a webhook for serverless deployments, or long polling on an always-on
  host.
- Start with SQLite only on a persistent single-instance host. Use PostgreSQL
  and object storage when horizontal scaling or ephemeral instances are needed.
- Keep generated audio in temporary storage and remove it after successful
  Telegram delivery unless retention is explicitly enabled.

This mode is appropriate when the bot must accept jobs at all times. A free
tier may work for light use, but it must not be a correctness assumption.

### 3. Fully local AI — later

- Local text model through Ollama or another OpenAI-compatible endpoint.
- Search through a self-hosted SearXNG instance or a configurable search API.
- Local Persian speech provider when quality is acceptable.

Provider interfaces should permit this mode, but it is not part of the MVP.
Local research and high-quality long-form Persian speech require more setup and
hardware than running the application locally with Gemini APIs.

## MVP user experience

1. The user sends `/learn <question>` or a plain-text question.
2. The bot confirms the request and presents length options: short, standard,
   or deep.
3. A durable job enters the queue and the bot reports meaningful progress.
4. The research stage produces a structured set of claims and source URLs.
5. The writing stage creates a clear Persian lesson for a lay audience.
6. The script stage adapts the lesson into a single-speaker Persian podcast.
7. TTS generates short audio segments; FFmpeg joins and compresses them.
8. Telegram receives the MP3, a concise summary, and a numbered source list.
9. Failed transient steps retry automatically; permanent failures produce a
   useful message and preserve enough state to retry the job.

Two-speaker podcasts, uploaded documents, follow-up conversations, and public
user registration are deliberately deferred.

## Pipeline states

```text
received -> researching -> writing -> scripting -> synthesizing -> delivering
                                                                   |
                                                                   +-> done
any state -----------------------------------------------------------> failed
```

Jobs are persisted after every stage so restarting the process does not require
repeating successful, potentially quota-consuming work.

## Proposed architecture

```text
Telegram adapter
      |
Application service ---- SQLite job repository
      |
Job runner
      +---- Research provider ---- Gemini + Google Search grounding
      +---- Writing provider ----- Gemini
      +---- Speech provider ------ Gemini TTS
      +---- Audio assembler ------ FFmpeg
      +---- Artifact store ------- Local filesystem (MVP)
```

External services are hidden behind small provider protocols. The domain and
job pipeline must not import a Gemini-specific SDK directly.

For the NotebookLM integration, one higher-level learning backend owns research,
writing, and podcast generation because NotebookLM performs those steps as one
cohesive workflow. The normalized result remains provider-neutral so a Gemini
API implementation can produce the same artifacts later.

## Suggested Python structure

```text
src/daneshcast/
  app.py
  config.py
  domain/
    models.py
    states.py
  telegram/
    handlers.py
    messages.py
  pipeline/
    runner.py
    prompts.py
  providers/
    research.py
    writing.py
    speech.py
    gemini/
  storage/
    jobs.py
    artifacts.py
tests/
```

Initial dependencies:

- Python 3.12+
- aiogram
- google-genai
- pydantic-settings
- aiosqlite
- tenacity
- pytest and pytest-asyncio
- FFmpeg as a system dependency

## Configuration

Secrets are supplied only through environment variables or a local `.env`
file excluded from Git:

```text
TELEGRAM_BOT_TOKEN=
GEMINI_API_KEY=
ALLOWED_TELEGRAM_USER_IDS=
DANESHCAST_DATA_DIR=./data
```

The bot is private by default. If no allowlist is configured, startup should
fail rather than accidentally exposing a quota-backed public service.

## Quality rules

- Every factual section must be traceable to the research result.
- Sources are delivered to the user; citations are not stripped during Persian
  rewriting.
- The lesson distinguishes established facts, disputed interpretations, and
  uncertainty.
- Prompts request natural Persian rather than literal translation from English.
- Technical terms include the common English term on first use when helpful.
- Audio is generated in short chunks to reduce voice drift and make retries
  inexpensive.
- Duplicate questions can reuse cached research, but users can force a fresh
  research run.

## Safety and cost controls

- One active job at a time for the MVP.
- Configurable daily per-user limit and maximum podcast duration.
- Hard limits for input size, source count, output tokens, retries, and audio
  duration.
- Exponential backoff for rate limits and transient provider failures.
- Never log API keys, full Telegram tokens, or private uploaded documents.
- Free-tier API data is treated as unsuitable for sensitive information.

## Milestones

### M0 — foundation

- Validate the NotebookLM research-to-Persian-podcast spike locally.
- Python package, configuration validation, structured logging, and tests.
- Telegram `/start`, `/help`, allowlist, and plain-text question handling.
- SQLite job schema and resumable state transitions.

Implemented for the local MVP. Queued and in-flight jobs survive restart.
Notebook, research, imported-source, lesson, and audio task checkpoints let the
worker resume completed stages without intentionally duplicating quota-heavy
work. Failed or locally cancelled jobs can be resumed with `/retry`.

### M1 — researched Persian text

- Gemini research provider with grounded sources.
- Structured research record and citation validation.
- Persian lesson generation and Telegram text/document delivery.

The NotebookLM implementation now normalizes internal chat citation markers to
the delivered source manifest. Provider-independent source-quality scoring is
still pending.

### M2 — podcast

- Podcast script generation.
- Persian TTS chunking, retry, FFmpeg assembly, and MP3 delivery.
- Progress messages and cleanup of temporary artifacts.

### M3 — reliability

- Result caching, cancellation, restart recovery, usage limits, and integration
  tests with provider fakes.
- Docker image and local setup documentation.

Checkpoint-based restart recovery, local cancellation, retry, and provider-fake
tests are implemented. Result caching, usage limits, and container packaging
remain pending.

### M4 — optional deployments and providers

- Document a supported cloud deployment.
- Add PostgreSQL/object-storage adapters only if the selected platform needs
  them.
- Add alternative cloud or local model/TTS providers based on real demand.

## Decisions still to make

- Default lesson and podcast duration.
- Whether the first podcast voice is single-speaker or two-speaker.
- How long local artifacts and research records are retained.
- Which specific Gemini text and TTS models are selected after a small Persian
  quality and quota evaluation.
