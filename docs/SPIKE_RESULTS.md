# NotebookLM spike results

## 2026-07-19 — dementia topic

The first end-to-end local run completed successfully using `notebooklm-py`
0.8.0b5 and a personal NotebookLM account.

- Research mode: fast web research
- Imported sources: 10
- Output language: Persian (`fa`)
- Audio format: deep dive, short length
- Persian lesson: approximately 990 words
- Audio: AAC in an M4A container, 6 minutes 55 seconds, 13.4 MB
- Authentication: interactive browser login stored outside the repository

Generated local artifacts are under `artifacts/dementia/`, which is excluded
from Git because future runs may contain private material.

## Findings

1. The unofficial NotebookLM integration is viable for the personal local
   workflow: research, source import, Persian writing, audio generation, and
   download all worked.
2. Audio generation is asynchronous and substantially slower than the research
   and writing stages. Telegram progress updates and resumable task polling are
   product requirements.
3. NotebookLM returned AAC/M4A media even when the requested path had an MP3
   extension. DaneshCast now uses `.m4a`, which Telegram supports directly.
4. Fast research found several strong medical sources, including NIH, CDC, the
   Alzheimer's Association, and peer-reviewed articles, but also included some
   weaker commercial or secondary sources. A source-quality policy is needed
   before medical content is presented as authoritative.
5. NotebookLM chat citation numbers are not yet normalized to DaneshCast's
   source manifest. Citation mapping is required before the Persian lesson is
   delivered through Telegram.

## Decision

Continue with `notebooklm-py` as the experimental local backend. Before adding
Telegram delivery, implement normalized citations, persisted job state, source
quality filtering, and progress callbacks. Preserve the planned official Gemini
API backend as an alternative for public or reliability-sensitive deployments.
