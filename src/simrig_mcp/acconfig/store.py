"""Assetto Corsa configuration operations. Every write is backed up first, logged, and reversible with undo()."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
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
INFO_SECTION_PREFIXES = ("ℹ", "â„¹")  # CSP's informational header, also as cp1252 mojibake


def running_processes() -> dict[str, bool]:
    try:
        p = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return {}
    names = {line.split(",")[0].strip('"').lower() for line in p.stdout.splitlines() if line}
    return {"assetto_corsa_running": "acs.exe" in names, "content_manager_running": "content manager.exe" in names}


class AcConfig:
    def __init__(self, paths: AcPaths, running: Callable[[], dict[str, bool]] = running_processes):
        self.paths = paths
        self._running = running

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
        if self._running().get("assetto_corsa_running"):
            return "Assetto Corsa is running: most changes apply on the next session (some CSP options apply live)."
        return None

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
            if s.startswith("[") and s.endswith("]"):
                current = s[1:-1]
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

    def read_video_preset(self, name: str) -> dict:
        """The video.ini stored inside a Content Manager video preset."""
        path = self.paths.video_presets / f"{name}.cmpreset"
        if not path.exists():
            return {"ok": False, "error": "preset not found", "available": self.list_presets()["video"]}
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return {"ok": True, "video": ini.parse(data.get("VideoData", "").splitlines())}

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
        return {"ok": True, "preset": name, "backup": backup,
                "warning": "If Content Manager is open it may show old values until it reloads. " + (self._warning() or "")}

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
            if s.startswith("[") and s.endswith("]") and ":" in s:
                module, _, section = s[1:-1].partition(":")
                current = (section, [])
                modules.setdefault(module, []).append(current)
            elif s.startswith("[") and s.endswith("]"):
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
        return {"ok": True, "file": str(path), "backup": backup}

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

    def install_mod(self, zip_path: str, dry_run: bool = True) -> dict:
        """Install a mod from an already-downloaded .zip (CSP/Pure-style folders, apps, cars, tracks).
        dry_run=True only shows the plan. Real install: AC must be closed; every overwritten file is backed up and
        undo() restores them and removes files that did not exist. Executables and scripts are never copied."""
        src = Path(zip_path)
        if not src.is_file() or src.suffix.lower() != ".zip":
            return {"ok": False, "error": "give an existing .zip (extract .7z/.rar and re-zip, or use Content Manager)"}
        self.paths.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix="acmod_", dir=str(self.paths.data_dir))).resolve()
        try:
            with zipfile.ZipFile(src) as z:
                for info in z.infolist():
                    target = (tmp / info.filename).resolve()
                    if target != tmp and tmp not in target.parents:
                        return {"ok": False, "error": f"zip entry escapes the target folder: {info.filename}"}
                z.extractall(tmp)
            plan = self._plan_install(tmp)
            if not plan:
                return {"ok": False, "error": "unrecognized layout (no apps/extension/content/system, car or track folder)"}
            files = [(f, dst / f.relative_to(s)) for s, dst in plan for f in sorted(s.rglob("*")) if f.is_file()]
            skipped = [f for f, _ in files if f.suffix.lower() in NEVER_INSTALL]
            to_copy = [(f, t) for f, t in files if f not in skipped]
            summary = {"destinations": sorted({str(dst) for _, dst in plan}), "files": len(to_copy),
                       "overwrites": sum(1 for _, t in to_copy if t.exists()),
                       "skipped_executables": [f.relative_to(tmp).as_posix() for f in skipped]}
            if dry_run:
                return {"ok": True, "dry_run": True, **summary}
            if self._running().get("assetto_corsa_running"):
                return {"ok": False, "error": "close Assetto Corsa before installing"}
            backup = self._backup([t for _, t in to_copy], f"install {src.name}")
            for f, t in to_copy:
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, t)
            self._log({"action": "install_mod", "zip": src.name, **summary, "backup": backup})
            return {"ok": True, **summary, "backup": backup}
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
        return {"ok": True, "restored_from": d.name, "files": restored, "safety_backup": safety}
