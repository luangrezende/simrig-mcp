"""Assetto Corsa configuration operations. Every write is backed up first, logged, and reversible with undo()."""
from __future__ import annotations

import difflib
import http.client
import json
import re
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from . import ini
from .paths import AcPaths

ACROOT_FILES = {"opencomposite.ini"}
TEXT_SUFFIXES = {".ini", ".txt", ".lut", ".lua", ".py", ".json", ".cfg"}
AC_ROOT_DIRS = {"apps", "extension", "content", "system"}
NEVER_INSTALL = {".exe", ".msi", ".bat", ".cmd", ".ps1", ".scr", ".dll"}
CSP_FATAL, CSP_WARNING = "💀", "🚨"
INFO_SECTION_PREFIXES = ("ℹ", "â„¹")  # CSP's informational header, also as cp1252 mojibake


SEVEN_ZIP_CANDIDATES = (Path(r"C:\Program Files\7-Zip\7z.exe"), Path(r"C:\Program Files (x86)\7-Zip\7z.exe"))
ARCHIVE_SUFFIXES = {".zip", ".7z", ".rar"}


CSP_PAGE = "https://acstuff.club/patch/"
CSP_RELEASE = re.compile(r"v(\d+\.\d+\.\d+)\s*\((recommended|latest) version\)")


def fetch_text(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "simrig-mcp (+https://github.com/luangrezende/simrig-mcp)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _version_key(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v))


def _ui_json(path: Path | None) -> dict:
    """Mod ui_*.json files are often loose JSON (control chars, trailing commas); never fail a listing over one."""
    if path is None or not path.exists():
        return {}
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    for candidate in (text, re.sub(r",(\s*[}\]])", r"\1", text)):
        try:
            data = json.loads(candidate, strict=False)
            return data if isinstance(data, dict) else {}
        except ValueError:
            continue
    name = re.search(r'"name"\s*:\s*"([^"]*)"', text)
    return {"name": name.group(1)} if name else {}


def _config_lines(path: Path | None) -> list[str] | None:
    if path is None or not path.exists():
        return None
    if path.suffix.lower() == ".cmpreset":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data.get("VideoData", "").replace("\r\n", "\n").rstrip("\n").split("\n")
    return ini.load(path)[0]


def _line_or_key_changes(path: Path, before: list[str], after: list[str], max_lines: int = 80) -> dict:
    if path.suffix.lower() in {".ini", ".cmpreset"}:
        old, new = ini.parse(before), ini.parse(after)
        changes = [{"section": section, "key": key, "backup": old.get(section, {}).get(key),
                    "current": new.get(section, {}).get(key)}
                   for section in sorted(set(old) | set(new))
                   for key in sorted(set(old.get(section, {})) | set(new.get(section, {})))
                   if old.get(section, {}).get(key) != new.get(section, {}).get(key)]
        if changes:
            return {"keys": changes}
    lines = list(difflib.unified_diff(before, after, "backup", "current", lineterm="", n=1))
    return {"diff": lines[:max_lines], "truncated": len(lines) > max_lines}


def find_seven_zip() -> Path | None:
    return next((p for p in SEVEN_ZIP_CANDIDATES if p.is_file()), None)


def running_processes() -> dict[str, bool]:
    try:
        p = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return {}
    names = {line.split(",")[0].strip('"').lower() for line in p.stdout.splitlines() if line}
    return {"assetto_corsa_running": "acs.exe" in names, "content_manager_running": "content manager.exe" in names}


class AcConfig:
    def __init__(self, paths: AcPaths, running: Callable[[], dict[str, bool]] = running_processes,
                 seven_zip: Path | None | bool = True):
        self.paths = paths
        self._running = running
        self.seven_zip = find_seven_zip() if seven_zip is True else seven_zip or None

    # ---------- internals ----------

    def resolve(self, file_id: str) -> Path:
        file_id = file_id.replace("\\", "/").strip("/")
        prefix, _, rel = file_id.partition("/")
        roots = self.paths.roots
        if prefix not in roots or not rel:
            raise ValueError(f"invalid id '{file_id}'. Use one of {', '.join(f'{r}/' for r in roots)} + relative path.")
        root = roots[prefix].resolve()
        path = (root / rel).resolve()
        if root != path and root not in path.parents:
            raise ValueError("path escapes its root")
        if prefix == "acroot" and (path.parent != root or path.name.lower() not in ACROOT_FILES):
            raise ValueError(f"acroot/ only accepts: {', '.join(sorted(ACROOT_FILES))}")
        if path.suffix.lower() not in TEXT_SUFFIXES:
            raise ValueError(f"only {', '.join(sorted(TEXT_SUFFIXES))} files")
        return path

    def _backup(self, paths: list[Path], reason: str) -> str:
        dest = self.paths.backups / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        dest.mkdir(parents=True, exist_ok=True)
        manifest = []
        for i, p in enumerate(paths):
            entry: dict = {"original": str(p), "existed": p.exists()}
            if p.exists():
                copy = dest / f"{i:03d}_{p.name}"
                shutil.copy2(p, copy)
                entry["copy"] = copy.name
            manifest.append(entry)
        (dest / "manifest.json").write_text(json.dumps({"reason": reason, "files": manifest}, ensure_ascii=False, indent=1),
                                            encoding="utf-8")
        return dest.name

    def _log(self, entry: dict) -> None:
        self.paths.data_dir.mkdir(parents=True, exist_ok=True)
        with self.paths.changes_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), **entry}, ensure_ascii=False) + "\n")

    def _warning(self) -> str | None:
        running = self._running()
        notes = []
        if running.get("assetto_corsa_running"):
            notes.append("Assetto Corsa is running: most changes apply on the next session (some CSP options apply live).")
        if running.get("content_manager_running"):
            notes.append("Content Manager is open: it may write its own in-memory settings over this change; "
                         "restart it (or reopen its settings page) before launching.")
        return " ".join(notes) or None

    # ---------- read ----------

    def status(self) -> dict:
        """Whether AC and Content Manager are running, the file roots, and the last recorded changes."""
        log = self.paths.changes_log
        last = log.read_text(encoding="utf-8").splitlines()[-5:] if log.exists() else []
        return {**self._running(), "roots": {k: str(v) for k, v in self.paths.roots.items()},
                "backups": str(self.paths.backups), "last_changes": [json.loads(line) for line in last]}

    def list_files(self, root: str = "") -> dict:
        """Editable .ini files per root (cfg | ext | pure | sys | acroot | extcfg). Empty root = all, top level only."""
        result = {}
        for prefix, base in self.paths.roots.items():
            if (root and prefix != root) or (not root and prefix == "apps"):
                continue
            files = sorted(p.relative_to(base).as_posix() for p in base.glob("*.ini"))
            if prefix == "acroot":
                files = [f for f in files if f.lower() in ACROOT_FILES]
            result[prefix] = files
        return result

    def read(self, file: str, section: str = "") -> dict:
        """Read an ini as values, e.g. 'cfg/video.ini', 'ext/extra_fx.ini', 'pure/pure_config.ini'. section filters one."""
        path = self.resolve(file)
        if not path.exists():
            return {"ok": False, "error": f"not found: {path}"}
        data = ini.parse(ini.load(path)[0])
        if section:
            return {"ok": True, "file": file, "section": section, "values": data.get(section)}
        return {"ok": True, "file": file, "values": data}

    def csp_doc(self, module: str, section: str = "", key: str = "") -> dict:
        """Default value and inline docs of a CSP option, read from CSP's shipped config, plus the user's override
        (e.g. module='vr_tweaks', section='OPENXR_TWEAKS', key='EYE_TRACKING'). Without key: the whole section."""
        name = f"{module.removesuffix('.ini')}.ini"
        path = self.paths.csp_defaults / name
        if not path.exists():
            return {"ok": False, "error": f"CSP module not found: {name}"}
        out, current = [], ""
        for line in ini.load(path)[0]:
            s = line.strip()
            header = ini.section_name(s)
            if header is not None:
                current = header
                continue
            if section and current != section:
                continue
            if "=" in s and not s.startswith(";"):
                if key and s.partition("=")[0].strip() != key:
                    continue
                out.append({"section": current, "line": s})
        override_path = self.paths.roots["ext"] / name
        user = ini.parse(ini.load(override_path)[0]) if override_path.exists() else {}
        return {"ok": True, "module": name, "csp_default": out[:200],
                "user_override": {s: v for s, v in user.items() if not section or s == section}}

    def list_presets(self) -> dict:
        """Content Manager presets: video (.cmpreset) and CSP (.ini)."""
        return {"video": sorted(p.stem for p in self.paths.video_presets.glob("*.cmpreset")),
                "csp": sorted(p.stem for p in self.paths.csp_presets.glob("*.ini"))}

    def crash_report(self) -> dict:
        """What went wrong in the last session: the 'CRASH in' stack from the AC log, CSP fatal lines, the track being
        loaded and the newest crash dump in Documents/Assetto Corsa/logs. Read only."""
        logs = self.paths.documents_cfg.parent / "logs"

        def lines(name: str) -> list[str]:
            path = logs / name
            return path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else []

        ac, csp = lines("log.txt"), lines("custom_shaders_patch.log")
        start = next((i for i, line in enumerate(ac) if line.startswith("CRASH in")), None)
        ac_crash = [line for line in ac[start:start + 40] if line.strip()] if start is not None else []
        fatal = [line.split(CSP_FATAL, 1)[1].strip() for line in csp if CSP_FATAL in line]
        tracks = [m.group(1) for line in ac if (m := re.match(r"Creating physics track: (\S+)", line))]
        dumps = sorted(logs.glob("dmp-*.zip"), key=lambda p: p.stat().st_mtime) if logs.exists() else []
        return {"ok": True, "crashed": bool(ac_crash or fatal), "ac_crash": ac_crash, "csp_fatal": fatal[-10:],
                "csp_warnings": sum(1 for line in csp if CSP_WARNING in line),
                "last_track": tracks[-1] if tracks else None,
                "latest_dump": dumps[-1].name if dumps else None, "logs": str(logs)}

    def read_video_preset(self, name: str) -> dict:
        """The video.ini stored inside a Content Manager video preset."""
        path = self.paths.video_presets / f"{name}.cmpreset"
        if not path.exists():
            return {"ok": False, "error": "preset not found", "available": self.list_presets()["video"]}
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return {"ok": True, "video": ini.parse(data.get("VideoData", "").splitlines())}

    def versions(self, check_online: bool = False) -> dict:
        """Installed versions: CSP, every WeatherFX implementation (Pure Gamma/LCS, Sol...) and CSP Lua apps
        (ppfilter apps like Exilitay Realism). check_online=True also reads acstuff.club for the latest and
        recommended CSP and says whether an update is available."""
        ext = self.paths.ac_root / "extension"
        manifest = ext / "config" / "data_manifest.ini"
        installed = ini.parse(ini.load(manifest)[0]).get("VERSION", {}).get("SHADERS_PATCH") if manifest.exists() else None
        csp: dict = {"installed": installed}
        if check_online:
            try:
                found = {label: version for version, label in CSP_RELEASE.findall(fetch_text(CSP_PAGE))}
                csp.update(found)
                if installed and found.get("latest"):
                    csp["update_available"] = _version_key(found["latest"]) > _version_key(installed)
            except (OSError, ValueError, http.client.HTTPException) as e:
                csp["online_error"] = str(e)
        weather = []
        for d in sorted((ext / "weather").glob("*")):
            m = d / "manifest.ini"
            if d.is_dir() and m.exists():
                about = ini.parse(ini.load(m)[0]).get("ABOUT", {})
                weather.append({"folder": d.name, "name": about.get("NAME"), "version": about.get("VERSION")})
        return {"ok": True, "csp": csp, "weather": weather, "lua_apps": self.list_apps()["lua"]}

    def list_apps(self) -> dict:
        """AC apps: Python (apps/python, active per cfg/python.ini) and CSP Lua apps (apps/lua)."""
        py_ini = self.paths.roots["cfg"] / "python.ini"
        py_state = ini.parse(ini.load(py_ini)[0]) if py_ini.exists() else {}
        apps_dir = self.paths.ac_root / "apps"
        python = [{"app": d.name, "active": py_state.get(d.name.upper(), {}).get("ACTIVE") == "1"}
                  for d in sorted((apps_dir / "python").glob("*")) if d.is_dir() and d.name.lower() != "system"]
        lua = []
        for d in sorted((apps_dir / "lua").glob("*")):
            if d.is_dir():
                manifest = d / "manifest.ini"
                about = ini.parse(ini.load(manifest)[0]).get("ABOUT", {}) if manifest.exists() else {}
                lua.append({"app": d.name, "name": about.get("NAME"), "version": about.get("VERSION")})
        return {"python": python, "lua": lua}

    def list_content(self, kind: str = "cars", filter: str = "", limit: int = 100) -> dict:
        """Installed cars or tracks (kind='cars' | 'tracks'), filtered by id, name or brand (case-insensitive).
        Cars: name, brand, class, version and how many saved setups they have. Tracks: each layout with its length."""
        if kind not in {"cars", "tracks"}:
            return {"ok": False, "error": "kind must be 'cars' or 'tracks'"}
        base = self.paths.ac_root / "content" / kind
        items = []
        for d in sorted(p for p in base.glob("*") if p.is_dir()) if base.exists() else []:
            item = self._car(d) if kind == "cars" else self._track(d)
            names = [item["id"], item.get("name"), item.get("brand"), *(lay["name"] for lay in item.get("layouts", []))]
            if filter.lower() in " ".join(str(n) for n in names if n).lower():
                items.append(item)
        limit = max(1, limit)
        return {"ok": True, "kind": kind, "total": len(items), "items": items[:limit], "truncated": len(items) > limit}

    def _car(self, d: Path) -> dict:
        ui = _ui_json(d / "ui" / "ui_car.json")
        setups = self.paths.documents_cfg.parent / "setups" / d.name
        saved = sum(1 for p in setups.rglob("*.ini") if p.name.lower() != "last.ini") if setups.exists() else 0
        return {"id": d.name, "name": ui.get("name"), "brand": ui.get("brand"), "class": ui.get("class"),
                "version": ui.get("version"), "setups": saved}

    @staticmethod
    def _track(d: Path) -> dict:
        main = d / "ui" / "ui_track.json"
        sources: list[tuple[str, Path | None]] = (
            [("", main)] if main.exists() else [(p.parent.name, p) for p in sorted(d.glob("ui/*/ui_track.json"))])
        if not sources:
            sources = [(p.stem.removeprefix("models").lstrip("_"), None) for p in sorted(d.glob("models*.ini"))]
        uis = [(layout, _ui_json(path)) for layout, path in sources]
        return {"id": d.name, "country": uis[0][1].get("country") if uis else None,
                "layouts": [{"layout": layout, "name": ui.get("name"), "length_m": ui.get("length")} for layout, ui in uis]}

    def list_pp_filters(self) -> dict:
        """Post-processing filters available (system/cfg/ppfilters) and the one active in video.ini."""
        video = self.paths.roots["cfg"] / "video.ini"
        active = ini.parse(ini.load(video)[0]).get("POST_PROCESS", {}).get("FILTER") if video.exists() else None
        return {"active": active, "available": sorted(p.stem for p in self.paths.ppfilters.glob("*.ini"))}

    def read_text(self, file: str, max_chars: int = 20000) -> dict:
        """Read a text/script file, e.g. 'apps/lua/MyApp/MyApp.lua' or 'sys/ppfilters/pureVR.ini'."""
        path = self.resolve(file)
        if not path.exists():
            return {"ok": False, "error": f"not found: {path}"}
        lines = ini.load(path)[0]
        text = "\n".join(lines)
        return {"ok": True, "file": file, "lines": len(lines), "content": text[:max_chars], "truncated": len(text) > max_chars}

    def list_backups(self, limit: int = 10) -> list[dict]:
        """Most recent backups made by this server, newest first."""
        out = []
        for d in self._backup_dirs()[: max(1, limit)]:
            manifest = d / "manifest.json"
            m = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
            out.append({"backup": d.name, "reason": m.get("reason"), "files": [f["original"] for f in m.get("files", [])]})
        return out

    def diff(self, backup: str = "") -> dict:
        """What changed since a backup (empty = the most recent; names from ac_list_backups), key by key for .ini
        and presets, line by line for other files. Read only: use it before ac_undo to see what undo would revert."""
        dirs = self._backup_dirs()
        if not dirs:
            return {"ok": False, "error": "no backups"}
        d = next((x for x in dirs if x.name == backup), None) if backup else dirs[0]
        if d is None:
            return {"ok": False, "error": "backup not found", "recent": [x.name for x in dirs[:10]]}
        manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        files = []
        for f in manifest["files"]:
            current = Path(f["original"])
            saved = d / f["copy"] if f.get("copy") else None
            before, after = _config_lines(saved), _config_lines(current)
            if before is None and after is None:
                continue
            entry: dict = {"file": str(current)}
            if before is None:
                entry["status"] = "created"
            elif after is None:
                entry["status"] = "deleted"
            elif before == after:
                entry["status"] = "unchanged"
            else:
                entry.update(status="changed", **_line_or_key_changes(current, before, after))
            files.append(entry)
        return {"ok": True, "backup": d.name, "reason": manifest.get("reason"), "files": files}

    # ---------- write ----------

    def set(self, file: str, section: str, key: str, value: str) -> dict:
        """Set one key in an ini (backup + log). section='' for files without sections.
        Example: ac_set('ext/vr_tweaks.ini', 'OPENXR_TWEAKS', 'EYE_TRACKING', '1')."""
        return self.set_many([{"file": file, "section": section, "key": key, "value": value}])

    def set_many(self, changes: list[dict]) -> dict:
        """Several changes with a single backup. changes: [{file, section, key, value}, ...]."""
        by_path: dict[Path, list[dict]] = {}
        for c in changes:
            by_path.setdefault(self.resolve(c["file"]), []).append(c)
        planned: dict[Path, tuple[list[str], ini.TextFormat]] = {}
        results = []
        for path, items in by_path.items():
            lines, fmt = ini.load(path)
            for c in items:
                value = str(c["value"])
                lines, old = ini.set_key(lines, c.get("section", ""), c["key"], value)
                if old != value:
                    planned[path] = (lines, fmt)
                results.append({"file": c["file"], "section": c.get("section", ""), "key": c["key"],
                                "before": old, "after": value, "changed": old != value})
        if not planned:
            return {"ok": True, "changes": results, "unchanged": True}
        backup = self._backup(list(planned), f"set {len(changes)} key(s)")
        for path, (lines, fmt) in planned.items():
            ini.save(path, lines, fmt)
        self._log({"action": "set", "changes": [r for r in results if r["changed"]], "backup": backup})
        return {"ok": True, "changes": results, "backup": backup, "warning": self._warning()}

    def apply_video_preset(self, name: str) -> dict:
        """Apply a Content Manager video preset (writes cfg/video.ini the way CM does). Backup first."""
        path = self.paths.video_presets / f"{name}.cmpreset"
        if not path.exists():
            return {"ok": False, "error": "preset not found", "available": self.list_presets()["video"]}
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        target = self.paths.roots["cfg"] / "video.ini"
        backup = self._backup([target], f"apply video preset {name}")
        ini.save(target, data["VideoData"].replace("\r\n", "\n").rstrip("\n").split("\n"), ini.load(target)[1])
        self._log({"action": "apply_video_preset", "preset": name, "backup": backup})
        return {"ok": True, "preset": name, "backup": backup, "warning": self._warning()}

    def save_video_preset(self, name: str) -> dict:
        """Save the current cfg/video.ini as a Content Manager video preset."""
        lines, _ = ini.load(self.paths.roots["cfg"] / "video.ini")
        target = self.paths.video_presets / f"{name}.cmpreset"
        backup = self._backup([target], f"save video preset {name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({"VideoData": "\r\n".join(lines) + "\r\n"}, ensure_ascii=False), encoding="utf-8")
        self._log({"action": "save_video_preset", "preset": name, "backup": backup})
        return {"ok": True, "preset": str(target), "backup": backup}

    def _csp_preset_modules(self, path: Path) -> dict[str, list[tuple[str, list[str]]]]:
        modules: dict[str, list[tuple[str, list[str]]]] = {}
        current: tuple[str, list[str]] | None = None
        for line in ini.load(path)[0]:
            s = line.strip()
            header = ini.section_name(s)
            if header is not None and ":" in header:
                module, _, section = header.partition(":")
                current = (section, [])
                modules.setdefault(module, []).append(current)
            elif header is not None:
                current = None
            elif current is not None and "=" in s and not s.startswith(";"):
                current[1].append(s)
        return modules

    def apply_csp_preset(self, name: str) -> dict:
        """Apply a Content Manager CSP preset: rewrites the ext/*.ini overrides of the modules it covers. Backup first."""
        path = self.paths.csp_presets / f"{name}.ini"
        if not path.exists():
            return {"ok": False, "error": "preset not found", "available": self.list_presets()["csp"]}
        modules = self._csp_preset_modules(path)
        targets = {module: self.paths.roots["ext"] / f"{module.lower()}.ini" for module in modules}
        backup = self._backup(list(targets.values()), f"apply csp preset {name}")
        for module, sections in modules.items():
            out: list[str] = []
            for section, kv in sections:
                if section.startswith(INFO_SECTION_PREFIXES) or not kv:
                    continue
                out += [f"[{section}]", *kv, ""]
            ini.save(targets[module], out, ini.TextFormat())
        self._log({"action": "apply_csp_preset", "preset": name, "modules": sorted(modules), "backup": backup})
        return {"ok": True, "preset": name, "modules": sorted(modules), "backup": backup, "warning": self._warning()}

    def save_csp_preset(self, name: str) -> dict:
        """Save the current CSP overrides (ext/*.ini) as a Content Manager CSP preset."""
        affected, body = [], []
        for override in sorted(self.paths.roots["ext"].glob("*.ini")):
            sections = [(s, kv) for s, kv in ini.parse_sections(ini.load(override)[0])
                        if kv and not s.startswith(INFO_SECTION_PREFIXES)]
            if not sections:
                continue
            module = override.stem.upper()
            affected.append(module)
            for section, kv in sections:
                body += [f"[{module}:{section}]", *kv, ""]
        target = self.paths.csp_presets / f"{name}.ini"
        backup = self._backup([target], f"save csp preset {name}")
        ini.save(target, ["[CONFIGURATION]", "VERSION=1", "AFFECTED_SECTIONS=" + ",".join(affected), "", *body], ini.TextFormat())
        self._log({"action": "save_csp_preset", "preset": name, "modules": affected, "backup": backup})
        return {"ok": True, "preset": str(target), "modules": affected, "backup": backup}

    @property
    def _modes_path(self) -> Path:
        return self.paths.data_dir / "modes.json"

    def _load_modes(self) -> dict[str, dict[str, str]]:
        if not self._modes_path.exists():
            return {}
        return json.loads(self._modes_path.read_text(encoding="utf-8"))

    def _missing_presets(self, csp_preset: str, video_preset: str) -> list[str]:
        presets = self.list_presets()
        missing = []
        if csp_preset not in presets["csp"]:
            missing.append(f"CSP preset '{csp_preset}'")
        if video_preset not in presets["video"]:
            missing.append(f"video preset '{video_preset}'")
        return missing

    def _current_mode(self, modes: dict[str, dict[str, str]]) -> str | None:
        video = self.paths.roots["cfg"] / "video.ini"
        if not video.exists():
            return None
        current = ini.parse(ini.load(video)[0])
        for mode, pair in modes.items():
            preset = self.read_video_preset(pair["video_preset"])
            if preset["ok"] and all(current.get(section, {}).get(key) == value
                                    for section, values in preset["video"].items() for key, value in values.items()):
                return mode
        return None

    def list_modes(self) -> dict:
        """Named setups (e.g. 'vr', 'monitor'), each a Content Manager CSP preset + video preset applied together.
        'current' is the mode whose video preset matches cfg/video.ini right now (None if no mode matches)."""
        modes = self._load_modes()
        return {"ok": True, "modes": modes, "current": self._current_mode(modes), "file": str(self._modes_path)}

    def set_mode(self, mode: str, csp_preset: str, video_preset: str) -> dict:
        """Save or update a named mode: the CSP preset and video preset that must always be switched together."""
        missing = self._missing_presets(csp_preset, video_preset)
        if missing:
            return {"ok": False, "error": "not found: " + ", ".join(missing), "available": self.list_presets()}
        modes = self._load_modes()
        modes[mode] = {"csp_preset": csp_preset, "video_preset": video_preset}
        backup = self._backup([self._modes_path], f"set mode {mode}")
        self.paths.data_dir.mkdir(parents=True, exist_ok=True)
        self._modes_path.write_text(json.dumps(modes, indent=2, ensure_ascii=False), encoding="utf-8")
        self._log({"action": "set_mode", "mode": mode, **modes[mode], "backup": backup})
        return {"ok": True, "mode": mode, **modes[mode], "backup": backup}

    def switch_mode(self, mode: str) -> dict:
        """Switch between setups (e.g. VR <-> monitor) by applying the mode's CSP preset and video preset together.
        Applying only one of them can leave VR-only CSP options (OpenXR, VRS) active on a monitor, which may crash
        the game while loading. Refuses while Assetto Corsa is running; nothing changes if a preset is missing."""
        modes = self._load_modes()
        if mode not in modes:
            return {"ok": False, "error": f"unknown mode '{mode}'", "available": sorted(modes)}
        if self._running().get("assetto_corsa_running"):
            return {"ok": False, "error": "close Assetto Corsa before switching modes"}
        pair = modes[mode]
        missing = self._missing_presets(pair["csp_preset"], pair["video_preset"])
        if missing:
            return {"ok": False, "error": "not found: " + ", ".join(missing)}
        csp = self.apply_csp_preset(pair["csp_preset"])
        video = self.apply_video_preset(pair["video_preset"])
        return {"ok": csp["ok"] and video["ok"], "mode": mode, **pair,
                "backups": [csp.get("backup"), video.get("backup")], "warning": self._warning()}

    def set_python_app(self, app: str, active: bool) -> dict:
        """Enable or disable an AC Python app (cfg/python.ini [APP] ACTIVE)."""
        if not (self.paths.ac_root / "apps" / "python" / app).is_dir():
            return {"ok": False, "error": "app not found", "apps": [a["app"] for a in self.list_apps()["python"]]}
        return self.set("cfg/python.ini", app.upper(), "ACTIVE", "1" if active else "0")

    def set_pp_filter(self, name: str) -> dict:
        """Switch the active post-processing filter (video.ini [POST_PROCESS] FILTER), e.g. a VR-specific one."""
        if not (self.paths.ppfilters / f"{name}.ini").exists():
            return {"ok": False, "error": "filter not found", "available": self.list_pp_filters()["available"]}
        return self.set("cfg/video.ini", "POST_PROCESS", "FILTER", name)

    def write_text(self, file: str, content: str) -> dict:
        """Replace the whole content of a text/script file (creates it if missing). Backup + log."""
        path = self.resolve(file)
        fmt = ini.load(path)[1]
        backup = self._backup([path], f"write_text {file}")
        ini.save(path, content.replace("\r\n", "\n").rstrip("\n").split("\n"), fmt)
        self._log({"action": "write_text", "file": file, "chars": len(content), "backup": backup})
        return {"ok": True, "file": str(path), "backup": backup, "warning": self._warning()}

    def replace_text(self, file: str, old: str, new: str) -> dict:
        """Replace one exact, unique snippet inside a text/script file. Backup + log."""
        path = self.resolve(file)
        lines, fmt = ini.load(path)
        text = "\n".join(lines)
        count = text.count(old)
        if count != 1:
            return {"ok": False, "error": f"snippet found {count} times (must be exactly 1)"}
        backup = self._backup([path], f"replace_text {file}")
        ini.save(path, text.replace(old, new).split("\n"), fmt)
        self._log({"action": "replace_text", "file": file, "backup": backup})
        return {"ok": True, "file": str(path), "backup": backup, "warning": self._warning()}

    def _plan_install(self, extracted: Path) -> list[tuple[Path, Path]]:
        ac_root = self.paths.ac_root
        for d in [extracted, *sorted(p for p in extracted.rglob("*") if p.is_dir())]:
            names = {c.name.lower() for c in d.iterdir()}
            if names & AC_ROOT_DIRS and not (d / "data.acd").exists():
                return [(c, ac_root / c.name.lower()) for c in d.iterdir() if c.is_dir() and c.name.lower() in AC_ROOT_DIRS]
        plan: list[tuple[Path, Path]] = []
        for d in sorted(p for p in extracted.rglob("*") if p.is_dir()):
            if any(d.is_relative_to(src) for src, _ in plan):
                continue
            names = {c.name.lower() for c in d.iterdir()}
            if "ui" not in names:
                continue
            if "data.acd" in names or (d / "data" / "car.ini").exists():
                plan.append((d, ac_root / "content" / "cars" / d.name))
            elif any(n.endswith(".kn5") for n in names) or "models.ini" in names or (d / "data" / "surfaces.ini").exists():
                plan.append((d, ac_root / "content" / "tracks" / d.name))
        return plan

    def _seven_zip(self, *args: str, timeout: int) -> subprocess.CompletedProcess[str]:
        return subprocess.run([str(self.seven_zip), *args], timeout=timeout, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def _extract(self, src: Path, tmp: Path) -> str | None:
        """Extract src into tmp; returns an error message, or None on success."""
        if src.suffix.lower() == ".zip":
            with zipfile.ZipFile(src) as z:
                for info in z.infolist():
                    target = (tmp / info.filename).resolve()
                    if target != tmp and tmp not in target.parents:
                        return f"zip entry escapes the target folder: {info.filename}"
                z.extractall(tmp)
            return None
        if self.seven_zip is None:
            return "7-Zip not found: install it, or extract the archive and pass the folder"
        try:
            listing = self._seven_zip("l", "-slt", "-ba", str(src), timeout=120)
        except subprocess.TimeoutExpired:
            return "7-Zip took too long to list the archive"
        if listing.returncode != 0:
            return f"7-Zip could not read the archive: {listing.stderr.strip()[:200]}"
        for line in listing.stdout.splitlines():
            if line.startswith("Path = "):
                name = line[len("Path = "):]
                target = (tmp / name).resolve()
                if Path(name).is_absolute() or (target != tmp and tmp not in target.parents):
                    return f"archive entry escapes the target folder: {name}"
        try:
            done = self._seven_zip("x", "-y", f"-o{tmp}", str(src), timeout=600)
        except subprocess.TimeoutExpired:
            return "7-Zip took too long to extract the archive"
        if done.returncode != 0:
            return f"7-Zip failed to extract: {done.stderr.strip()[:200]}"
        return None

    def install_mod(self, zip_path: str, dry_run: bool = True) -> dict:
        """Install an already-downloaded mod (CSP/Pure-style folders, ppfilters, apps, cars, tracks) from a .zip, .7z,
        .rar or an already-extracted folder. dry_run=True only shows the plan. Real install: AC must be closed; every
        overwritten file is backed up and undo() restores them and removes files that did not exist. Executables and
        scripts are never copied. .7z/.rar need 7-Zip installed."""
        src = Path(zip_path)
        if not (src.is_dir() or (src.is_file() and src.suffix.lower() in ARCHIVE_SUFFIXES)):
            return {"ok": False, "error": "give an existing .zip/.7z/.rar or an extracted folder"}
        self.paths.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix="acmod_", dir=str(self.paths.data_dir))).resolve()
        try:
            if src.is_dir():
                staged = src.resolve()
            else:
                error = self._extract(src, tmp)
                if error:
                    return {"ok": False, "error": error}
                staged = tmp
            plan = self._plan_install(staged)
            if not plan:
                return {"ok": False, "error": "unrecognized layout (no apps/extension/content/system, car or track folder)"}
            files = [(f, dst / f.relative_to(s)) for s, dst in plan for f in sorted(s.rglob("*")) if f.is_file()]
            skipped = [f for f, _ in files if f.suffix.lower() in NEVER_INSTALL]
            to_copy = [(f, t) for f, t in files if f not in skipped]
            summary = {"destinations": sorted({str(dst) for _, dst in plan}), "files": len(to_copy),
                       "overwrites": sum(1 for _, t in to_copy if t.exists()),
                       "skipped_executables": [f.relative_to(staged).as_posix() for f in skipped]}
            if dry_run:
                return {"ok": True, "dry_run": True, **summary}
            if self._running().get("assetto_corsa_running"):
                return {"ok": False, "error": "close Assetto Corsa before installing"}
            backup = self._backup([t for _, t in to_copy], f"install {src.name}")
            for f, t in to_copy:
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, t)
            self._log({"action": "install_mod", "zip": src.name, **summary, "backup": backup})
            return {"ok": True, **summary, "backup": backup, "warning": self._warning()}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _backup_dirs(self) -> list[Path]:
        if not self.paths.backups.exists():
            return []
        return sorted((d for d in self.paths.backups.iterdir() if d.is_dir()), reverse=True)

    def undo(self, backup: str = "") -> dict:
        """Restore a backup (empty = the most recent). The current state is backed up first, so undo is undoable."""
        dirs = self._backup_dirs()
        if not dirs:
            return {"ok": False, "error": "no backups"}
        if backup:
            matches = [d for d in dirs if d.name == backup]
            if not matches:
                return {"ok": False, "error": "backup not found", "recent": [d.name for d in dirs[:10]]}
            d = matches[0]
        else:
            d = dirs[0]
        manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        safety = self._backup([Path(f["original"]) for f in manifest["files"]], f"before undo of {d.name}")
        restored = []
        for f in manifest["files"]:
            original = Path(f["original"])
            if f.get("copy"):
                original.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(d / f["copy"], original)
                restored.append(str(original))
            elif original.exists():
                original.unlink()
                restored.append(f"{original} (removed; did not exist before)")
        self._log({"action": "undo", "backup": d.name, "safety_backup": safety})
        return {"ok": True, "restored_from": d.name, "files": restored, "safety_backup": safety,
                "warning": self._warning()}
