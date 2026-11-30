"""備援核對打包試驗視窗（#612 第一步）與打包指令。"""

from __future__ import annotations

import json
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

from sp_workflow import backup_pilot
from sp_workflow.backup_pilot import Outcome

REPO = Path(__file__).resolve().parents[1]


def test_timed_turns_an_exception_into_a_failed_outcome() -> None:
    ticks = iter([1.0, 3.5])

    def boom() -> str:
        raise OSError("公槽讀不到")

    outcome = backup_pilot.timed("Word 轉 PDF", boom, clock=lambda: next(ticks))

    assert outcome == Outcome("Word 轉 PDF", False, 2.5, "OSError: 公槽讀不到")
    assert outcome.line() == "Word 轉 PDF　失敗　2.5 秒：OSError: 公槽讀不到"


def test_run_checks_reports_each_check_in_order_and_removes_the_temp_folder() -> None:
    seen: list[Path] = []

    def ok(folder: Path) -> str:
        seen.append(folder)
        (folder / "x.txt").write_text("x", encoding="utf-8")
        return "好"

    def fail(folder: Path) -> str:
        raise RuntimeError("Outlook 沒開")

    reported: list[Outcome] = []
    outcomes = backup_pilot.run_checks((("甲", ok), ("乙", fail)), reported.append)

    assert [(o.name, o.ok, o.detail) for o in outcomes] == [
        ("甲", True, "好"),
        ("乙", False, "RuntimeError: Outlook 沒開"),
    ]
    assert reported == outcomes
    assert not seen[0].exists()


def test_write_docx_makes_a_word_package(tmp_path: Path) -> None:
    path = backup_pilot.write_docx(tmp_path / "a.docx")

    with zipfile.ZipFile(path) as package:
        assert set(package.namelist()) == {"[Content_Types].xml", "_rels/.rels", "word/document.xml"}
        assert "FCN 備援核對打包試驗" in package.read("word/document.xml").decode("utf-8")


def test_check_pdf_writes_and_reads_back_a_pdf(tmp_path: Path) -> None:
    assert backup_pilot.check_pdf(tmp_path).startswith("1 頁，PyMuPDF ")


@pytest.mark.word
@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows 與 Microsoft Word")
def test_check_word_converts_the_generated_docx(tmp_path: Path) -> None:
    assert backup_pilot.check_word(tmp_path).startswith("PDF ")
    assert (tmp_path / "pilot-word.pdf").stat().st_size > 0


def test_build_info_reads_the_packaged_version(tmp_path: Path) -> None:
    assert backup_pilot.build_info(tmp_path) == "原始碼（未打包）"
    (tmp_path / backup_pilot.BUILD_INFO).write_text(
        json.dumps({"commit": "abc1234", "built": "2026-12-01 09:00"}), encoding="utf-8"
    )

    assert backup_pilot.build_info(tmp_path) == "abc1234（打包 2026-12-01 09:00）"


def test_bundled_files_counts_config_and_assets_from_source() -> None:
    configs = len(list((REPO / "config").glob("*.toml")))
    assets = sum(1 for name in ("fcn_checker", "sp_workflow") for p in (REPO / "src" / name / "assets").iterdir())

    assert backup_pilot.bundled_files(REPO) == f"設定檔 {configs} 個、資料檔 {assets} 個"


def test_report_lists_the_checks_in_order_with_the_environment(master) -> None:
    window = backup_pilot.PilotWindow(master)
    for name in (backup_pilot.OUTLOOK, backup_pilot.TK, backup_pilot.PDF):
        window._show(Outcome(name, True, 1.0))

    lines = window.report().splitlines()

    assert lines[0] == backup_pilot.TITLE
    assert [line.split("　")[0] for line in lines[1:4]] == [backup_pilot.TK, backup_pilot.PDF, backup_pilot.OUTLOOK]
    assert lines[4].startswith("版本：")


def test_build_script_bundles_config_and_assets_with_a_dev_only_packager() -> None:
    script = (REPO / "scripts" / "build_backup.ps1").read_text(encoding="utf-8-sig")
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    constraints = (REPO / "constraints.txt").read_text(encoding="utf-8")

    assert "--onedir" in script
    for bundled in ("';config'", "';fcn_checker\\assets'", "';sp_workflow\\assets'"):
        assert bundled in script
    assert "src\\sp_workflow\\backup_pilot.py" in script
    assert any(dep.startswith("pyinstaller") for dep in project["optional-dependencies"]["dev"])
    assert not any(dep.startswith("pyinstaller") for dep in project["dependencies"])
    assert "\npyinstaller==" in constraints
