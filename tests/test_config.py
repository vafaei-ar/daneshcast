from pathlib import Path

import pytest
from pydantic import ValidationError

from daneshcast.config import Settings


def test_settings_parse_comma_separated_allowlist(tmp_path: Path) -> None:
    settings = Settings(
        telegram_bot_token="token",
        allowed_telegram_user_ids="123, 456",
        daneshcast_data_dir=tmp_path,
    )

    assert settings.allowed_telegram_user_ids == frozenset({123, 456})
    assert settings.daneshcast_data_dir == tmp_path.resolve()


def test_settings_require_nonempty_allowlist(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="at least one"):
        Settings(
            telegram_bot_token="token",
            allowed_telegram_user_ids="",
            daneshcast_data_dir=tmp_path,
        )
