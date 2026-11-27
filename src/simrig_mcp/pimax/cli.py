"""Wrapper around the official Pimax Play CLI (pimax.exe). Needs Pimax Play (PimaxClient) running."""
from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

DEFAULT_CLI = (Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
               / "Pimax" / "PimaxClient" / "pimaxui" / "resources" / "pimaxcli" / "pimax.exe")


def _float_between(lo: float, hi: float) -> Callable[[str], bool]:
    def check(v: str) -> bool:
        try:
            return lo <= float(v) <= hi
        except ValueError:
            return False
    return check


def _int_between(lo: int, hi: int) -> Callable[[str], bool]:
    return lambda v: v.isdigit() and lo <= int(v) <= hi


SETTINGS: dict[str, tuple[list[str], list[str], Callable[[str], bool]]] = {
    "quality": (["graphics", "quality", "get"], ["graphics", "quality", "set"],
                lambda v: v in {"auto", "low", "mid", "high", "custom"}),
    "brightness": (["display", "brightness", "get"], ["display", "brightness", "set"], _int_between(0, 100)),
    "local_dimming": (["display", "local-dimming", "get"], ["display", "local-dimming", "set"], _int_between(0, 100)),
    "overlay_scale": (["graphics", "overlay-scale", "get"], ["graphics", "overlay-scale", "set"], _float_between(0.5, 1.5)),
    "eye_tracking": (["eye-tracking", "status"], ["eye-tracking"], lambda v: v in {"on", "off"}),
}


class PimaxCli:
    def __init__(self, exe: Path | None = None, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run):
        self.exe = exe or Path(os.environ.get("PIMAX_CLI") or DEFAULT_CLI)
        self._runner = runner

    def run(self, args: list[str], json_out: bool = True, timeout: int = 30) -> dict:
        cmd = [str(self.exe), *args, *(["--json"] if json_out else [])]
        try:
            p = self._runner(cmd, capture_output=True, text=True, timeout=timeout,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except FileNotFoundError:
            return {"ok": False, "error": f"pimax.exe not found at {self.exe} (set PIMAX_CLI)"}
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "timeout: is Pimax Play running?"}
        out = (p.stdout or "").strip()
        if json_out:
            for line in reversed(out.splitlines()):
                line = line.strip()
                if line.startswith("{"):
                    try:
                        return json.loads(line)
                    except json.JSONDecodeError:
                        break
        err = "\n".join(line for line in (p.stderr or "").splitlines() if "[transport]" not in line).strip()
        return {"ok": p.returncode == 0, "stdout": out, "error": err or None}

    def read_setting(self, name: str) -> dict:
        return self.run(SETTINGS[name][0])

    def write_setting(self, name: str, value: str) -> dict:
        return self.run([*SETTINGS[name][1], value], json_out=False)
