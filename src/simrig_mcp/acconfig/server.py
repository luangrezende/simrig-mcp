"""MCP server "acconfig": read and tune Assetto Corsa / CSP / Content Manager configuration."""
from __future__ import annotations

import os
from collections.abc import Callable

from ..compat import FastMCP, add_tool, env_flag
from .paths import AcPaths
from .store import AcConfig


def build_server(config: AcConfig | None = None, read_only: bool | None = None) -> FastMCP:
    config = config or AcConfig(AcPaths.from_env())
    if read_only is None:
        read_only = env_flag(os.environ.get("AC_CONFIG_MCP_READ_ONLY"))
    mcp = FastMCP("acconfig")
    reads: dict[str, Callable] = {
        "ac_status": config.status, "ac_list_files": config.list_files, "ac_read": config.read,
        "ac_csp_doc": config.csp_doc, "ac_list_presets": config.list_presets,
        "ac_read_video_preset": config.read_video_preset, "ac_list_apps": config.list_apps,
        "ac_list_pp_filters": config.list_pp_filters, "ac_read_text": config.read_text,
        "ac_list_backups": config.list_backups, "ac_list_modes": config.list_modes,
        "ac_crash_report": config.crash_report, "ac_versions": config.versions, "ac_diff": config.diff,
        "ac_list_content": config.list_content,
    }
    writes: dict[str, Callable] = {
        "ac_set": config.set, "ac_set_many": config.set_many, "ac_apply_video_preset": config.apply_video_preset,
        "ac_save_video_preset": config.save_video_preset, "ac_apply_csp_preset": config.apply_csp_preset,
        "ac_save_csp_preset": config.save_csp_preset, "ac_set_python_app": config.set_python_app,
        "ac_set_pp_filter": config.set_pp_filter, "ac_write_text": config.write_text,
        "ac_replace_text": config.replace_text, "ac_install_mod": config.install_mod, "ac_undo": config.undo,
        "ac_set_mode": config.set_mode, "ac_switch_mode": config.switch_mode,
    }
    for name, fn in reads.items():
        add_tool(mcp, fn, name, read_only=True, open_world=name == "ac_versions")
    if not read_only:
        for name, fn in writes.items():
            add_tool(mcp, fn, name, read_only=False, destructive=True)
    return mcp


def main() -> None:
    build_server().run()


if __name__ == "__main__":
    main()
