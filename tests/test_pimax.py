import json
import subprocess
from pathlib import Path

import pytest

from simrig_mcp.pimax import logs
from simrig_mcp.pimax.cli import PimaxCli
from simrig_mcp.pimax.server import PimaxTools

FPS_LINES = [
    "[26-11-15 16:35:20.954][23280][info][PSRV] 39516 Info rendering fps:(a:90.00,c:90.00) Missed:(a:0,c:0,bl:0) "
    "Stale:(a:0) Discard:(a:0) GPU: 35% CPU: 60%",
    "[26-11-15 16:35:21.954][23280][info][PSRV] 39516 Warning rendering fps:(a:89.88,c:90.00) Missed:(a:1,c:0,bl:0) "
    "Stale:(a:0) Discard:(a:1) GPU: 37% CPU: 68%",
    "[26-11-15 16:30:00.000][23280][info][PSRV] 1111 Info rendering fps:(a:72.00,c:72.00) Missed:(a:0,c:0,bl:0) "
    "Stale:(a:0) Discard:(a:0) GPU: 10% CPU: 5%",
    "unrelated line",
]


def test_parse_sessions_and_summary(tmp_path: Path) -> None:
    log = tmp_path / "pvr_srv_log_1.txt"
    log.write_text("\n".join(FPS_LINES), encoding="utf-8")
    sessions = logs.parse_sessions([log])
    assert set(sessions) == {39516, 1111}
    s = logs.summarize(sessions[39516])
    assert s["seconds"] == 2
    assert s["app_frames_missed"] == 1
    assert s["frames_discarded"] == 1
    assert s["pct_seconds_with_warning"] == 50.0
    assert s["fps_compositor_mean"] == 90.0


def test_runtime_stats_by_pid_and_listing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "pvr_srv_log_1.txt").write_text("\n".join(FPS_LINES), encoding="utf-8")
    monkeypatch.setattr(logs, "pid_of", lambda exe: None)
    listed = logs.runtime_stats(list_sessions=True, runtime_dir=tmp_path)
    assert [s["pid"] for s in listed["sessions"]] == [1111, 39516]
    assert logs.runtime_stats(pid=39516, runtime_dir=tmp_path)["fps_app_mean"] == 89.94
    assert logs.runtime_stats(runtime_dir=tmp_path)["pid"] == 39516
    assert not logs.runtime_stats(pid=4, runtime_dir=tmp_path)["ok"]
    assert not logs.runtime_stats(exe="acs", runtime_dir=tmp_path)["ok"]
    assert not logs.runtime_stats(runtime_dir=tmp_path / "empty")["ok"]


def test_settings_state_keeps_last_value_and_drops_gpu_measure(tmp_path: Path) -> None:
    log_dir, runtime = tmp_path / "Log", tmp_path / "runtime"
    log_dir.mkdir()
    runtime.mkdir()
    (log_dir / "PiService__1.log").write_text(
        "2026-11-15 16:00:00 [I] GetIntConfig appId=acs.exe, key=runtime_fov_level, result=0, val=1\n"
        "2026-11-15 16:05:00 [I] GetIntConfig appId=acs.exe, key=runtime_fov_level, result=0, val=2\n"
        "2026-11-15 16:05:01 [I] GetFloatConfig appId=acs.exe, key=zzz_other, result=0, val=0.5\n"
        "2026-11-15 16:05:02 [I] GetFloatConfig appId=acs.exe, key=runtime_pixels_per_display_pixel_rate, result=0, val=1.0\n",
        encoding="utf-8")
    (runtime / "profile.json").write_text(json.dumps({"a": 1, "GpuMeasure": [1, 2]}), encoding="utf-8")
    state = logs.settings_state(log_dir, runtime)
    keys = state["settings_by_app"]["acs.exe"]
    assert list(keys) == ["runtime_pixels_per_display_pixel_rate", "runtime_fov_level", "zzz_other"]
    assert keys["runtime_fov_level"]["value"] == "2"
    assert state["runtime_profile"] == {"a": 1}


class FakeRunner:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.value = "100"

    def __call__(self, cmd, **kwargs) -> subprocess.CompletedProcess:
        self.calls.append(cmd[1:])
        if "set" in cmd:
            self.value = cmd[-1]
            return subprocess.CompletedProcess(cmd, 0, "ok", "")
        return subprocess.CompletedProcess(cmd, 0, "[transport] connected\n" + json.dumps({"value": self.value}), "")


def test_pimax_set_requires_confirm_and_validates(tmp_path: Path) -> None:
    runner = FakeRunner()
    tools = PimaxTools(cli=PimaxCli(Path("pimax.exe"), runner=runner), data_dir=tmp_path)

    assert not tools.pimax_set("refresh", "120")["ok"]
    assert not tools.pimax_set("brightness", "101")["ok"]
    assert not tools.pimax_set("overlay_scale", "abc")["ok"]

    dry = tools.pimax_set("local_dimming", "60")
    assert dry["dry_run"] and dry["current"] == {"value": "100"}
    assert not any("set" in c for c in runner.calls)

    done = tools.pimax_set("local_dimming", "60", confirm=True)
    assert done["ok"] and done["before"] == {"value": "100"} and done["after"] == {"value": "60"}
    assert ["display", "local-dimming", "set", "60"] in runner.calls
    entry = json.loads((tmp_path / "changes.log").read_text(encoding="utf-8").splitlines()[-1])
    assert entry["setting"] == "local_dimming" and entry["value"] == "60"


def test_eye_tracking_uses_on_off_subcommand(tmp_path: Path) -> None:
    runner = FakeRunner()
    tools = PimaxTools(cli=PimaxCli(Path("pimax.exe"), runner=runner), data_dir=tmp_path)
    tools.pimax_set("eye_tracking", "OFF", confirm=True)
    assert ["eye-tracking", "off"] in runner.calls
    assert ["eye-tracking", "status", "--json"] in runner.calls


def test_cli_missing_exe_reports_error() -> None:
    def missing(*args, **kwargs):
        raise FileNotFoundError

    assert "not found" in PimaxCli(Path("x.exe"), runner=missing).run(["status"])["error"]
