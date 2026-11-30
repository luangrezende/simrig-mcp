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
from typing import Annotated, Literal

from pydantic import Field
from typing_extensions import NotRequired, TypedDict

from . import ini
from .paths import AcPaths

FileId = Annotated[str, Field(description=(
    "File as '<root>/<relative path>'. Roots: cfg (Documents/Assetto Corsa/cfg), ext (CSP user overrides), "
    "pure (Pure config), sys (game system/cfg, incl. ppfilters), apps (game apps), extcfg (extension/config-ext), "
    "acroot (only opencomposite.ini). Example: 'ext/vr_tweaks.ini'."))]
RootName = Annotated[str, Field(description="One root: cfg, ext, pure, sys, acroot or extcfg; '' lists all of them.")]
Section = Annotated[str, Field(description="INI section without brackets, e.g. 'OPENXR_TWEAKS'; '' for keys before "
                                           "the first section.")]
SectionFilter = Annotated[str, Field(description="Only this section, e.g. 'VIDEO'; '' = every section.")]
Key = Annotated[str, Field(description="INI key, e.g. 'EYE_TRACKING'.")]
KeyFilter = Annotated[str, Field(description="Only this key, e.g. 'EYE_TRACKING'; '' = every key in scope.")]
Value = Annotated[str, Field(description="New value exactly as written after '=', e.g. '1' or 'OPENVR'.")]
CspModule = Annotated[str, Field(description="CSP module, i.e. the .ini name under extension/config with or without "
                                             "'.ini', e.g. 'vr_tweaks' or 'graphics_adjustments'.")]
VideoPresetName = Annotated[str, Field(description="Content Manager video preset name without extension, as listed by "
                                                   "ac_list_presets, e.g. 'Pimax VR'.")]
CspPresetName = Annotated[str, Field(description="Content Manager CSP preset name without extension, as listed by "
                                                 "ac_list_presets.")]
ModeName = Annotated[str, Field(description="Mode name, e.g. 'vr' or 'monitor'.")]
BackupName = Annotated[str, Field(description="Backup folder name from ac_list_backups, e.g. '20261128-230442-777989'; "
                                              "'' = the most recent backup.")]
BackupLimit = Annotated[int, Field(description="How many backups to return, newest first (minimum 1).")]
MaxChars = Annotated[int, Field(description="Maximum characters of content returned.")]
CheckOnline = Annotated[bool, Field(description="true also asks acstuff.club for the latest and recommended CSP "
                                                "(network); false stays offline.")]
ContentKind = Annotated[Literal["cars", "tracks"], Field(description="What to list: 'cars' or 'tracks'.")]
ContentFilter = Annotated[str, Field(description="Case-insensitive text matched against folder id, name, brand or "
                                                 "layout name, e.g. 'gt3'; '' = everything.")]
ContentLimit = Annotated[int, Field(description="Maximum items returned; 'total' still counts every match.")]
PythonApp = Annotated[str, Field(description="Folder name under apps/python, as listed by ac_list_apps, "
                                             "e.g. 'helicorsa'.")]
AppActive = Annotated[bool, Field(description="true enables the app, false disables it.")]
PpFilterName = Annotated[str, Field(description="Filter name without '.ini', as listed by ac_list_pp_filters.")]
FileContent = Annotated[str, Field(description="Full new content of the file.")]
OldSnippet = Annotated[str, Field(description="Exact text to replace; must occur exactly once in the file.")]
NewSnippet = Annotated[str, Field(description="Text that replaces the snippet.")]
ModSource = Annotated[str, Field(description="Full path to a downloaded .zip/.7z/.rar or an extracted folder, "
                                             "e.g. 'C:/Users/me/Downloads/mod.zip'.")]
DryRun = Annotated[bool, Field(description="true (default) only returns the install plan; false installs.")]


class IniChange(TypedDict):
    file: FileId
    section: NotRequired[Section]
    key: Key
    value: Annotated[str | int | float, Field(description="New value, e.g. '1' or 'OPENVR'.")]


Changes = Annotated[list[IniChange], Field(description="Changes to apply together; section may be omitted for keys "
                                                       "before the first section.")]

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
        """Check whether Assetto Corsa and Content Manager are running, where each file root points on this PC and the
        last 5 recorded changes. Call it first in a session or before a write: AC open means most changes apply next
        session, CM open means CM may write its own values back. For full backup history use ac_list_backups; for file
        names use ac_list_files."""
        log = self.paths.changes_log
        last = log.read_text(encoding="utf-8").splitlines()[-5:] if log.exists() else []
        return {**self._running(), "roots": {k: str(v) for k, v in self.paths.roots.items()},
                "backups": str(self.paths.backups), "last_changes": [json.loads(line) for line in last]}

    def list_files(self, root: RootName = "") -> dict:
        """List the editable .ini files at the top level of each file root, i.e. the ids ac_read and ac_set accept. Use
        it when you don't know a file's name. Scripts and ppfilter files are read with ac_read_text; cars and tracks
        are listed by ac_list_content."""
        result = {}
        for prefix, base in self.paths.roots.items():
            if (root and prefix != root) or (not root and prefix == "apps"):
                continue
            files = sorted(p.relative_to(base).as_posix() for p in base.glob("*.ini"))
            if prefix == "acroot":
                files = [f for f in files if f.lower() in ACROOT_FILES]
            result[prefix] = files
        return result

    def read(self, file: FileId, section: SectionFilter = "") -> dict:
        """Read an INI file as parsed values {section: {key: value}}, inline comments stripped. Use it to check current
        settings before ac_set. For the raw text (scripts, Lua, comments that matter) use ac_read_text; for CSP's
        default value and documentation of an option use ac_csp_doc. Returns ok=false with the path if the file does
        not exist (CSP writes override files only after the first change)."""
        path = self.resolve(file)
        if not path.exists():
            return {"ok": False, "error": f"not found: {path}"}
        data = ini.parse(ini.load(path)[0])
        if section:
            return {"ok": True, "file": file, "section": section, "values": data.get(section)}
        return {"ok": True, "file": file, "values": data}

    def csp_doc(self, module: CspModule, section: SectionFilter = "", key: KeyFilter = "") -> dict:
        """Look up Custom Shaders Patch options: the default line with its inline doc comment from CSP's shipped config,
        plus the value you override in ext/<module>.ini, if any. Use it before changing a CSP option you are unsure
        about; ac_read shows only what is set, not defaults or docs. Returns at most 200 matching lines."""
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
        """List Content Manager presets by name: video presets (.cmpreset) and CSP presets (.ini). Use the names with
        ac_apply_video_preset, ac_apply_csp_preset or ac_set_mode. To see what a video preset contains use
        ac_read_video_preset; for the named VR/monitor pairs use ac_list_modes."""
        return {"video": sorted(p.stem for p in self.paths.video_presets.glob("*.cmpreset")),
                "csp": sorted(p.stem for p in self.paths.csp_presets.glob("*.ini"))}

    def crash_report(self) -> dict:
        """Explain why the last session crashed: the 'CRASH in' stack from the AC log, CSP fatal lines, the count of CSP
        warnings, the track being loaded and the newest crash dump in Documents/Assetto Corsa/logs. Use it right after
        AC crashes or closes while loading; to see which settings changed recently use ac_diff."""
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

    def read_video_preset(self, name: VideoPresetName) -> dict:
        """Show the video.ini values stored inside one Content Manager video preset, as {section: {key: value}}, without
        applying it. Use it to compare a preset with the current cfg/video.ini (ac_read) before ac_apply_video_preset.
        Returns the available names if the preset is not found."""
        path = self.paths.video_presets / f"{name}.cmpreset"
        if not path.exists():
            return {"ok": False, "error": "preset not found", "available": self.list_presets()["video"]}
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return {"ok": True, "video": ini.parse(data.get("VideoData", "").splitlines())}

    def versions(self, check_online: CheckOnline = False) -> dict:
        """Report installed versions: CSP, every WeatherFX implementation (Pure Gamma/LCS, Sol...) and CSP Lua apps
        (ppfilter apps like Exilitay Realism). Use it before ac_install_mod to know what is already there; Python apps
        and their on/off state are in ac_list_apps. With check_online=True it also reads acstuff.club (network) for the
        latest and recommended CSP and sets update_available; on a network error it adds online_error instead of
        failing."""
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
        """List installed AC apps: Python apps with whether each is enabled in cfg/python.ini, and CSP Lua apps with the
        name and version from their manifest. Use it to get the folder name ac_set_python_app needs; Lua apps have no
        on/off switch here (CSP manages them in game). Cars and tracks are listed by ac_list_content."""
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

    def list_content(self, kind: ContentKind = "cars", filter: ContentFilter = "", limit: ContentLimit = 100) -> dict:
        """List installed cars or tracks from content/. Cars: folder id, name, brand, class, version and how many saved
        setups (Documents/Assetto Corsa/setups, excluding last.ini). Tracks: folder id, country and each layout with
        its name and length. Use it to find the exact folder id of a car or track; apps are listed by ac_list_apps.
        Local files only, no network."""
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
        """List the post-processing filters installed in system/cfg/ppfilters and the one active in cfg/video.ini. Use it
        to pick a valid name for ac_set_pp_filter; a filter's own settings are readable with
        ac_read_text('sys/ppfilters/<name>.ini')."""
        video = self.paths.roots["cfg"] / "video.ini"
        active = ini.parse(ini.load(video)[0]).get("POST_PROCESS", {}).get("FILTER") if video.exists() else None
        return {"active": active, "available": sorted(p.stem for p in self.paths.ppfilters.glob("*.ini"))}

    def read_text(self, file: FileId, max_chars: MaxChars = 20000) -> dict:
        """Read an allowed text file verbatim, comments and formatting kept: Lua/Python app scripts, ppfilter files, or
        INI files whose comments matter. Use it before ac_replace_text, whose snippet must match this text exactly;
        for parsed INI values prefer ac_read. Allowed: .ini .txt .lut .lua .py .json .cfg. Returns the line count and
        truncated=true when cut at max_chars."""
        path = self.resolve(file)
        if not path.exists():
            return {"ok": False, "error": f"not found: {path}"}
        lines = ini.load(path)[0]
        text = "\n".join(lines)
        return {"ok": True, "file": file, "lines": len(lines), "content": text[:max_chars], "truncated": len(text) > max_chars}

    def list_backups(self, limit: BackupLimit = 10) -> list[dict]:
        """List the most recent backups this server made before each write, newest first: folder name, reason (e.g.
        'apply csp preset VR') and the files it holds. Use it to pick a backup for ac_diff (what changed since) or
        ac_undo (restore it)."""
        out = []
        for d in self._backup_dirs()[: max(1, limit)]:
            manifest = d / "manifest.json"
            m = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
            out.append({"backup": d.name, "reason": m.get("reason"), "files": [f["original"] for f in m.get("files", [])]})
        return out

    def diff(self, backup: BackupName = "") -> dict:
        """Show what changed since a backup: key by key for .ini files and video presets, as a unified diff for other
        files, with a status per file (changed, unchanged, created, deleted). Read only. Use it before ac_undo to see
        what undo would revert, or to answer 'what did we change since it worked'; backup names come from
        ac_list_backups."""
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

    def set(self, file: FileId, section: Section, key: Key, value: Value) -> dict:
        """Change one key in an INI file, keeping comments, spacing and line endings; adds the key, or the section, if
        missing. The file is backed up and the change logged first, so ac_undo reverts it. For several keys use
        ac_set_many (one backup); for non-INI text use ac_replace_text. Returns before/after and a warning when AC or
        Content Manager is open.

        Example: ac_set('ext/vr_tweaks.ini', 'OPENXR_TWEAKS', 'EYE_TRACKING', '1')."""
        return self.set_many([{"file": file, "section": section, "key": key, "value": value}])

    def set_many(self, changes: Changes) -> dict:
        """Apply several INI key changes with a single backup, so one ac_undo reverts all of them. Use it instead of
        repeated ac_set when changes belong together (e.g. one VR tweak touching two files). Files are written only
        where a value actually changes; returns before/after per key, or unchanged=true when nothing changed."""
        by_path: dict[Path, list[IniChange]] = {}
        for c in changes:
            by_path.setdefault(self.resolve(c["file"]), []).append(c)
        planned: dict[Path, tuple[list[str], ini.TextFormat]] = {}
        results = []
        for path, items in by_path.items():
            lines, fmt = ini.load(path)
            for item in items:
                value = str(item["value"])
                lines, old = ini.set_key(lines, item.get("section", ""), item["key"], value)
                if old != value:
                    planned[path] = (lines, fmt)
                results.append({"file": item["file"], "section": item.get("section", ""), "key": item["key"],
                                "before": old, "after": value, "changed": old != value})
        if not planned:
            return {"ok": True, "changes": results, "unchanged": True}
        backup = self._backup(list(planned), f"set {len(changes)} key(s)")
        for path, (lines, fmt) in planned.items():
            ini.save(path, lines, fmt)
        self._log({"action": "set", "changes": [r for r in results if r["changed"]], "backup": backup})
        return {"ok": True, "changes": results, "backup": backup, "warning": self._warning()}

    def apply_video_preset(self, name: VideoPresetName) -> dict:
        """Overwrite cfg/video.ini with a Content Manager video preset, the way CM applies it (resolution, camera/VR
        mode, filter). video.ini is backed up first. When switching between VR and monitor prefer ac_switch_mode,
        which also applies the matching CSP preset; mixing the two can crash AC while loading."""
        path = self.paths.video_presets / f"{name}.cmpreset"
        if not path.exists():
            return {"ok": False, "error": "preset not found", "available": self.list_presets()["video"]}
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        target = self.paths.roots["cfg"] / "video.ini"
        backup = self._backup([target], f"apply video preset {name}")
        ini.save(target, data["VideoData"].replace("\r\n", "\n").rstrip("\n").split("\n"), ini.load(target)[1])
        self._log({"action": "apply_video_preset", "preset": name, "backup": backup})
        return {"ok": True, "preset": name, "backup": backup, "warning": self._warning()}

    def save_video_preset(self, name: VideoPresetName) -> dict:
        """Save the current cfg/video.ini as a Content Manager video preset, creating it or overwriting a preset with the
        same name (the old one is backed up). Use it to keep a working setup before experimenting;
        ac_apply_video_preset loads it back."""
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

    def apply_csp_preset(self, name: CspPresetName) -> dict:
        """Apply a Content Manager CSP preset: rewrites the ext/*.ini override of every module the preset covers, leaving
        other modules alone. The touched files are backed up first. For VR/monitor switching prefer ac_switch_mode,
        which applies the matching video preset too."""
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

    def save_csp_preset(self, name: CspPresetName) -> dict:
        """Save the current CSP overrides (every ext/*.ini with settings) as a Content Manager CSP preset, creating it or
        overwriting one with the same name (the old one is backed up). Use it to snapshot a working CSP setup before
        trying changes, or to pair it with a video preset in ac_set_mode. The game config itself is not touched."""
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
        """List the named setups (e.g. 'vr', 'monitor'), each a Content Manager CSP preset + video preset that must be
        applied together. 'current' is the mode whose video preset matches cfg/video.ini right now (None if none
        matches). Use it before ac_switch_mode to get a valid name; define modes with ac_set_mode."""
        modes = self._load_modes()
        return {"ok": True, "modes": modes, "current": self._current_mode(modes), "file": str(self._modes_path)}

    def set_mode(self, mode: ModeName, csp_preset: CspPresetName, video_preset: VideoPresetName) -> dict:
        """Define or update a named setup (e.g. 'vr', 'monitor') as a CSP preset + video preset pair, stored in
        modes.json in this server's data folder (backed up). Nothing is applied; run ac_switch_mode for that. Both
        presets must exist (ac_list_presets), otherwise nothing is saved."""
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

    def switch_mode(self, mode: ModeName) -> dict:
        """Switch between setups (e.g. VR <-> monitor) by applying the mode's CSP preset and video preset together.
        Applying only one of them can leave VR-only CSP options (OpenXR, VRS) active on a monitor, which may crash the
        game while loading. Refuses while Assetto Corsa is running; nothing changes if a preset is missing. Both files
        are backed up, so ac_undo reverts each."""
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

    def set_python_app(self, app: PythonApp, active: AppActive) -> dict:
        """Turn an AC Python app on or off via ACTIVE in cfg/python.ini (backup + log, undoable); takes effect next
        session. app is the folder name from ac_list_apps; if it is not installed nothing changes and the installed
        names are returned. Lua apps are managed by CSP in game, not here."""
        if not (self.paths.ac_root / "apps" / "python" / app).is_dir():
            return {"ok": False, "error": "app not found", "apps": [a["app"] for a in self.list_apps()["python"]]}
        return self.set("cfg/python.ini", app.upper(), "ACTIVE", "1" if active else "0")

    def set_pp_filter(self, name: PpFilterName) -> dict:
        """Set the active post-processing filter, [POST_PROCESS] FILTER in cfg/video.ini (backup + log, undoable). The
        filter must exist in system/cfg/ppfilters (ac_list_pp_filters), otherwise nothing changes and the available
        names are returned. Video presets carry their own filter, so a later ac_apply_video_preset or ac_switch_mode
        replaces it; ac_save_video_preset keeps it."""
        if not (self.paths.ppfilters / f"{name}.ini").exists():
            return {"ok": False, "error": "filter not found", "available": self.list_pp_filters()["available"]}
        return self.set("cfg/video.ini", "POST_PROCESS", "FILTER", name)

    def write_text(self, file: FileId, content: FileContent) -> dict:
        """Replace the entire content of a text or script file, creating it if missing; the file's BOM and line endings
        are kept. The old file is backed up first (undoable). Use it for new files or full rewrites; to change one INI
        key use ac_set, to change one snippet use ac_replace_text, which leaves the rest untouched."""
        path = self.resolve(file)
        fmt = ini.load(path)[1]
        backup = self._backup([path], f"write_text {file}")
        ini.save(path, content.replace("\r\n", "\n").rstrip("\n").split("\n"), fmt)
        self._log({"action": "write_text", "file": file, "chars": len(content), "backup": backup})
        return {"ok": True, "file": str(path), "backup": backup, "warning": self._warning()}

    def replace_text(self, file: FileId, old: OldSnippet, new: NewSnippet) -> dict:
        """Replace one exact snippet in a text or script file, leaving everything else as it was. Fails without writing
        if the snippet appears 0 or 2+ times, so read the file with ac_read_text first and include enough context to
        be unique. Backup + log, undoable. For INI keys ac_set is simpler."""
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

    def install_mod(self, zip_path: ModSource, dry_run: DryRun = True) -> dict:
        """Install an already-downloaded mod (CSP/Pure-style folders, ppfilters, apps, cars, tracks) from a .zip, .7z,
        .rar or an extracted folder. dry_run=True only shows the plan: files, overwrites and skipped entries. Real
        install: AC must be closed; every overwritten file is backed up, and ac_undo restores them and removes files
        that did not exist. Executables and scripts are never copied; entries escaping the game folder are refused.
        .7z/.rar need 7-Zip installed."""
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

    def undo(self, backup: BackupName = "") -> dict:
        """Restore the files of a backup (empty = the most recent): copies them back and deletes files that did not exist
        at that point (e.g. from ac_install_mod). The current state is backed up first, so undo is undoable. Use
        ac_diff first to see what will be reverted; names come from ac_list_backups."""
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
