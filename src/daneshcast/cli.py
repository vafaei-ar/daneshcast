"""Command-line entry point for the NotebookLM proof-of-concept."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from notebooklm import NotebookLMError

from daneshcast.domain import LearningRequest
from daneshcast.providers import NotebookLMBackend, NotebookLMBackendError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="daneshcast-spike",
        description="Research a topic and generate a Persian NotebookLM podcast.",
    )
    parser.add_argument("topic", help="Research question or topic")
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/spike"))
    parser.add_argument("--mode", choices=("fast", "deep"), default="fast")
    parser.add_argument(
        "--audio-format",
        choices=("deep-dive", "brief", "critique", "debate"),
        default="deep-dive",
    )
    parser.add_argument(
        "--audio-length",
        choices=("short", "default", "long"),
        default="short",
    )
    parser.add_argument("--max-sources", type=int, default=20)
    parser.add_argument("--profile", help="Optional notebooklm-py auth profile")
    return parser


async def run(args: argparse.Namespace) -> int:
    request = LearningRequest(
        topic=args.topic,
        output_dir=args.output_dir,
        research_mode=args.mode,
        audio_format=args.audio_format,
        audio_length=args.audio_length,
        max_sources=args.max_sources,
    )
    backend = NotebookLMBackend(profile=args.profile, progress=_progress)
    try:
        result = await backend.create(request)
    except (NotebookLMBackendError, NotebookLMError, OSError, RuntimeError, ValueError) as exc:
        print(f"DaneshCast spike failed: {exc}", file=sys.stderr)
        return 1

    print(f"Notebook: {result.notebook_title} ({result.notebook_id})")
    print(f"Podcast: {result.audio_path}")
    print(f"Persian lesson: {result.lesson_path}")
    print(f"Research report: {result.research_path}")
    print(f"Sources: {result.sources_path}")
    return 0


def _progress(message: str) -> None:
    print(f"[daneshcast] {message}", flush=True)


def main() -> None:
    raise SystemExit(asyncio.run(run(build_parser().parse_args())))


if __name__ == "__main__":
    main()
