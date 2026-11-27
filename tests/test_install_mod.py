import zipfile
from pathlib import Path

from simrig_mcp.acconfig.paths import AcPaths
from simrig_mcp.acconfig.store import AcConfig


def make_zip(path: Path, files: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return path


def test_rejects_zip_slip(config: AcConfig, tmp_path: Path) -> None:
    mod = make_zip(tmp_path / "evil.zip", {"../../outside.ini": "x"})
    result = config.install_mod(str(mod), dry_run=False)
    assert not result["ok"] and "escapes" in result["error"]
    assert not (tmp_path / "outside.ini").exists()


def test_game_root_layout_skips_executables_and_undo_reverts(config: AcConfig, paths: AcPaths, tmp_path: Path) -> None:
    existing = paths.ac_root / "extension" / "config-ext" / "Pure" / "pure_config.ini"
    existing.parent.mkdir(parents=True)
    existing.write_text("old")
    mod = make_zip(tmp_path / "pure.zip", {
        "Pure/extension/config-ext/Pure/pure_config.ini": "new",
        "Pure/extension/weather/pure/manifest.ini": "[ABOUT]",
        "Pure/apps/lua/PureConfig/uninstall.bat": "del *",
    })

    plan = config.install_mod(str(mod))
    assert plan["dry_run"] and plan["files"] == 2 and plan["overwrites"] == 1
    assert plan["skipped_executables"] == ["Pure/apps/lua/PureConfig/uninstall.bat"]
    assert existing.read_text() == "old"

    assert config.install_mod(str(mod), dry_run=False)["ok"]
    new_file = paths.ac_root / "extension" / "weather" / "pure" / "manifest.ini"
    assert existing.read_text() == "new" and new_file.exists()
    assert not (paths.ac_root / "apps" / "lua" / "PureConfig" / "uninstall.bat").exists()

    assert config.undo()["ok"]
    assert existing.read_text() == "old"
    assert not new_file.exists()


def test_car_and_track_layouts(config: AcConfig, paths: AcPaths, tmp_path: Path) -> None:
    mod = make_zip(tmp_path / "pack.zip", {
        "pack/my_car/data.acd": "x", "pack/my_car/ui/ui_car.json": "{}",
        "pack/my_track/my_track.kn5": "x", "pack/my_track/ui/ui_track.json": "{}",
    })
    plan = config.install_mod(str(mod))
    assert plan["destinations"] == sorted([str(paths.ac_root / "content" / "cars" / "my_car"),
                                           str(paths.ac_root / "content" / "tracks" / "my_track")])


def test_refuses_while_game_running(config: AcConfig, tmp_path: Path, processes) -> None:
    mod = make_zip(tmp_path / "m.zip", {"apps/lua/X/X.lua": "return 1"})
    processes.ac_running = True
    assert config.install_mod(str(mod))["dry_run"]
    assert not config.install_mod(str(mod), dry_run=False)["ok"]


def test_unknown_layout_and_non_zip(config: AcConfig, tmp_path: Path) -> None:
    assert not config.install_mod(str(make_zip(tmp_path / "x.zip", {"readme.txt": "hi"})))["ok"]
    assert not config.install_mod(str(tmp_path / "missing.7z"))["ok"]
