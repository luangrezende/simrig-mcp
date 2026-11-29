import json
from pathlib import Path

from simrig_mcp.acconfig.paths import AcPaths
from simrig_mcp.acconfig.store import AcConfig


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\n", "\r\n").encode())
    return path


def make_presets(config: AcConfig, paths: AcPaths) -> None:
    ext = paths.documents_cfg / "extension"
    video = paths.documents_cfg / "video.ini"
    write(video, "[CAMERA]\nMODE=__EXT_OPENXR\n")
    write(ext / "vr_tweaks.ini", "[SINGLE_PASS_STEREO]\nUSE_VRS=1\n")
    config.save_video_preset("Headset")
    config.save_csp_preset("CSP Headset")
    write(video, "[CAMERA]\nMODE=DEFAULT\n")
    write(ext / "vr_tweaks.ini", "[SINGLE_PASS_STEREO]\nUSE_VRS=0\n")
    config.save_video_preset("Desk")
    config.save_csp_preset("CSP Desk")


def test_set_mode_persists_pair_and_list_modes_shows_it(config: AcConfig, paths: AcPaths) -> None:
    make_presets(config, paths)
    assert config.set_mode("vr", csp_preset="CSP Headset", video_preset="Headset")["ok"]
    assert config.list_modes()["modes"] == {"vr": {"csp_preset": "CSP Headset", "video_preset": "Headset"}}
    saved = json.loads((paths.data_dir / "modes.json").read_text(encoding="utf-8"))
    assert saved["vr"]["video_preset"] == "Headset"


def test_set_mode_rejects_unknown_presets(config: AcConfig, paths: AcPaths) -> None:
    make_presets(config, paths)
    result = config.set_mode("vr", csp_preset="CSP Headset", video_preset="nope")
    assert not result["ok"] and "nope" in result["error"]
    assert config.list_modes()["modes"] == {}


def test_switch_mode_applies_csp_and_video_together(config: AcConfig, paths: AcPaths) -> None:
    make_presets(config, paths)
    config.set_mode("vr", csp_preset="CSP Headset", video_preset="Headset")
    config.set_mode("monitor", csp_preset="CSP Desk", video_preset="Desk")

    assert config.switch_mode("vr")["ok"]
    assert "MODE=__EXT_OPENXR" in (paths.documents_cfg / "video.ini").read_text()
    assert "USE_VRS=1" in (paths.documents_cfg / "extension" / "vr_tweaks.ini").read_text()

    assert config.switch_mode("monitor")["ok"]
    assert "MODE=DEFAULT" in (paths.documents_cfg / "video.ini").read_text()
    assert "USE_VRS=0" in (paths.documents_cfg / "extension" / "vr_tweaks.ini").read_text()


def test_switch_mode_refuses_while_game_running(config: AcConfig, paths: AcPaths, processes) -> None:
    make_presets(config, paths)
    config.set_mode("vr", csp_preset="CSP Headset", video_preset="Headset")
    processes.ac_running = True
    result = config.switch_mode("vr")
    assert not result["ok"] and "close Assetto Corsa" in result["error"]
    assert "MODE=DEFAULT" in (paths.documents_cfg / "video.ini").read_text()


def test_switch_mode_with_missing_preset_changes_nothing(config: AcConfig, paths: AcPaths) -> None:
    make_presets(config, paths)
    config.set_mode("vr", csp_preset="CSP Headset", video_preset="Headset")
    (paths.video_presets / "Headset.cmpreset").unlink()
    result = config.switch_mode("vr")
    assert not result["ok"] and "Headset" in result["error"]
    assert "USE_VRS=0" in (paths.documents_cfg / "extension" / "vr_tweaks.ini").read_text()


def test_switch_mode_unknown_lists_available(config: AcConfig, paths: AcPaths) -> None:
    make_presets(config, paths)
    config.set_mode("vr", csp_preset="CSP Headset", video_preset="Headset")
    result = config.switch_mode("triple")
    assert not result["ok"] and result["available"] == ["vr"]


def test_writes_warn_when_content_manager_is_open(config: AcConfig, paths: AcPaths, processes) -> None:
    write(paths.documents_cfg / "video.ini", "[CAMERA]\nMODE=DEFAULT\n")
    processes.cm_running = True
    assert "Content Manager" in config.set("cfg/video.ini", "CAMERA", "MODE", "OPENVR")["warning"]
    assert "Content Manager" in config.replace_text("cfg/video.ini", "OPENVR", "DEFAULT")["warning"]
    processes.cm_running = False
    assert config.set("cfg/video.ini", "CAMERA", "MODE", "OPENVR")["warning"] is None


def test_list_modes_reports_current_mode(config: AcConfig, paths: AcPaths) -> None:
    make_presets(config, paths)
    config.set_mode("vr", csp_preset="CSP Headset", video_preset="Headset")
    config.set_mode("monitor", csp_preset="CSP Desk", video_preset="Desk")
    config.switch_mode("vr")
    assert config.list_modes()["current"] == "vr"
    config.set("cfg/video.ini", "CAMERA", "MODE", "TRIPLE")
    assert config.list_modes()["current"] is None
