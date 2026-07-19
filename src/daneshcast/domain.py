"""Provider-neutral domain models for learning backends."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ResearchMode = Literal["fast", "deep"]
AudioFormatName = Literal["deep-dive", "brief", "critique", "debate"]
AudioLengthName = Literal["short", "default", "long"]


@dataclass(frozen=True, slots=True)
class LearningRequest:
    topic: str
    output_dir: Path
    research_mode: ResearchMode = "fast"
    audio_format: AudioFormatName = "deep-dive"
    audio_length: AudioLengthName = "default"
    language: str = "fa"
    max_sources: int = 20
    notebook_title: str | None = None

    def __post_init__(self) -> None:
        if not self.topic.strip():
            raise ValueError("topic must not be empty")
        if not 1 <= self.max_sources <= 50:
            raise ValueError("max_sources must be between 1 and 50")


@dataclass(frozen=True, slots=True)
class SourceReference:
    number: int
    title: str
    url: str


@dataclass(frozen=True, slots=True)
class LearningResult:
    notebook_id: str
    notebook_title: str
    audio_path: Path
    lesson_path: Path
    research_path: Path
    sources_path: Path
    sources: tuple[SourceReference, ...]


@dataclass(frozen=True, slots=True)
class ResumeState:
    notebook_id: str | None = None
    research_task_id: str | None = None
    research_imported: bool = False
    lesson_created: bool = False
    audio_task_id: str | None = None
