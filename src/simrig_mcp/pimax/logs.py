"""Read-only parsing of Pimax runtime logs.

PiService logs every setting it reads ("Get*Config appId=<app>, key=<key>, result=<r>, val=<v>"), which is the only
place the per-app render settings in effect are visible. The compositor log (pvr_srv_log_*.txt) writes one line per
second per VR session with app/compositor FPS and missed/stale/discarded frames. The PimaxClient config.json holds
the login token and is never read.
"""
from __future__ import annotations

import json
import os
import re
import statistics
import subprocess
from pathlib import Path

LOCAL = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
PISERVICE_LOG_DIR = LOCAL / "Pimax" / "PiService" / "Log"
RUNTIME_DIR = LOCAL / "Pimax" / "runtime"

SETTING_LINE = re.compile(r"^(\S+ \S+) .*Get\w*Config appId=([^,]+), key=([^,]+), result=([^,]+), val=(\S*)")
FPS_LINE = re.compile(
    r"^\[(\d\d-\d\d-\d\d \d\d:\d\d:\d\d)\.\d+\]\[\d+\]\[\w+\]\[PSRV\] (\d+) (\w+) rendering "
    r"fps:\(a:([\d.]+),c:([\d.]+)\) Missed:\(a:(\d+),c:(\d+),bl:(\d+)\) Stale:\(a:(\d+)\) Discard:\(a:(\d+)\) "
    r"GPU: (\d+)% CPU: (\d+)%")

KEY_ORDER = [
    "runtime_pixels_per_display_pixel_rate", "piplay_display_quality_level", "runtime_fov_level",
    "runtime_enable_foveated_rendering", "runtime_foveated_rendering_level",
    "runtime_quadviews_rendering_level", "piplay_quadviews_fine_type",
    "runtime_dbg_asw_enable", "runtime_dbg_force_framerate_divide_by",
    "runtime_gpu_upscaling_algorithm", "runtime_gpu_upscaling_sharpness",
]


def newest(directory: Path, pattern: str, n: int) -> list[Path]:
    return sorted(directory.glob(pattern), key=lambda p: p.stat().st_mtime)[-max(1, n):]


def settings_state(log_dir: Path = PISERVICE_LOG_DIR, runtime_dir: Path = RUNTIME_DIR, n_logs: int = 3) -> dict:
    logs = newest(log_dir, "PiService__*.log", n_logs)
    last: dict[tuple[str, str], dict] = {}
    for log in logs:
        with log.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = SETTING_LINE.match(line)
                if m:
                    ts, app, key, result, val = m.groups()
                    last[(app, key)] = {"value": val, "read_at": ts, "result": result}
    apps: dict[str, dict] = {}
    for (app, key), v in last.items():
        apps.setdefault(app, {})[key] = v
    rank = {k: i for i, k in enumerate(KEY_ORDER)}
    apps = {app: dict(sorted(keys.items(), key=lambda kv: (rank.get(kv[0], 99), kv[0]))) for app, keys in apps.items()}
    profile_path = runtime_dir / "profile.json"
    profile = None
    if profile_path.exists():
        profile = json.loads(profile_path.read_text(encoding="utf-8-sig"))
        profile.pop("GpuMeasure", None)
    return {"logs_read": [str(p) for p in logs], "settings_by_app": apps, "runtime_profile": profile,
            "note": "Values observed in the PiService log. A missing key was not observed; it does not mean off."}


def parse_sessions_from_lines(lines) -> dict[int, list[dict]]:
    sessions: dict[int, list[dict]] = {}
    for line in lines:
        m = FPS_LINE.match(line)
        if not m:
            continue
        ts, pid, level, fa, fc, ma, mc, _mbl, st, dc, gpu, cpu = m.groups()
        sessions.setdefault(int(pid), []).append({
            "t": ts, "warn": level == "Warning", "fps_app": float(fa), "fps_comp": float(fc),
            "missed_app": int(ma), "missed_comp": int(mc), "stale": int(st), "discard": int(dc),
            "gpu": int(gpu), "cpu": int(cpu)})
    return sessions


def parse_sessions(files: list[Path]) -> dict[int, list[dict]]:
    sessions: dict[int, list[dict]] = {}
    for f in files:
        with f.open(encoding="utf-8", errors="replace") as fh:
            for pid, rows in parse_sessions_from_lines(fh).items():
                sessions.setdefault(pid, []).extend(rows)
    return sessions


def _pct(values: list[float], q: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(q * (len(s) - 1)))]


def summarize(rows: list[dict]) -> dict:
    seconds = len(rows)
    frames = sum(r["fps_app"] for r in rows)
    fps = [r["fps_app"] for r in rows]
    missed = sum(r["missed_app"] for r in rows)
    return {
        "start": rows[0]["t"], "end": rows[-1]["t"], "seconds": seconds,
        "fps_app_mean": round(statistics.fmean(fps), 2), "fps_app_1pct_low": _pct(fps, 0.01),
        "fps_compositor_mean": round(statistics.fmean(r["fps_comp"] for r in rows), 2),
        "app_frames_missed": missed,
        "pct_frames_missed": round(100 * missed / frames, 3) if frames else None,
        "compositor_frames_missed": sum(r["missed_comp"] for r in rows),
        "frames_stale": sum(r["stale"] for r in rows),
        "frames_discarded": sum(r["discard"] for r in rows),
        "pct_seconds_with_warning": round(100 * sum(r["warn"] for r in rows) / seconds, 2),
        "gpu_pct_mean": round(statistics.fmean(r["gpu"] for r in rows), 1), "gpu_pct_p95": _pct([r["gpu"] for r in rows], .95),
        "cpu_pct_mean": round(statistics.fmean(r["cpu"] for r in rows), 1), "cpu_pct_p95": _pct([r["cpu"] for r in rows], .95),
    }


MIN_SECONDS = 60
# Smallest change that counts, per metric, and whether higher is better. Below these, one run vs one run is noise.
COMPARE_RULES = {
    "fps_app_mean": (2.0, True),
    "fps_app_1pct_low": (3.0, True),
    "pct_frames_missed": (0.5, False),
    "stale_per_minute": (5.0, False),
    "gpu_pct_p95": (5.0, False),
    "cpu_pct_p95": (5.0, False),
}


def _comparable(s: dict) -> dict:
    stale = s.get("frames_stale", 0) * 60 / s["seconds"] if s.get("seconds") else 0
    return {**s, "stale_per_minute": round(stale, 2)}


def compare(before: dict, after: dict) -> dict:
    """Compare two session summaries metric by metric and give a verdict: better, worse, mixed or no clear difference.
    GPU/CPU p95 lower means more headroom at the same settings."""
    b, a = _comparable(before), _comparable(after)
    deltas: dict[str, dict] = {}
    improved: list[str] = []
    worse: list[str] = []
    for metric, (threshold, higher_is_better) in COMPARE_RULES.items():
        if b.get(metric) is None or a.get(metric) is None:
            continue
        delta = round(a[metric] - b[metric], 3)
        deltas[metric] = {"before": b[metric], "after": a[metric], "delta": delta, "threshold": threshold}
        if abs(delta) < threshold:
            continue
        (improved if (delta > 0) == higher_is_better else worse).append(metric)
    if min(b.get("seconds", 0), a.get("seconds", 0)) < MIN_SECONDS:
        return {"verdict": "inconclusive", "reason": f"each session needs at least {MIN_SECONDS} s of driving",
                "deltas": deltas, "improved": improved, "worse": worse}
    verdict = ("mixed" if improved and worse else "better" if improved else "worse" if worse
               else "no clear difference")
    return {"verdict": verdict, "deltas": deltas, "improved": improved, "worse": worse,
            "note": "One run each. Compare the same car, track, weather and time of day, or the difference can be "
                    "the conditions and not the change."}


def pid_of(exe: str) -> int | None:
    name = exe if exe.lower().endswith(".exe") else f"{exe}.exe"
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH", "/FI", f"IMAGENAME eq {name}"], capture_output=True,
                             text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r'"[^"]+","(\d+)"', out)
    return int(m.group(1)) if m else None


def runtime_stats(exe: str = "", pid: int = 0, list_sessions: bool = False, logs: int = 3,
                  runtime_dir: Path = RUNTIME_DIR) -> dict:
    files = newest(runtime_dir, "pvr_srv_log_*.txt", max(1, min(logs, 10)))
    sessions = parse_sessions(files)
    if not sessions:
        return {"ok": False, "error": f"no 'rendering fps' lines in {runtime_dir}"}
    home = pid_of("PimaxHome-Win64-Shipping")
    if list_sessions:
        return {"ok": True, "sessions": [
            {"pid": p, "start": rows[0]["t"], "end": rows[-1]["t"], "seconds": len(rows), "pimax_home": p == home}
            for p, rows in sorted(sessions.items(), key=lambda kv: kv[1][0]["t"])]}
    if not pid and exe:
        pid = pid_of(exe) or 0
        if not pid:
            return {"ok": False, "error": f"{exe} is not running; pass pid (see list_sessions=True)"}
    if not pid:
        candidates = {k: v for k, v in sessions.items() if k != home} or sessions
        pid = max(candidates, key=lambda k: (candidates[k][-1]["t"], len(candidates[k])))
    if pid not in sessions:
        return {"ok": False, "error": f"PID {pid} not in the newest {len(files)} logs (raise logs or use list_sessions)"}
    return {"ok": True, "pid": pid, "logs_read": [str(f) for f in files], **summarize(sessions[pid]),
            "note": "1 sample per second from the Pimax compositor. Missed = frames the app did not deliver in time."}
