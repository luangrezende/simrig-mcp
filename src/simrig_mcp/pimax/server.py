"""MCP server "pimax": inspect and adjust a Pimax headset through the official Pimax Play CLI and runtime logs."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from ..compat import FastMCP, add_tool, env_flag
from . import logs
from .cli import SETTINGS, PimaxCli

LogsToRead = Annotated[int, Field(description="How many recent log files to scan (1-10); raise it for older sessions.")]
ExeName = Annotated[str, Field(description="Game executable without '.exe' to pick its latest session, e.g. 'acs' for "
                                           "Assetto Corsa; '' = any app.")]
SessionPid = Annotated[int, Field(description="Process id of a specific session (see list_sessions); 0 = not used.")]
ListSessions = Annotated[bool, Field(description="true returns the list of sessions by PID instead of one summary.")]
SessionLabel = Annotated[str, Field(description="Name to save the session under, e.g. 'before vrs': letters, digits, "
                                                "spaces, '.', '_' or '-', max 60.")]
SessionRef = Annotated[str, Field(description="A label saved with pimax_save_session, a PID, or 'latest'.")]
PimaxSetting = Annotated[Literal["quality", "brightness", "local_dimming", "overlay_scale", "eye_tracking"], Field(
    description="Setting to change.")]
PimaxValue = Annotated[str, Field(description="New value: quality auto|low|mid|high|custom, brightness 0-100, "
                                              "local_dimming 0-100, overlay_scale 0.5-1.5, eye_tracking on|off.")]
Confirm = Annotated[bool, Field(description="false (default) only previews; true applies, only after the user approved.")]

DATA_DIR = Path(os.environ.get("PIMAX_MCP_HOME") or logs.LOCAL / "pimax-mcp")
SESSION_LABEL = re.compile(r"^[\w .-]{1,60}$")


class PimaxTools:
    def __init__(self, cli: PimaxCli | None = None, data_dir: Path = DATA_DIR,
                 piservice_log_dir: Path = logs.PISERVICE_LOG_DIR, runtime_dir: Path = logs.RUNTIME_DIR):
        self.cli = cli or PimaxCli()
        self.changes_log = data_dir / "changes.log"
        self.sessions_dir = data_dir / "sessions"
        self.piservice_log_dir = piservice_log_dir
        self.runtime_dir = runtime_dir

    def pimax_status(self) -> dict:
        """Check that Pimax Play, its service and the headset are connected (headset name, connected flag), through the
        official Pimax Play CLI. Use it first when the headset seems absent; for a full diagnosis of what is broken
        use pimax_doctor."""
        return self.cli.run(["status"])

    def pimax_doctor(self) -> dict:
        """Run Pimax Play's own diagnostics: WebSocket, service, DLL, headset, USB and DisplayPort checks, each with its
        result. Use it when pimax_status says something is disconnected or the headset will not start; it only reads,
        it changes nothing."""
        return self.cli.run(["doctor"])

    def pimax_settings(self) -> dict:
        """Read the headset settings the Pimax Play CLI exposes: render quality, brightness, local dimming, overlay scale
        and eye-tracking status. Use it before pimax_set to know the current values; per-game render scale, FOV and
        foveated settings are not here but in pimax_runtime_state."""
        return {name: self.cli.read_setting(name) for name in SETTINGS}

    def pimax_runtime_state(self, logs_to_read: LogsToRead = 3) -> dict:
        """Show the per-app settings the Pimax runtime actually applied (render scale, FOV, foveated rendering, quad
        views, smart smoothing, upscaling), read from the PiService log. Use it to confirm a game really got the
        setting you chose in Pimax Play, which the CLI cannot show; for performance numbers use pimax_runtime_stats."""
        return logs.settings_state(self.piservice_log_dir, self.runtime_dir, max(1, min(logs_to_read, 10)))

    def pimax_runtime_stats(
            self, exe: ExeName = "", pid: SessionPid = 0, list_sessions: ListSessions = False, logs_to_read: LogsToRead = 3
    ) -> dict:
        """Measure one VR session from the Pimax compositor log: app and compositor FPS, missed/stale/discarded frames,
        GPU% and CPU%. Use it while the game is open or right after; exe='acs' picks Assetto Corsa, list_sessions=True
        lists the sessions by PID to pick one. To keep a session for later or compare two, use pimax_save_session and
        pimax_compare."""
        return logs.runtime_stats(exe, pid, list_sessions, logs_to_read, self.runtime_dir)

    def _resolve_session(self, ref: str, logs_to_read: int) -> dict:
        if ref == "latest" or ref.isdigit():
            stats = logs.runtime_stats(pid=0 if ref == "latest" else int(ref), logs=logs_to_read,
                                       runtime_dir=self.runtime_dir)
            if not stats.get("ok"):
                return stats
            return {"ok": True, "label": ref, "pid": stats["pid"], "summary": stats}
        path = self.sessions_dir / f"{ref}.json"
        if not SESSION_LABEL.match(ref) or not path.exists():
            return {"ok": False, "error": f"no saved session '{ref}'",
                    "saved": sorted(p.stem for p in self.sessions_dir.glob("*.json"))}
        return {"ok": True, **json.loads(path.read_text(encoding="utf-8"))}

    def pimax_save_session(
            self, label: SessionLabel, exe: ExeName = "", pid: SessionPid = 0, logs_to_read: LogsToRead = 3
    ) -> dict:
        """Save the summary of one VR session under a label (e.g. 'before vrs') in this server's data folder, so
        pimax_compare can use it after the Pimax logs rotate. The session is picked like pimax_runtime_stats (exe,
        pid, or the latest). A label that already exists is overwritten. Only this server's own folder is written,
        never Pimax settings."""
        if not SESSION_LABEL.match(label):
            return {"ok": False, "error": "label: letters, digits, spaces, '.', '_' or '-' (max 60)"}
        stats = logs.runtime_stats(exe, pid, False, logs_to_read, self.runtime_dir)
        if not stats.get("ok"):
            return stats
        record = {"label": label, "saved_at": datetime.now().isoformat(timespec="seconds"), "pid": stats["pid"],
                  "summary": stats}
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        (self.sessions_dir / f"{label}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1),
                                                         encoding="utf-8")
        return {"ok": True, **record}

    def pimax_compare(self, before: SessionRef, after: SessionRef = "latest", logs_to_read: LogsToRead = 3) -> dict:
        """Tell whether a change helped by comparing two VR sessions: FPS mean and 1% low, % frames missed, stale frames
        per minute and GPU/CPU p95, each with the threshold its delta must pass, plus a verdict (better, worse, mixed,
        no clear difference, inconclusive). Use it after a settings change and a new stint; save the 'before' session
        first with pimax_save_session. Either session shorter than 60 s gives 'inconclusive'."""
        b = self._resolve_session(before, logs_to_read)
        if not b.get("ok"):
            return b
        a = self._resolve_session(after, logs_to_read)
        if not a.get("ok"):
            return a
        return {"ok": True, "before": {"label": b["label"], "pid": b["pid"]},
                "after": {"label": a["label"], "pid": a["pid"]}, **logs.compare(b["summary"], a["summary"])}

    def pimax_set(self, setting: PimaxSetting, value: PimaxValue, confirm: Confirm = False) -> dict:
        """Change one headset setting through the Pimax Play CLI. Without confirm=True it only returns the current value
        and what would change; pass confirm=True only after the user approved. Values are validated per setting, and
        before/after are appended to changes.log; there is no automatic undo, so note the old value (pimax_settings)
        to set it back."""
        if setting not in SETTINGS:
            return {"ok": False, "error": f"unknown setting. Use: {', '.join(SETTINGS)}"}
        value = str(value).strip().lower()
        if not SETTINGS[setting][2](value):
            return {"ok": False, "error": f"invalid value for {setting}: {value}"}
        before = self.cli.read_setting(setting)
        if not confirm:
            return {"ok": False, "dry_run": True, "current": before,
                    "error": "Not applied: confirm with the user, then call again with confirm=True."}
        result = self.cli.write_setting(setting, value)
        after = self.cli.read_setting(setting)
        self.changes_log.parent.mkdir(parents=True, exist_ok=True)
        with self.changes_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "setting": setting, "value": value,
                                "before": before, "result": result, "after": after}, ensure_ascii=False) + "\n")
        return {"ok": bool(result.get("ok")), "before": before, "after": after, "result": result}


def build_server(tools: PimaxTools | None = None, read_only: bool | None = None) -> FastMCP:
    tools = tools or PimaxTools()
    if read_only is None:
        read_only = env_flag(os.environ.get("PIMAX_MCP_READ_ONLY"))
    mcp = FastMCP("pimax")
    for fn in (tools.pimax_status, tools.pimax_doctor, tools.pimax_settings, tools.pimax_runtime_state,
               tools.pimax_runtime_stats, tools.pimax_compare):
        add_tool(mcp, fn, fn.__name__, read_only=True)
    add_tool(mcp, tools.pimax_save_session, "pimax_save_session", read_only=False)
    if not read_only:
        add_tool(mcp, tools.pimax_set, "pimax_set", read_only=False, destructive=True)
    return mcp


def main() -> None:
    import sys

    if "--selftest" in sys.argv:
        t = PimaxTools()
        print(json.dumps({"status": t.pimax_status(), "settings": t.pimax_settings()}, ensure_ascii=False, indent=1))
        return
    build_server().run()


if __name__ == "__main__":
    main()
