"""MCP server "shakeit": audit SimHub ShakeIt settings (bass shakers, motors, belt) and switch the active profile."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from ..compat import FastMCP, add_tool, env_flag
from . import audit as A

Device = Annotated[Literal["bass", "motors"], Field(description="'bass' = bass shakers (sound outputs), 'motors' = "
                                                                "vibration motors (Arduino, Fanatec, belt...).")]
ProfileRef = Annotated[str, Field(description="Profile name or id, as listed by shakeit_profiles.")]
GameName = Annotated[str, Field(description="SimHub game code whose last profile is set, e.g. 'assettocorsa', "
                                            "'assettocorsacompetizione'.")]
Confirm = Annotated[bool, Field(description="false (default) only previews; true applies, only after the user approved.")]
BackupRef = Annotated[str, Field(description="Backup folder name from a previous shakeit_set_profile result; "
                                             "'' = the most recent.")]

DATA_DIR = Path(os.environ.get("SHAKEIT_MCP_HOME")
                or Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "shakeit-mcp")
DEVICE_FILES = {"bass": A.BASS_FILE, "motors": A.MOTORS_FILE}


def simhub_running() -> bool:
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH", "/FI", "IMAGENAME eq SimHubWPF.exe"], capture_output=True,
                             text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "simhubwpf.exe" in out.lower()


class ShakeItTools:
    def __init__(self, common: Path | None = None, data_dir: Path = DATA_DIR,
                 simhub_running: Callable[[], bool] = simhub_running):
        self.common = common
        self.backups = data_dir / "backups"
        self.changes_log = data_dir / "changes.log"
        self._simhub_running = simhub_running

    def _settings(self) -> tuple[Path, dict]:
        common = self.common or A.default_common_dir()
        return common, A.load_settings(common)

    def _file(self, device: str) -> Path:
        return (self.common or A.default_common_dir()) / DEVICE_FILES[device]

    def shakeit_audit(self) -> dict:
        """Audit the active SimHub ShakeIt profiles for problems: the same event rendered by several devices (bass
        shakers, motors, belt), stacked continuous effects, redundant effect pairs, gain headroom, filters and motor
        effects routed nowhere. Use it first when vibration feels muddy or too strong; for the raw effect list use
        shakeit_effects. Reads SimHub's settings files, so SimHub may stay closed."""
        return A.audit_dir(self.common)

    def shakeit_effects(self, device: Device = "bass") -> dict:
        """List every effect of the active profile for one device: enabled, gain, filter, output type and, for motors,
        whether it is routed to an enabled channel. Use it to inspect one device in detail; shakeit_audit gives the
        cross-device findings and shakeit_outputs the routing table."""
        if device not in DEVICE_FILES:
            return {"ok": False, "error": "device must be 'bass' or 'motors'"}
        result = A.audit_dir(self.common)
        if not result.get("ok"):
            return result
        return {"ok": True, "profile": result[device]["profile"], "effects": result[device]["effects"]}

    def shakeit_outputs(self) -> dict:
        """Show where the vibration goes: bass shaker sound outputs (filters, latency mode, channels) and the motor
        routing table (effect and wheel position -> motor channels with gain) for every motor output (Arduino,
        Fanatec, ...). Use it when an effect is enabled but not felt; per-effect settings are in shakeit_effects."""
        common, s = self._settings()
        return {"ok": True, "source": str(common), "bass_outputs": A.bass_outputs(s["bass"], A.active_profile(s["bass"])),
                "motor_routing": A.motor_routing(s["motors"], A.active_profile(s["motors"]))}

    def shakeit_profiles(self, device: Device = "bass") -> dict:
        """List the ShakeIt profiles of one device: name, id, whether it is active and which games load it. Use it to get
        a valid profile name or id for shakeit_set_profile."""
        if device not in DEVICE_FILES:
            return {"ok": False, "error": "device must be 'bass' or 'motors'"}
        path = self._file(device)
        if not path.exists():
            return {"ok": False, "error": f"not found: {path}"}
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        games = data.get("LastGameProfiles") or {}
        active = data.get("activeProfileId")
        profiles = [{"name": p.get("Name"), "id": p.get("ProfileId"), "active": p.get("ProfileId") == active,
                     "used_for_games": sorted(g for g, pid in games.items() if pid == p.get("ProfileId"))}
                    for p in data.get("Profiles") or []]
        return {"ok": True, "device": device, "active": next((p["name"] for p in profiles if p["active"]), None),
                "profiles": profiles}

    def shakeit_set_profile(
            self, device: Device, profile: ProfileRef, game: GameName = "assettocorsa", confirm: Confirm = False
    ) -> dict:
        """Make a ShakeIt profile the active one for a device and the one SimHub loads for a game. SimHub must be closed
        (it keeps settings in memory and saves them on exit). Without confirm=True it only shows what would change;
        pass confirm=True only after the user approved. Only activeProfileId and LastGameProfiles[game] change, the
        rest of the file is kept byte for byte, and the file is backed up so shakeit_undo restores it."""
        listing = self.shakeit_profiles(device)
        if not listing.get("ok"):
            return listing
        target = next((p for p in listing["profiles"] if profile in (p["name"], p["id"])), None)
        if target is None:
            return {"ok": False, "error": f"no profile '{profile}'", "available": [p["name"] for p in listing["profiles"]]}
        if not re.fullmatch(r"[\w-]{1,40}", game):
            return {"ok": False, "error": "game: the SimHub game code, e.g. assettocorsa"}
        plan = {"device": device, "from": listing["active"], "to": target["name"], "game": game}
        if not confirm:
            return {"ok": False, "dry_run": True, **plan,
                    "error": "Not applied: confirm with the user, then call again with confirm=True."}
        if self._simhub_running():
            return {"ok": False, **plan, "error": "close SimHub first: it would overwrite the change when it exits"}
        path = self._file(device)
        raw = path.read_bytes()
        bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw[3:].decode("utf-8") if bom else raw.decode("utf-8")
        new_text, n = re.subn(r'("activeProfileId"\s*:\s*")[^"]*(")', lambda m: m.group(1) + target["id"] + m.group(2),
                              text, count=1)
        block = re.search(r'"LastGameProfiles"\s*:\s*\{[^{}]*\}', new_text)
        if n != 1 or block is None:
            return {"ok": False, **plan, "error": "unexpected settings layout; nothing changed"}
        segment = block.group(0)
        key = re.compile(rf'("{re.escape(game)}"\s*:\s*")[^"]*(")')
        if key.search(segment):
            segment = key.sub(lambda m: m.group(1) + target["id"] + m.group(2), segment, count=1)
        else:
            newline = "\r\n" if "\r\n" in text else "\n"
            segment = re.sub(r"\{", lambda m: "{" + f'{newline}    "{game}": "{target["id"]}",', segment, count=1)
        new_text = new_text[:block.start()] + segment + new_text[block.end():]
        data = json.loads(new_text)
        if data.get("activeProfileId") != target["id"] or data.get("LastGameProfiles", {}).get(game) != target["id"]:
            return {"ok": False, **plan, "error": "edit did not verify; nothing changed"}
        backup = self.backups / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{device}"
        backup.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup / path.name)
        (backup / "manifest.json").write_text(json.dumps({"original": str(path), **plan}, ensure_ascii=False),
                                              encoding="utf-8")
        path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + new_text.encode("utf-8"))
        self.changes_log.parent.mkdir(parents=True, exist_ok=True)
        with self.changes_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "action": "set_profile", **plan,
                                "backup": backup.name}, ensure_ascii=False) + "\n")
        return {"ok": True, **plan, "backup": backup.name}

    def shakeit_undo(self, backup: BackupRef = "") -> dict:
        """Restore a SimHub settings file saved by shakeit_set_profile (empty = the most recent backup). The current file
        is backed up first, so undo is undoable. SimHub must be closed, otherwise nothing is restored. Use it when a
        profile switch made things worse."""
        if self._simhub_running():
            return {"ok": False, "error": "close SimHub first: it would overwrite the restore when it exits"}
        dirs = sorted((d for d in self.backups.glob("*") if d.is_dir()), reverse=True) if self.backups.exists() else []
        chosen = next((d for d in dirs if d.name == backup), None) if backup else (dirs[0] if dirs else None)
        if chosen is None:
            return {"ok": False, "error": "no backup found", "recent": [d.name for d in dirs[:10]]}
        manifest = json.loads((chosen / "manifest.json").read_text(encoding="utf-8"))
        original = Path(manifest["original"])
        safety = self.backups / f"{datetime.now():%Y%m%d-%H%M%S-%f}-before-undo"
        safety.mkdir(parents=True, exist_ok=True)
        shutil.copy2(original, safety / original.name)
        (safety / "manifest.json").write_text(json.dumps({"original": str(original), "undo_of": chosen.name}),
                                              encoding="utf-8")
        shutil.copy2(chosen / original.name, original)
        self.changes_log.parent.mkdir(parents=True, exist_ok=True)
        with self.changes_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "action": "undo",
                                "backup": chosen.name}, ensure_ascii=False) + "\n")
        return {"ok": True, "restored": str(original), "from_backup": chosen.name, "safety_backup": safety.name}


def build_server(tools: ShakeItTools | None = None, read_only: bool | None = None) -> FastMCP:
    tools = tools or ShakeItTools()
    if read_only is None:
        read_only = env_flag(os.environ.get("SHAKEIT_MCP_READ_ONLY"))
    mcp = FastMCP("shakeit")
    for fn in (tools.shakeit_audit, tools.shakeit_effects, tools.shakeit_outputs, tools.shakeit_profiles):
        add_tool(mcp, fn, fn.__name__, read_only=True)
    if not read_only:
        for write in (tools.shakeit_set_profile, tools.shakeit_undo):
            add_tool(mcp, write, write.__name__, read_only=False, destructive=True)
    return mcp


def main() -> None:
    build_server().run()


if __name__ == "__main__":
    main()
