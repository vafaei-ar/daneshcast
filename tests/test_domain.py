from pathlib import Path

import pytest

from daneshcast.domain import LearningRequest


def test_learning_request_rejects_empty_topic() -> None:
    with pytest.raises(ValueError, match="topic"):
        LearningRequest(topic="  ", output_dir=Path("output"))


@pytest.mark.parametrize("count", [0, 51])
def test_learning_request_rejects_invalid_source_limit(count: int) -> None:
    with pytest.raises(ValueError, match="max_sources"):
        LearningRequest(topic="test", output_dir=Path("output"), max_sources=count)
