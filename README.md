# DaneshCast

DaneshCast is a Telegram learning assistant that researches a topic, writes a
beginner-friendly Persian deep dive, and delivers it as both a cited document
and a podcast.

The project is local-first: the bot can run on a personal computer using
Telegram long polling while calling Gemini APIs for research, writing, and
speech. Cloud deployment and fully local AI providers are optional modes.

The initial product and architecture plan is in [docs/PLAN.md](docs/PLAN.md).
The first live integration findings are in
[docs/SPIKE_RESULTS.md](docs/SPIKE_RESULTS.md).

## NotebookLM proof-of-concept

The first spike uses the unofficial `notebooklm-py` package to validate the
complete local research-to-podcast flow before Telegram is added.

Requirements:

- Python 3.12 or newer
- `uv`
- A Google account with access to NotebookLM

Install the project:

```bash
uv sync --extra dev
```

Authenticate in a user-controlled browser session. The resulting Google session
data is stored by `notebooklm-py` outside this repository:

```bash
uv run notebooklm login
uv run notebooklm auth check --test
```

Run a quota-conscious smoke test:

```bash
uv run daneshcast-spike \
  "Explain how solar eclipses happen" \
  --mode fast \
  --audio-length short \
  --output-dir artifacts/solar-eclipse
```

Use `--mode deep` only when a full Deep Research run is desired. The generated
M4A podcast, Persian lesson, research report, and source manifest are written beneath
the selected output directory.

`notebooklm-py` uses undocumented Google APIs and browser-session
authentication. Treat this backend as experimental, keep the dependency locked,
and never commit its authentication files.

## Run the private Telegram bot

The Telegram MVP uses long polling, so it runs locally without a public URL or
cloud service. The computer must remain awake while a job is active.

1. Create a Telegram bot with `@BotFather` and copy its token.
2. Obtain your numeric Telegram user ID from `@userinfobot`.
3. Open the ignored `.env` file and set both required values:

   ```dotenv
   TELEGRAM_BOT_TOKEN=123456:replace-with-real-token
   ALLOWED_TELEGRAM_USER_IDS=123456789
   ```

   Multiple private users can be comma-separated. Never commit or paste the bot
   token into an issue, chat log, or source file.

4. Confirm that the local NotebookLM session remains valid:

   ```bash
   uv run notebooklm auth check --test
   ```

5. Start DaneshCast:

   ```bash
   uv run daneshcast
   ```

Available commands:

- `/start` — introduction
- `/help` — usage and quota guidance
- `/learn <topic>` — fast research and short audio
- `/deep <topic>` — Deep Research and standard audio
- `/status` — inspect the latest durable job
- `/resend` — resend the latest completed local artifacts
- `/retry` — resume the latest failed or cancelled job from saved checkpoints
- `/cancel` — stop local processing of the active job
- Plain text — equivalent to `/learn`

Only one job per user is processed at a time. Job state and NotebookLM task
checkpoints are stored in
`data/daneshcast.sqlite3`; generated artifacts are stored under `data/jobs/`.
Both locations are excluded from Git.

On restart, DaneshCast requeues interrupted work and resumes from saved notebook,
research, lesson, and audio task checkpoints. `/cancel` stops local polling; an
already accepted NotebookLM task may still continue within the Google account.

When NotebookLM returns structured citation metadata, its internal markers are
normalized to a compact numbered source list. Persian chat sometimes returns
localized markers without structured metadata; DaneshCast then removes those
unverifiable markers and delivers all imported sources as a bibliography rather
than inventing a claim-level mapping.
