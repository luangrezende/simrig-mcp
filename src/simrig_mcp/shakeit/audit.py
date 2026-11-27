"""Offline, read-only audit of SimHub ShakeIt settings (bass shakers, motors and an optional belt tensioner).

The idea behind every finding: each physical event should have one main owner device. The same event rendered
by several devices adds up into noise and masks meaning; several continuous effects on one transducer fight for
amplitude. See docs/simhub-haptics-one-event-one-owner.md.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

BASS_FILE = "ShakeITBassShakersSettingsV2.json"
MOTORS_FILE = "ShakeITMotorsSettingsV2.json"
BELT_FILES = ("SimpartsCintoPlugin.Hub34Simparts.json",)
GUIDE = "docs/simhub-haptics-one-event-one-owner.md"

PULSE_FILTERS = {"PulseFilter"}
CONTINUOUS = {
    "SpeedContainer", "LocalizedSpeedContainer", "RPMContainer", "RPMSoundEffectContainer",
    "RoadTextureContainer", "WheelsRumbleContainer", "WheelsVibrationContainer",
    "AccelerationGforceContainer", "DecelerationGforceContainer", "LateralGforceContainer",
}
TEXTURE_LIKE = {"WheelsVibrationContainer", "WheelsRumbleContainer"}
# physical event -> (ShakeIt container types, belt setting that renders it)
EVENTS = {
    "ABS": ({"ABSActiveEffectContainer"}, "AbsEnabled"),
    "Gear shift": ({"GearEffectContainer"}, "GearPulseEnabled"),
    "Braking (longitudinal decel)": ({"DecelerationGforceContainer"}, "SurgeEnabled"),
    "Acceleration (longitudinal)": ({"AccelerationGforceContainer"}, "SurgeEnabled"),
    "Cornering (lateral G)": ({"LateralGforceContainer"}, "SwayEnabled"),
}
REDUNDANT_PAIRS = [
    ("SpeedContainer", "LocalizedSpeedContainer"),
    ("RPMContainer", "RPMSoundEffectContainer"),
    ("WheelsRumbleContainer", "RoadTextureContainer"),
]
CONTINUOUS_WARN_COUNT = 4
CONTINUOUS_GAIN_WARN = 300


def default_common_dir() -> Path:
    if os.environ.get("SIMHUB_DIR"):
        return Path(os.environ["SIMHUB_DIR"]) / "PluginsData" / "Common"
    return Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "SimHub" / "PluginsData" / "Common"


def load_settings(common: Path) -> dict:
    def read(name: str) -> dict | None:
        path = common / name
        return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else None

    belt = next((b for b in (read(n) for n in BELT_FILES) if b is not None), None)
    return {"bass": read(BASS_FILE), "motors": read(MOTORS_FILE), "belt": belt}


def parse_maps(store: str | None) -> list[dict]:
    """MapsStore is 'channel;enabled;gain;name;;|...'."""
    out = []
    for part in (store or "").split("|"):
        f = part.split(";")
        if len(f) >= 3 and f[0].strip().isdigit():
            try:
                gain = float(f[2] or 0)
            except ValueError:
                gain = 0.0
            out.append({"channel": int(f[0]), "enabled": f[1] == "1", "gain": gain, "name": f[3] if len(f) > 3 else ""})
    return out


def active_profile(data: dict | None) -> dict | None:
    profiles = (data or {}).get("Profiles") or []
    pid = (data or {}).get("activeProfileId")
    return next((p for p in profiles if p.get("ProfileId") == pid), profiles[0] if profiles else None)


def effects(profile: dict | None) -> list[dict]:
    rows = []
    for c in (profile or {}).get("EffectsContainers") or []:
        filt, out = c.get("Filter") or {}, c.get("Output") or {}
        rows.append({
            "effect": c.get("ContainerType"),
            "enabled": bool(c.get("IsEnabled")),
            "gain_pct": c.get("Gain"),
            "filter": filt.get("FilterType"),
            "output": out.get("OutputType"),
            "frequency_hz": out.get("Frequency", out.get("HighFrequency")),
            "continuous": c.get("ContainerType") in CONTINUOUS,
            "pulse": filt.get("FilterType") in PULSE_FILTERS,
        })
    return rows


def output_manager(data: dict | None, profile: dict | None = None) -> dict:
    """The output settings in effect: a profile saved with "include output settings" carries its own."""
    if profile and profile.get("IncludeOutputSettingsInProfile") and profile.get("OutputManager"):
        return profile["OutputManager"]
    return (data or {}).get("OutputManager") or {}


def bass_outputs(data: dict | None, profile: dict | None = None) -> list[dict]:
    rows = []
    for d in output_manager(data, profile).get("ChannelsSettingsV3") or []:
        channels = []
        for mode, v in (d.get("GlobalChannelsSettings") or {}).items():
            channels += [dict(m, mode=mode) for m in parse_maps((v or {}).get("MapsStore"))]
        rows.append({
            "device": d.get("Name"),
            "enabled": bool(d.get("IsEnabled")),
            "latency_mode": d.get("LatencyMode"),
            "lowpass_hz": d.get("LowPassFilter") if d.get("UseLowPassFilter") else None,
            "highpass_hz": d.get("HighPassFilter") if d.get("UseHighPassFilter") else None,
            "audio_mode": d.get("AudioMode"),
            "channels": channels,
        })
    return rows


def motor_outputs(data: dict | None, profile: dict | None = None) -> dict[str, dict]:
    """Every motor output block (Arduino, Fanatec, Simagic, ...) that has an effect-to-channel map."""
    return {name: block for name, block in output_manager(data, profile).items()
            if isinstance(block, dict) and "EffectToChannelsMapStore" in block}


def motor_routing(data: dict | None, profile: dict | None = None) -> list[dict]:
    rows = []
    for output, block in motor_outputs(data, profile).items():
        enabled = bool(block.get("IsEnabled")) and not block.get("ArduinoPluginDisabled", False)
        for effect, positions in (block.get("EffectToChannelsMapStore") or {}).items():
            for position, v in (positions or {}).items():
                channels = [m for m in parse_maps((v or {}).get("MapsStore")) if m["enabled"]]
                rows.append({"output": output, "output_enabled": enabled, "effect": effect, "position": position,
                             "channels": [f"M{m['channel']}@{m['gain']:.0f}%" for m in channels]})
    return rows


def _finding(severity: str, title: str, detail: str) -> dict:
    return {"severity": severity, "title": title, "detail": detail}


def audit(bass: dict | None, motors: dict | None, belt: dict | None = None) -> dict:
    bass_profile, motor_profile = active_profile(bass), active_profile(motors)
    bass_fx, motor_fx = effects(bass_profile), effects(motor_profile)
    routed = {r["effect"] for r in motor_routing(motors, motor_profile) if r["output_enabled"] and r["channels"]}
    for e in bass_fx:
        e["active"] = e["enabled"]
    for e in motor_fx:
        e["routed"] = e["effect"] in routed
        e["active"] = e["enabled"] and e["routed"]
    belt = belt or {}
    findings: list[dict] = []

    for event, (types, belt_flag) in EVENTS.items():
        owners = []
        if any(e["active"] and e["effect"] in types for e in bass_fx):
            owners.append("bass shakers")
        if any(e["active"] and e["effect"] in types for e in motor_fx):
            owners.append("motors")
        if belt.get(belt_flag):
            owners.append("belt")
        if len(owners) > 1:
            findings.append(_finding(
                "warn", f"{event} is rendered by {len(owners)} devices ({', '.join(owners)})",
                f"The same event on several devices adds up and masks its meaning. Pick one owner and keep the others "
                f"silent or clearly different ({GUIDE})."))

    on_bass = {e["effect"] for e in bass_fx if e["enabled"]}
    continuous = [e["effect"] for e in bass_fx if e["enabled"] and e["continuous"]]
    if len(continuous) >= CONTINUOUS_WARN_COUNT:
        findings.append(_finding(
            "warn", f"{len(continuous)} continuous effects on the bass shakers",
            f"On: {', '.join(continuous)}. Continuous effects on the same transducer compete for amplitude: the "
            f"amplifier saturates sooner and short events (ABS, kerbs) get lost."))
    for a, b in REDUNDANT_PAIRS:
        if a in on_bass and b in on_bass:
            findings.append(_finding("warn", f"Redundant pair on the bass shakers: {a} + {b}",
                                     "Both represent the same physical phenomenon; keep one and compare blind."))

    total = sum(e["gain_pct"] or 0 for e in bass_fx if e["enabled"])
    continuous_total = sum(e["gain_pct"] or 0 for e in bass_fx
                           if e["enabled"] and (e["continuous"] or e["effect"] in TEXTURE_LIKE))
    if bass_profile:
        findings.append(_finding(
            "warn" if continuous_total > CONTINUOUS_GAIN_WARN else "info",
            f"Bass gain sum: continuous {continuous_total:.0f}%, all effects {total:.0f}% "
            f"(profile gain {bass_profile.get('GlobalGain')}%, global {(bass or {}).get('GlobalGain')}%)",
            "A headroom heuristic, not a clipping measurement. Real clipping can only be measured on the signal "
            "(record the output by loopback and look for samples at full scale)."))

    for d in bass_outputs(bass, bass_profile):
        if not d["enabled"]:
            continue
        if d["highpass_hz"] is None:
            findings.append(_finding(
                "info", f"{d['device']}: high-pass filter off",
                "Below ~15-20 Hz most transducers spend excursion without useful feel. Check your shaker's range "
                "and try a 15-20 Hz high-pass."))
        if d["lowpass_hz"] is None:
            findings.append(_finding(
                "info", f"{d['device']}: low-pass filter off",
                "Content above ~100-200 Hz is mostly heard, not felt. A low-pass keeps the shaker on tactile duty."))

    if any(r["output_enabled"] for r in motor_routing(motors, motor_profile)):
        unrouted = sorted(e["effect"] for e in motor_fx if e["enabled"] and not e["routed"] and e["effect"])
        if unrouted:
            findings.append(_finding(
                "info", f"Motor effects enabled but not routed to any active channel: {', '.join(unrouted)}",
                "They are on in the profile but no enabled output channel receives them, so they do nothing."))

    if belt:
        if belt.get("AbsEnabled"):
            findings.append(_finding(
                "info", f"Belt renders ABS pulses ({belt.get('AbsFrequency')} Hz, amplitude {belt.get('AbsAmplitude')})",
                "Belt servos are slow for vibration; ABS usually reads better on a pedal or seat shaker."))
        if belt.get("HeaveEnabled"):
            findings.append(_finding(
                "info", "Belt heave is on",
                "Heave on the belt pulls over bumps and kerbs and can be confused with braking. Check it adds something."))

    return {
        "bass": {"profile": (bass_profile or {}).get("Name"), "global_gain": (bass or {}).get("GlobalGain"),
                 "profile_gain": (bass_profile or {}).get("GlobalGain"), "outputs": bass_outputs(bass, bass_profile),
                 "effects": bass_fx},
        "motors": {"profile": (motor_profile or {}).get("Name"), "effects": motor_fx,
                   "routing": motor_routing(motors, motor_profile)},
        "belt": {k: v for k, v in belt.items() if k.endswith(("Enabled", "MaxG", "DeadZone", "Curve", "Smoothing",
                                                                 "Frequency", "Amplitude", "Intensity", "Duration"))},
        "findings": findings,
    }


def audit_dir(common: Path | None = None) -> dict:
    common = common or default_common_dir()
    s = load_settings(common)
    if s["bass"] is None and s["motors"] is None:
        return {"ok": False, "error": f"no ShakeIt settings found in {common} (set SIMHUB_DIR or pass the folder)"}
    return {"ok": True, "source": str(common), **audit(s["bass"], s["motors"], s["belt"])}


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="simrig-mcp shakeit-audit",
                                 description="Read-only audit of SimHub ShakeIt settings (bass shakers, motors, belt).")
    ap.add_argument("common", nargs="?", type=Path, help="SimHub PluginsData\\Common folder (auto-detected)")
    ap.add_argument("--json", action="store_true", help="print the full result as JSON")
    a = ap.parse_args(argv)
    result = audit_dir(a.common)
    if a.json or not result.get("ok"):
        print(json.dumps(result, indent=1, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    print(f"Source: {result['source']}")
    print(f"Bass profile: {result['bass']['profile']} | Motors profile: {result['motors']['profile']}")
    for f in result["findings"]:
        print(f"[{f['severity'].upper()}] {f['title']}\n        {f['detail']}")
    return 0
