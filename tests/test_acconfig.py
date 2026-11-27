import json
from pathlib import Path

import pytest

from simrig_mcp.acconfig.paths import AcPaths, find_ac_root, steam_libraries
from simrig_mcp.acconfig.store import AcConfig


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\n", "\r\n").encode())
    return path


@pytest.mark.parametrize("bad", ["../evil.ini", "cfg/../../evil.ini", "nope/video.ini", "cfg/", "cfg/run.exe",
                                 "acroot/acs.ini", "acroot/system/cfg/x.ini"])
def test_resolve_rejects_unsafe_ids(config: AcConfig, bad: str) -> None:
    with pytest.raises(ValueError):
        config.resolve(bad)


def test_resolve_accepts_known_roots(config: AcConfig, paths: AcPaths) -> None:
    assert config.resolve("cfg/video.ini") == (paths.documents_cfg / "video.ini").resolve()
    assert config.resolve("acroot/opencomposite.ini").name == "opencomposite.ini"
    assert config.resolve("apps\\lua\\MyApp\\MyApp.lua").suffix == ".lua"


def test_set_backs_up_logs_and_undo_restores(config: AcConfig, paths: AcPaths) -> None:
    video = write(paths.documents_cfg / "video.ini", "[CAMERA]\nMODE=OPENVR\n")
    original = video.read_bytes()

    result = config.set("cfg/video.ini", "CAMERA", "MODE", "__EXT_OPENXR")
    assert result["ok"] and result["changes"][0]["before"] == "OPENVR"
    assert b"MODE=__EXT_OPENXR\r\n" in video.read_bytes()
    assert json.loads(paths.changes_log.read_text(encoding="utf-8").splitlines()[-1])["action"] == "set"

    undo = config.undo()
    assert undo["ok"]
    assert video.read_bytes() == original
    assert config.undo(undo["safety_backup"])["ok"]
    assert b"__EXT_OPENXR" in video.read_bytes()


def test_set_without_change_writes_nothing(config: AcConfig, paths: AcPaths) -> None:
    write(paths.documents_cfg / "video.ini", "[CAMERA]\nMODE=OPENVR\n")
    result = config.set("cfg/video.ini", "CAMERA", "MODE", "OPENVR")
    assert result["unchanged"]
    assert config.list_backups() == []


def test_set_many_single_backup_multiple_keys_same_file(config: AcConfig, paths: AcPaths) -> None:
    vr = write(paths.documents_cfg / "extension" / "vr_tweaks.ini", "[SINGLE_PASS_STEREO]\nUSE_VRS=0\n")
    result = config.set_many([
        {"file": "ext/vr_tweaks.ini", "section": "SINGLE_PASS_STEREO", "key": "USE_VRS", "value": "1"},
        {"file": "ext/vr_tweaks.ini", "section": "SINGLE_PASS_STEREO", "key": "VRS_PRESET", "value": "PIMAX_RECOMMENDED"},
        {"file": "ext/vr_tweaks.ini", "section": "OPENXR_TWEAKS", "key": "EYE_TRACKING", "value": "1"},
    ])
    assert result["ok"]
    assert len(config.list_backups()) == 1
    text = vr.read_text()
    assert "USE_VRS=1" in text and "VRS_PRESET=PIMAX_RECOMMENDED" in text and "[OPENXR_TWEAKS]" in text


def test_set_warns_when_game_running(config: AcConfig, paths: AcPaths, processes) -> None:
    write(paths.documents_cfg / "video.ini", "[CAMERA]\nMODE=OPENVR\n")
    processes.ac_running = True
    assert "running" in config.set("cfg/video.ini", "CAMERA", "MODE", "DEFAULT")["warning"]


def test_undo_rejects_unknown_backup_name(config: AcConfig, paths: AcPaths) -> None:
    write(paths.documents_cfg / "video.ini", "[CAMERA]\nMODE=OPENVR\n")
    config.set("cfg/video.ini", "CAMERA", "MODE", "DEFAULT")
    assert not config.undo("..")["ok"]
    assert not config.undo("../../etc")["ok"]


def test_video_preset_save_and_apply(config: AcConfig, paths: AcPaths) -> None:
    video = write(paths.documents_cfg / "video.ini", "[CAMERA]\nMODE=OPENVR\n[MIRROR]\nSIZE=512\n")
    assert config.save_video_preset("VR")["ok"]
    assert config.read_video_preset("VR")["video"]["MIRROR"]["SIZE"] == "512"
    config.set("cfg/video.ini", "MIRROR", "SIZE", "1024")
    assert config.apply_video_preset("VR")["ok"]
    assert "SIZE=512" in video.read_text()
    assert config.list_presets()["video"] == ["VR"]
    assert not config.apply_video_preset("missing")["ok"]


def test_csp_preset_round_trip_skips_info_section(config: AcConfig, paths: AcPaths) -> None:
    ext = paths.documents_cfg / "extension"
    write(ext / "vr_tweaks.ini", "[ℹ]\nFULLY_SUPPORTED=1\n[SINGLE_PASS_STEREO]\nUSE_VRS=1\n")
    write(ext / "gui.ini", "[HIDE]\nHIDE_TASKBAR=1\n")
    saved = config.save_csp_preset("VR")
    assert saved["modules"] == ["GUI", "VR_TWEAKS"]
    preset = (paths.csp_presets / "VR.ini").read_text()
    assert "[VR_TWEAKS:SINGLE_PASS_STEREO]" in preset and "ℹ" not in preset

    (ext / "gui.ini").unlink()
    write(ext / "vr_tweaks.ini", "[SINGLE_PASS_STEREO]\nUSE_VRS=0\n")
    applied = config.apply_csp_preset("VR")
    assert applied["modules"] == ["GUI", "VR_TWEAKS"]
    assert "USE_VRS=1" in (ext / "vr_tweaks.ini").read_text()
    assert "HIDE_TASKBAR=1" in (ext / "gui.ini").read_text()
    config.undo()
    assert not (ext / "gui.ini").exists()


def test_csp_doc_reads_defaults_and_override(config: AcConfig, paths: AcPaths) -> None:
    write(paths.csp_defaults / "vr_tweaks.ini", "[OPENXR_TWEAKS]\n; doc\nEYE_TRACKING=1\nRESOLUTION_MULTIPLIER=1\n")
    write(paths.documents_cfg / "extension" / "vr_tweaks.ini", "[OPENXR_TWEAKS]\nRESOLUTION_MULTIPLIER=0.8\n")
    doc = config.csp_doc("vr_tweaks", "OPENXR_TWEAKS", "RESOLUTION_MULTIPLIER")
    assert doc["csp_default"] == [{"section": "OPENXR_TWEAKS", "line": "RESOLUTION_MULTIPLIER=1"}]
    assert doc["user_override"] == {"OPENXR_TWEAKS": {"RESOLUTION_MULTIPLIER": "0.8"}}


def test_python_app_and_pp_filter(config: AcConfig, paths: AcPaths) -> None:
    write(paths.ppfilters / "pureVR.ini", "[X]\nA=1\n")
    write(paths.documents_cfg / "video.ini", "[POST_PROCESS]\nFILTER=default\n")
    assert config.set_pp_filter("pureVR")["ok"]
    assert config.list_pp_filters() == {"active": "pureVR", "available": ["pureVR"]}
    assert not config.set_pp_filter("nope")["ok"]
    assert config.set_python_app("helicorsa", True)["ok"]
    assert config.list_apps()["python"] == [{"app": "helicorsa", "active": True}]
    assert not config.set_python_app("missing", True)["ok"]


def test_text_edit_requires_unique_snippet(config: AcConfig, paths: AcPaths) -> None:
    script = write(paths.ac_root / "apps" / "lua" / "App" / "App.lua", "local a = 1\nlocal b = 1\n")
    assert not config.replace_text("apps/lua/App/App.lua", "= 1", "= 2")["ok"]
    assert config.replace_text("apps/lua/App/App.lua", "local a = 1", "local a = 2")["ok"]
    assert "local a = 2" in script.read_text()
    assert config.write_text("apps/lua/App/App.lua", "return 1\n")["ok"]
    assert config.read_text("apps/lua/App/App.lua")["content"] == "return 1"


def test_steam_library_detection(tmp_path: Path) -> None:
    steam = tmp_path / "Steam"
    other = tmp_path / "Games" / "SteamLibrary"
    write(steam / "steamapps" / "libraryfolders.vdf",
          '"libraryfolders"\n{\n "0" { "path" "' + str(steam).replace("\\", "\\\\") + '" }\n'
          ' "1" { "path" "' + str(other).replace("\\", "\\\\") + '" }\n}\n')
    write(other / "steamapps" / "common" / "assettocorsa" / "acs.exe", "")
    libraries = steam_libraries(steam)
    assert libraries == [steam, other]
    assert find_ac_root(libraries) == other / "steamapps" / "common" / "assettocorsa"
