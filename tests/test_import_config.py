"""起單資料與重算用的設定（#493）：內建設定讀得到，與讀不到設定時的錯誤。"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from fcn_checker.check_config import ConfigPaths
from sp_workflow.database import OperatorError
from sp_workflow.import_config import ImportConfigError, load_import_config

BUILTIN = ConfigPaths.with_fallback(Path(__file__).resolve().parents[1] / "config" / "review_standard.toml")


def test_the_bundled_config_loads() -> None:
    config = load_import_config(BUILTIN)

    assert config.denominations and config.issuer_prefixes and config.calendar is not None


def test_a_missing_config_file_is_explained_to_the_operator(tmp_path: Path) -> None:
    paths = dataclasses.replace(BUILTIN, risk_level=tmp_path / "沒有這個檔.toml")

    with pytest.raises(ImportConfigError, match="沒有這個檔.toml") as info:
        load_import_config(paths)

    assert isinstance(info.value, OperatorError), "視窗照樣當作業人員看得懂的錯誤顯示"
