import asyncio
import json
from pathlib import Path

from simrig_mcp.shakeit import audit as A
from simrig_mcp.shakeit.server import ShakeItTools, build_server


def container(kind: str, enabled: bool = True, gain: float = 100, filter_type: str = "Default") -> dict:
    return {"ContainerType": kind, "IsEnabled": enabled, "Gain": gain, "Filter": {"FilterType": filter_type},
            "Output": {"OutputType": "Sine", "Frequency": 40}}


def settings(effects: list[dict], manager: dict, profile_gain: float = 100) -> dict:
    return {"activeProfileId": "p1", "GlobalGain": 100, "OutputManager": manager,
            "Profiles": [{"ProfileId": "p0", "Name": "Other", "EffectsContainers": []},
                         {"ProfileId": "p1", "Name": "Active", "GlobalGain": profile_gain, "EffectsContainers": effects}]}


def bass(effects: list[dict], highpass: bool = True, lowpass: bool = True) -> dict:
    device = {"Name": "Shaker amp", "IsEnabled": True, "LatencyMode": 2, "UseHighPassFilter": highpass,
              "HighPassFilter": 20, "UseLowPassFilter": lowpass, "LowPassFilter": 120,
              "GlobalChannelsSettings": {"Quad": {"MapsStore": "0;1;100;FL;;|1;1;100;FR;;"}}}
    return settings(effects, {"ChannelsSettingsV3": [device]})


def motors(effects: list[dict], routes: dict[str, str], enabled: bool = True) -> dict:
    store = {effect: {"FrontLeft": {"MapsStore": maps}} for effect, maps in routes.items()}
    return settings(effects, {"ArduinoSettings": {"IsEnabled": enabled, "EffectToChannelsMapStore": store},
                              "FanatecSettings": {"IsEnabled": False, "EffectToChannelsMapStore": {}}})


def titles(result: dict) -> list[str]:
    return [f["title"] for f in result["findings"]]


def test_parse_maps_reads_channel_enabled_gain_name() -> None:
    assert A.parse_maps("0;1;100;FL;;|1;0;35.5;FR;;|junk") == [
        {"channel": 0, "enabled": True, "gain": 100.0, "name": "FL"},
        {"channel": 1, "enabled": False, "gain": 35.5, "name": "FR"}]
    assert A.parse_maps(None) == []


def test_active_profile_falls_back_to_first() -> None:
    data = settings([], {})
    assert A.active_profile(data)["Name"] == "Active"
    data["activeProfileId"] = "missing"
    assert A.active_profile(data)["Name"] == "Other"
    assert A.active_profile(None) is None


def test_event_on_several_devices_is_flagged() -> None:
    result = A.audit(bass([container("ABSActiveEffectContainer")]),
                     motors([container("ABSActiveEffectContainer")], {"ABSActiveEffectContainer": "0;1;80;;;"}),
                     {"AbsEnabled": True})
    assert "ABS is rendered by 3 devices (bass shakers, motors, belt)" in titles(result)


def test_unrouted_motor_effect_does_not_count_as_owner() -> None:
    result = A.audit(bass([container("ABSActiveEffectContainer")]),
                     motors([container("ABSActiveEffectContainer")], {"ABSActiveEffectContainer": "0;0;80;;;"}))
    assert not any(t.startswith("ABS is rendered") for t in titles(result))
    assert any(t.startswith("Motor effects enabled but not routed") for t in titles(result))


def test_disabled_motor_output_routes_nothing() -> None:
    result = A.audit(None, motors([container("ABSActiveEffectContainer")], {"ABSActiveEffectContainer": "0;1;80;;;"},
                                  enabled=False))
    assert result["motors"]["effects"][0]["routed"] is False
    assert not any("not routed" in t for t in titles(result))


def test_profile_with_own_output_settings_overrides_global_routing() -> None:
    data = motors([container("RPMContainer"), container("JumpContainer")],
                  {"RPMContainer": "0;0;100;;;", "JumpContainer": "0;1;100;;;"})
    profile = data["Profiles"][1]
    profile["IncludeOutputSettingsInProfile"] = True
    profile["OutputManager"] = {"ArduinoSettings": {"IsEnabled": True, "EffectToChannelsMapStore": {
        "RPMContainer": {"All": {"MapsStore": "0;1;85;;;|1;1;85;;;"}},
        "JumpContainer": {"Front": {"MapsStore": "0;0;100;;;"}}}}}
    routed = {e["effect"]: e["routed"] for e in A.audit(None, data)["motors"]["effects"]}
    assert routed == {"RPMContainer": True, "JumpContainer": False}

    profile["IncludeOutputSettingsInProfile"] = False
    routed = {e["effect"]: e["routed"] for e in A.audit(None, data)["motors"]["effects"]}
    assert routed == {"RPMContainer": False, "JumpContainer": True}


def test_stacked_continuous_effects_and_redundant_pairs() -> None:
    fx = [container(k, gain=90) for k in ("SpeedContainer", "LocalizedSpeedContainer", "RPMContainer",
                                          "RoadTextureContainer", "WheelsRumbleContainer")]
    result = A.audit(bass(fx), None)
    t = titles(result)
    assert "5 continuous effects on the bass shakers" in t
    assert "Redundant pair on the bass shakers: SpeedContainer + LocalizedSpeedContainer" in t
    assert "Redundant pair on the bass shakers: WheelsRumbleContainer + RoadTextureContainer" in t
    gain = next(f for f in result["findings"] if f["title"].startswith("Bass gain sum"))
    assert gain["severity"] == "warn" and "continuous 450%" in gain["title"]


def test_clean_profile_has_only_info() -> None:
    result = A.audit(bass([container("ABSActiveEffectContainer"), container("RPMContainer", gain=60)]),
                     motors([container("WheelsLockContainer")], {"WheelsLockContainer": "0;1;100;;;"}))
    assert {f["severity"] for f in result["findings"]} == {"info"}


def test_missing_filters_are_reported() -> None:
    t = titles(A.audit(bass([], highpass=False, lowpass=False), None))
    assert "Shaker amp: high-pass filter off" in t and "Shaker amp: low-pass filter off" in t


def test_belt_findings_and_summary_keep_only_tuning_keys() -> None:
    belt = {"AbsEnabled": True, "AbsFrequency": 10, "AbsAmplitude": 28, "HeaveEnabled": True, "SurgeMaxG": 2.5,
            "MinAngle": 10, "ComPort": "COM3"}
    result = A.audit(None, None, belt)
    assert "Belt renders ABS pulses (10 Hz, amplitude 28)" in titles(result)
    assert "Belt heave is on" in titles(result)
    assert "ComPort" not in result["belt"] and "MinAngle" not in result["belt"]


def write_common(folder: Path, bass_data: dict | None, motors_data: dict | None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    if bass_data is not None:
        (folder / A.BASS_FILE).write_text("﻿" + json.dumps(bass_data), encoding="utf-8")
    if motors_data is not None:
        (folder / A.MOTORS_FILE).write_text(json.dumps(motors_data), encoding="utf-8")
    return folder


def test_audit_dir_reads_files_with_bom_and_reports_missing(tmp_path: Path) -> None:
    common = write_common(tmp_path / "Common", bass([container("RPMContainer")]), None)
    result = A.audit_dir(common)
    assert result["ok"] and result["bass"]["profile"] == "Active"
    assert not A.audit_dir(tmp_path / "empty")["ok"]


def test_cli_prints_findings(tmp_path: Path, capsys) -> None:
    common = write_common(tmp_path / "Common", bass([], highpass=False), None)
    assert A.main([str(common)]) == 0
    out = capsys.readouterr().out
    assert "[INFO] Shaker amp: high-pass filter off" in out
    assert A.main([str(tmp_path / "nope")]) == 1


def test_server_tools(tmp_path: Path) -> None:
    common = write_common(tmp_path / "Common", bass([container("RPMContainer")]),
                          motors([container("WheelsLockContainer")], {"WheelsLockContainer": "0;1;100;;;"}))
    tools = ShakeItTools(common)
    names = {t.name for t in asyncio.run(build_server(tools, read_only=False).list_tools())}
    assert names == {"shakeit_audit", "shakeit_effects", "shakeit_outputs", "shakeit_profiles",
                     "shakeit_set_profile", "shakeit_undo"}
    read_only = {t.name for t in asyncio.run(build_server(tools, read_only=True).list_tools())}
    assert read_only == {"shakeit_audit", "shakeit_effects", "shakeit_outputs", "shakeit_profiles"}
    assert tools.shakeit_effects("motors")["effects"][0]["routed"] is True
    assert not tools.shakeit_effects("wheel")["ok"]
    outputs = tools.shakeit_outputs()
    assert outputs["bass_outputs"][0]["device"] == "Shaker amp"
    assert {r["output"] for r in outputs["motor_routing"]} == {"ArduinoSettings"}
