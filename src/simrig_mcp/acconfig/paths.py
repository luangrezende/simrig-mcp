"""Where Assetto Corsa, its user config and Content Manager presets live on this PC."""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_STEAM = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam"


def _known_documents_dir() -> Path | None:
    if sys.platform != "win32":
        return None
    import ctypes
    import uuid
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8)]

    u = uuid.UUID("FDD39AD0-238F-46AF-ADB4-6C85480369C7")  # FOLDERID_Documents (follows OneDrive redirection)
    guid = GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8).from_buffer_copy(u.bytes[8:]))
    out = ctypes.c_wchar_p()
    try:
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) != 0:
            return None
        return Path(out.value) if out.value else None
    finally:
        ctypes.windll.ole32.CoTaskMemFree(out)


def documents_dir() -> Path:
    return _known_documents_dir() or Path.home() / "Documents"


def _steam_dir() -> Path:
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                return Path(winreg.QueryValueEx(key, "SteamPath")[0])
        except OSError:
            pass
    return DEFAULT_STEAM


def steam_libraries(steam: Path | None = None) -> list[Path]:
    steam = steam or _steam_dir()
    libraries = [steam]
    vdf = steam / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        text = vdf.read_text(encoding="utf-8", errors="replace")
        for match in re.finditer(r'"path"\s+"([^"]+)"', text):
            path = Path(match.group(1).replace("\\\\", "\\"))
            if path not in libraries:
                libraries.append(path)
    return libraries


def find_ac_root(libraries: list[Path] | None = None) -> Path:
    candidates = [lib / "steamapps" / "common" / "assettocorsa" for lib in (libraries or steam_libraries())]
    return next((c for c in candidates if (c / "acs.exe").exists()), candidates[0])


@dataclass(frozen=True)
class AcPaths:
    ac_root: Path
    documents_cfg: Path
    cm_presets: Path
    data_dir: Path

    @classmethod
    def from_env(cls) -> AcPaths:
        env = os.environ
        local = Path(env.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        ac_docs = Path(env["AC_DOCUMENTS"]) if env.get("AC_DOCUMENTS") else documents_dir() / "Assetto Corsa"
        return cls(
            ac_root=Path(env["AC_ROOT"]) if env.get("AC_ROOT") else find_ac_root(),
            documents_cfg=ac_docs / "cfg",
            cm_presets=Path(env["CM_PRESETS"]) if env.get("CM_PRESETS") else local / "AcTools Content Manager" / "Presets",
            data_dir=Path(env["AC_CONFIG_MCP_HOME"]) if env.get("AC_CONFIG_MCP_HOME") else local / "ac-config-mcp",
        )

    @property
    def roots(self) -> dict[str, Path]:
        return {
            "cfg": self.documents_cfg,
            "ext": self.documents_cfg / "extension",
            "pure": self.ac_root / "extension" / "config-ext" / "Pure",
            "sys": self.ac_root / "system" / "cfg",
            "acroot": self.ac_root,
            "apps": self.ac_root / "apps",
            "extcfg": self.ac_root / "extension" / "config-ext",
        }

    @property
    def ppfilters(self) -> Path:
        return self.ac_root / "system" / "cfg" / "ppfilters"

    @property
    def csp_defaults(self) -> Path:
        return self.ac_root / "extension" / "config"

    @property
    def video_presets(self) -> Path:
        return self.cm_presets / "Video Settings"

    @property
    def csp_presets(self) -> Path:
        return self.cm_presets / "Custom Shaders Patch Presets"

    @property
    def backups(self) -> Path:
        return self.data_dir / "backups"

    @property
    def changes_log(self) -> Path:
        return self.data_dir / "changes.log"
