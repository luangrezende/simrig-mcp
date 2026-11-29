import subprocess
import zipfile
from pathlib import Path

import pytest

from simrig_mcp.acconfig import store
from simrig_mcp.acconfig.paths import AcPaths
from simrig_mcp.acconfig.store import AcConfig, find_seven_zip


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


def test_installs_from_extracted_folder(config: AcConfig, paths: AcPaths, tmp_path: Path) -> None:
    folder = tmp_path / "Filter_v2" / "system" / "cfg" / "ppfilters"
    folder.mkdir(parents=True)
    (folder / "realism.ini").write_text("[TONEMAPPING]")
    (tmp_path / "Filter_v2" / "setup.exe").write_text("x")

    plan = config.install_mod(str(tmp_path / "Filter_v2"))
    assert plan["ok"] and plan["files"] == 1

    assert config.install_mod(str(tmp_path / "Filter_v2"), dry_run=False)["ok"]
    assert (paths.ppfilters / "realism.ini").read_text() == "[TONEMAPPING]"
    assert (tmp_path / "Filter_v2" / "system" / "cfg" / "ppfilters" / "realism.ini").exists()

    assert config.undo()["ok"]
    assert not (paths.ppfilters / "realism.ini").exists()


@pytest.mark.skipif(find_seven_zip() is None, reason="7-Zip is not installed on this machine")
def test_installs_from_7z(paths: AcPaths, processes, tmp_path: Path) -> None:
    src = tmp_path / "src" / "Pack" / "apps" / "lua" / "Realism"
    src.mkdir(parents=True)
    (src / "manifest.ini").write_text("[ABOUT]\nNAME=Realism")
    archive = tmp_path / "pack.7z"
    subprocess.run([str(find_seven_zip()), "a", "-y", str(archive), "Pack"], cwd=tmp_path / "src",
                   capture_output=True, check=True)
    config = AcConfig(paths, running=processes)

    assert config.install_mod(str(archive), dry_run=False)["ok"]
    assert (paths.ac_root / "apps" / "lua" / "Realism" / "manifest.ini").exists()


def test_7z_entry_escaping_target_is_rejected(paths: AcPaths, processes, tmp_path: Path, monkeypatch) -> None:
    archive = tmp_path / "evil.7z"
    archive.write_bytes(b"7z")
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd[1])
        return subprocess.CompletedProcess(cmd, 0, stdout="Path = ../../outside.ini\n", stderr="")

    monkeypatch.setattr(store.subprocess, "run", fake_run)
    config = AcConfig(paths, running=processes, seven_zip=tmp_path / "7z.exe")

    result = config.install_mod(str(archive), dry_run=False)
    assert not result["ok"] and "escapes" in result["error"]
    assert calls == ["l"]


def test_7z_without_7zip_asks_for_extracted_folder(paths: AcPaths, processes, tmp_path: Path) -> None:
    archive = tmp_path / "pack.rar"
    archive.write_bytes(b"rar")
    config = AcConfig(paths, running=processes, seven_zip=None)

    result = config.install_mod(str(archive))
    assert not result["ok"] and "7-Zip" in result["error"]
