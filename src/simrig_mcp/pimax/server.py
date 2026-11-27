"""MCP server "pimax": inspect and adjust a Pimax headset through the official Pimax Play CLI and runtime logs."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from ..compat import FastMCP, env_flag
from . import logs
from .cli import SETTINGS, PimaxCli

DATA_DIR = Path(os.environ.get("PIMAX_MCP_HOME") or logs.LOCAL / "pimax-mcp")


class PimaxTools:
    def __init__(self, cli: PimaxCli | None = None, data_dir: Path = DATA_DIR,
                 piservice_log_dir: Path = logs.PISERVICE_LOG_DIR, runtime_dir: Path = logs.RUNTIME_DIR):
        self.cli = cli or PimaxCli()
        self.changes_log = data_dir / "changes.log"
        self.piservice_log_dir = piservice_log_dir
        self.runtime_dir = runtime_dir

    def pimax_status(self) -> dict:
        """Connection to Pimax Play, service and headset (name, connected)."""
        return self.cli.run(["status"])

    def pimax_doctor(self) -> dict:
        """Pimax Play's own diagnostics (WebSocket, service, DLL, headset, USB, DisplayPort)."""
        return self.cli.run(["doctor"])

    def pimax_settings(self) -> dict:
        """Render quality, brightness, local dimming, overlay scale and eye-tracking status."""
        return {name: self.cli.read_setting(name) for name in SETTINGS}

    def pimax_runtime_state(self, logs_to_read: int = 3) -> dict:
        """Per-app runtime settings in effect (render scale, FOV, foveated, quad views, smart smoothing, upscaling),
        read from the PiService log. Shows what the CLI cannot. Read-only."""
        return logs.settings_state(self.piservice_log_dir, self.runtime_dir, max(1, min(logs_to_read, 10)))

    def pimax_runtime_stats(self, exe: str = "", pid: int = 0, list_sessions: bool = False, logs_to_read: int = 3) -> dict:
        """App and compositor FPS, missed/stale/discarded frames, GPU% and CPU% for one VR session, from the Pimax
        compositor log. exe='acs' picks Assetto Corsa (run while the game is open or right after). list_sessions=True
        lists sessions by PID. Read-only."""
        return logs.runtime_stats(exe, pid, list_sessions, logs_to_read, self.runtime_dir)

    def pimax_set(self, setting: str, value: str, confirm: bool = False) -> dict:
        """Change one Pimax setting: quality (auto|low|mid|high|custom), brightness (0-100), local_dimming (0-100),
        overlay_scale (0.5-1.5), eye_tracking (on|off). Without confirm=True it only shows the current value; pass
        confirm=True only after the user approved the change. Before/after are appended to changes.log."""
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
    fns = [tools.pimax_status, tools.pimax_doctor, tools.pimax_settings, tools.pimax_runtime_state,
           tools.pimax_runtime_stats]
    if not read_only:
        fns.append(tools.pimax_set)
    for fn in fns:
        mcp.tool(name=fn.__name__)(fn)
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
