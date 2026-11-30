from pathlib import Path

import pytest

from simrig_mcp.pimax import logs
from simrig_mcp.pimax.server import PimaxTools


def line(pid: int, sec: int, fps: float, missed: int = 0, stale: int = 0, gpu: int = 60) -> str:
    level = "Warning" if missed else "Info"
    return (f"[26-11-30 10:{sec // 60:02d}:{sec % 60:02d}.000][1][info][PSRV] {pid} {level} rendering "
            f"fps:(a:{fps:.2f},c:90.00) Missed:(a:{missed},c:0,bl:0) Stale:(a:{stale}) Discard:(a:0) "
            f"GPU: {gpu}% CPU: 50%")


def session(pid: int, seconds: int, fps: float, missed_every: int = 0, gpu: int = 60) -> list[str]:
    return [line(pid, s, fps, 1 if missed_every and s % missed_every == 0 else 0, gpu=gpu) for s in range(seconds)]


def summary(seconds: int, fps: float, missed_every: int = 0, gpu: int = 60) -> dict:
    rows = logs.parse_sessions_from_lines(session(1, seconds, fps, missed_every, gpu))[1]
    return logs.summarize(rows)


def test_compare_flags_better_when_missed_frames_drop() -> None:
    result = logs.compare(summary(120, 85, missed_every=1), summary(120, 89))
    assert result["verdict"] == "better"
    assert "pct_frames_missed" in result["improved"]
    assert result["worse"] == []


def test_compare_flags_worse_when_fps_drops() -> None:
    result = logs.compare(summary(120, 89), summary(120, 80, missed_every=4))
    assert result["verdict"] == "worse"
    assert "fps_app_mean" in result["worse"]


def test_compare_small_differences_are_no_clear_difference() -> None:
    assert logs.compare(summary(120, 89), summary(120, 88.5))["verdict"] == "no clear difference"


def test_compare_short_sessions_are_inconclusive() -> None:
    result = logs.compare(summary(30, 85, missed_every=5), summary(120, 89))
    assert result["verdict"] == "inconclusive" and "60" in result["reason"]


def test_compare_mixed_when_one_metric_improves_and_another_regresses() -> None:
    result = logs.compare(summary(120, 89, gpu=60), summary(120, 85, gpu=40))
    assert result["verdict"] == "mixed"


def test_save_and_compare_sessions_by_label(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "pvr_srv_log_1.txt").write_text("\n".join(session(111, 120, 84, missed_every=5) + session(222, 120, 89)),
                                               encoding="utf-8")
    monkeypatch.setattr(logs, "pid_of", lambda exe: None)
    tools = PimaxTools(cli=object(), data_dir=tmp_path / "data", runtime_dir=runtime)

    saved = tools.pimax_save_session("before vrs", pid=111)
    assert saved["ok"] and saved["summary"]["seconds"] == 120
    assert tools.pimax_save_session("../evil", pid=111)["ok"] is False

    result = tools.pimax_compare("before vrs", "222")
    assert result["ok"] and result["verdict"] == "better"
    assert result["before"]["label"] == "before vrs"

    missing = tools.pimax_compare("nope", "latest")
    assert not missing["ok"] and missing["saved"] == ["before vrs"]
