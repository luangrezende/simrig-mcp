# Tools and configuration

Reference for the three servers in [simrig-mcp](../README.md).

## ac-config-mcp

Files are addressed as `<root>/<relative path>`:
`cfg/` (Documents\Assetto Corsa\cfg), `ext/` (CSP overrides), `pure/`, `sys/` (game `system\cfg`),
`apps/`, `extcfg/` (`extension\config-ext`), `acroot/` (only `opencomposite.ini`).

| Read | Write (backup + log + undo) |
|---|---|
| `ac_status` - AC/CM running, roots, last changes | `ac_set`, `ac_set_many` - set ini keys |
| `ac_list_files`, `ac_read` - ini files as values | `ac_apply_video_preset`, `ac_save_video_preset` |
| `ac_csp_doc` - CSP default + inline docs + your override | `ac_apply_csp_preset`, `ac_save_csp_preset` |
| `ac_list_presets`, `ac_read_video_preset` | `ac_set_pp_filter`, `ac_set_python_app` |
| `ac_list_pp_filters`, `ac_list_apps` | `ac_write_text`, `ac_replace_text` - Lua/Python/config text |
| `ac_read_text`, `ac_list_backups` | `ac_install_mod` (dry run by default), `ac_undo` |

Content Manager does not watch these files, so an open CM may show old values until it reloads.
With AC running, most changes apply on the next session.

## pimax-mcp

| Tool | Source |
|---|---|
| `pimax_status`, `pimax_doctor` | Pimax CLI |
| `pimax_settings` | Pimax CLI: quality, brightness, local dimming, overlay scale, eye tracking |
| `pimax_runtime_state` | PiService log: per-app render scale, FOV, foveated/quad views, smart smoothing, upscaling actually read by the runtime |
| `pimax_runtime_stats` | Compositor log: app vs compositor FPS, % missed frames, stale/discarded, GPU%/CPU% per session (`exe="acs"` for AC) |
| `pimax_set` | Pimax CLI, closed list of settings, `confirm=True` required |

Refresh rate, FOV, foveated rendering and Smart Smoothing are not exposed by the Pimax CLI; change them in Pimax Play.
The PimaxClient `config.json` (login token) is never read.

## shakeit-mcp

| Tool | What it returns |
|---|---|
| `shakeit_audit` | Findings for the active bass and motor profiles, following [one event, one owner](simhub-haptics-one-event-one-owner.md) |
| `shakeit_effects` | Effects of the active `bass` or `motors` profile: enabled, gain, filter, output, routed |
| `shakeit_outputs` | Shaker sound outputs (filters, latency mode, channels) and the motor routing table per output |

The same audit runs without any AI: `uvx simrig-mcp shakeit-audit` (add `--json` for the full result).

## Configuration

Everything is auto-detected; override only if needed.

| Variable | Default |
|---|---|
| `AC_ROOT` | Steam library containing `steamapps\common\assettocorsa` (reads `libraryfolders.vdf`) |
| `AC_DOCUMENTS` | `<Documents>\Assetto Corsa` (follows OneDrive folder redirection) |
| `CM_PRESETS` | `%LOCALAPPDATA%\AcTools Content Manager\Presets` |
| `AC_CONFIG_MCP_HOME` | `%LOCALAPPDATA%\ac-config-mcp` (backups and `changes.log`) |
| `AC_CONFIG_MCP_READ_ONLY` | off |
| `PIMAX_CLI` | `%ProgramFiles%\Pimax\PimaxClient\pimaxui\resources\pimaxcli\pimax.exe` |
| `PIMAX_MCP_HOME` | `%LOCALAPPDATA%\pimax-mcp` (`changes.log`) |
| `PIMAX_MCP_READ_ONLY` | off |
| `SIMHUB_DIR` | `%ProgramFiles(x86)%\SimHub` (settings read from `PluginsData\Common`) |

## Development

```powershell
uv sync
uv run pytest
uv run ruff check .
```

Tests run against temporary folders and fake processes; they never touch a real game or headset.
