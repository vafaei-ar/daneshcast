"""Normalize NotebookLM's internal citation markers for end users."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from daneshcast.domain import SourceReference

_MARKER = re.compile(r"\[(\d+)\]")
_CITATION_GROUP = re.compile(r"\[[\d\s,،]+\]")


def normalize_citations(
    answer: str,
    references: Iterable[Any],
    sources_by_id: Mapping[str, Any],
) -> tuple[str, tuple[SourceReference, ...]]:
    """Map sparse NotebookLM markers to a compact, source-backed sequence.

    NotebookLM markers can look like ``[115]`` and are only meaningful with the
    structured references returned beside the answer. This function rewrites
    them to ``[1]``, ``[2]`` ... in order of first appearance and returns the
    corresponding source manifest. Unknown markers are removed rather than
    presenting an unverifiable citation to the user.
    """

    old_to_source: dict[int, str] = {}
    for reference in references:
        marker = getattr(reference, "citation_number", None)
        source_id = getattr(reference, "source_id", None)
        if isinstance(marker, int) and source_id and source_id in sources_by_id:
            old_to_source[marker] = source_id

    source_to_number: dict[str, int] = {}
    normalized_sources: list[SourceReference] = []

    def replace(match: re.Match[str]) -> str:
        old_number = int(match.group(1))
        source_id = old_to_source.get(old_number)
        if source_id is None:
            return ""
        number = source_to_number.get(source_id)
        if number is None:
            source = sources_by_id[source_id]
            url = getattr(source, "url", None) or ""
            title = getattr(source, "title", None) or "Untitled source"
            if not url:
                return ""
            number = len(normalized_sources) + 1
            source_to_number[source_id] = number
            normalized_sources.append(
                SourceReference(number=number, title=title, url=url)
            )
        return f"[{number}]"

    normalized_answer = _MARKER.sub(replace, answer)
    normalized_answer = re.sub(r"[ \t]+([،,:;.])", r"\1", normalized_answer)
    return normalized_answer.strip(), tuple(normalized_sources)


def bibliography_fallback(
    answer: str,
    sources: Iterable[Any],
) -> tuple[str, tuple[SourceReference, ...]]:
    """Remove unverifiable markers and return every usable imported source.

    Persian NotebookLM chat currently localizes multi-source markers while the
    unofficial API can return no structured references. In that situation an
    exact claim-to-source mapping would be invented. A bibliography is honest:
    the lesson names the consulted sources without pretending marker precision.
    """

    cleaned = _CITATION_GROUP.sub("", answer)
    cleaned = re.sub(r" {2,}", " ", cleaned)
    cleaned = re.sub(r"[ \t]+([،,:;.])", r"\1", cleaned).strip()
    bibliography: list[SourceReference] = []
    seen_urls: set[str] = set()
    for source in sources:
        url = getattr(source, "url", None) or ""
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        bibliography.append(
            SourceReference(
                number=len(bibliography) + 1,
                title=getattr(source, "title", None) or "Untitled source",
                url=url,
            )
        )
    return cleaned, tuple(bibliography)
