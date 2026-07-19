from types import SimpleNamespace

from daneshcast.citations import bibliography_fallback, normalize_citations


def test_normalizes_sparse_markers_and_deduplicates_sources() -> None:
    references = [
        SimpleNamespace(citation_number=115, source_id="source-a"),
        SimpleNamespace(citation_number=130, source_id="source-a"),
        SimpleNamespace(citation_number=8, source_id="source-b"),
    ]
    sources = {
        "source-a": SimpleNamespace(
            title="NIH overview", url="https://example.com/nih"
        ),
        "source-b": SimpleNamespace(
            title="Research paper", url="https://example.com/paper"
        ),
    }

    answer, normalized = normalize_citations(
        "تعریف [115] و توضیح بیشتر [130]، سپس نتیجه [8].",
        references,
        sources,
    )

    assert answer == "تعریف [1] و توضیح بیشتر [1]، سپس نتیجه [2]."
    assert [(item.number, item.title) for item in normalized] == [
        (1, "NIH overview"),
        (2, "Research paper"),
    ]


def test_removes_unverifiable_markers() -> None:
    answer, normalized = normalize_citations("ادعا [999].", [], {})

    assert answer == "ادعا."
    assert normalized == ()


def test_bibliography_fallback_removes_localized_groups() -> None:
    sources = [
        SimpleNamespace(title="Source A", url="https://example.com/a"),
        SimpleNamespace(title="Source B", url="https://example.com/b"),
    ]

    answer, bibliography = bibliography_fallback(
        "هورمون طبیعی است [۱۸۲، ۲۷۶] و اشتها را تنظیم می‌کند [5, 9].",
        sources,
    )

    assert answer == "هورمون طبیعی است و اشتها را تنظیم می‌کند."
    assert [source.number for source in bibliography] == [1, 2]
