from pathlib import Path

from simrig_mcp.acconfig.paths import AcPaths
from simrig_mcp.acconfig.store import AcConfig

AC_LOG = r"""Creating physics track: ks_nordschleife [nordschleife]

CRASH in:
OS-Version: 6.2.9200 () 0x100-0x1
d:\dev\dev_pc_master_race\kunossim\model.cpp (32): Model::load
d:\dev\dev_pc_master_race\acs\acs.cpp (477): wWinMain
"""

CSP_LOG = """   3416     M \U0001f680 Applying VAO patch
   3420  9520 \U0001f6a8 [TextureLoader] Bad texture. MIPs are missing.
   3512     M \U0001f480 CBuffer is missing (shader: ksPerPixelMultiMap, slot: 44303015) (at Material.cpp:828)
   3520     M \U0001f480 Crashed: explicitly triggered error
"""


def logs_dir(paths: AcPaths) -> Path:
    d = paths.documents_cfg.parent / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def test_crash_report_extracts_ac_stack_and_csp_fatal_lines(config: AcConfig, paths: AcPaths) -> None:
    logs = logs_dir(paths)
    (logs / "log.txt").write_text(AC_LOG, encoding="utf-8")
    (logs / "custom_shaders_patch.log").write_text(CSP_LOG, encoding="utf-8")
    (logs / "dmp-6b29-7831-1.zip").write_bytes(b"x")

    report = config.crash_report()
    assert report["crashed"]
    assert any("Model::load" in line for line in report["ac_crash"])
    assert report["csp_fatal"] == [
        "CBuffer is missing (shader: ksPerPixelMultiMap, slot: 44303015) (at Material.cpp:828)",
        "Crashed: explicitly triggered error",
    ]
    assert report["last_track"] == "ks_nordschleife"
    assert report["latest_dump"] == "dmp-6b29-7831-1.zip"


def test_crash_report_clean_session(config: AcConfig, paths: AcPaths) -> None:
    logs = logs_dir(paths)
    (logs / "log.txt").write_text("Creating physics track: monza [monza]\n", encoding="utf-8")
    (logs / "custom_shaders_patch.log").write_text("   1 M \U0001f6a8 [TextureLoader] Bad texture.\n", encoding="utf-8")
    report = config.crash_report()
    assert not report["crashed"] and report["ac_crash"] == [] and report["csp_fatal"] == []
    assert report["csp_warnings"] == 1


def test_crash_report_without_logs(config: AcConfig) -> None:
    report = config.crash_report()
    assert report["ok"] and not report["crashed"] and report["latest_dump"] is None
