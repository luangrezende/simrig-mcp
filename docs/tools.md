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
| `ac_read_text`, `ac_list_backups` | `ac_install_mod` - .zip/.7z/.rar or folder, dry run by default; `ac_undo` |
| `ac_list_modes` - VR/monitor setups and the active one | `ac_set_mode`, `ac_switch_mode` - CSP + video preset together |
| `ac_crash_report` - last crash: AC stack, CSP fatal lines, track, dump | |
| `ac_versions` - installed CSP, WeatherFX (Pure Gamma/LCS...) and Lua apps; `check_online=True` compares CSP with acstuff.club | |
| `ac_diff` - what changed since a backup: key by key for ini and presets, lines for other files | |
| `ac_list_content` - installed cars (name, brand, class, version, saved setups) or tracks (layouts, length), with a filter | |

Content Manager does not watch these files, so an open CM may show old values and write them back over a change;
every write returns a `warning` while CM (or AC) is open. With AC running, most changes apply on the next session.

Every tool carries the MCP hints `readOnlyHint` / `destructiveHint`, so a client can let reads through and
ask before a change.

**Modes.** VR and monitor need different CSP options (OpenXR, VRS), so switching only the video preset can leave
VR-only CSP settings active on a monitor and crash the game while loading the track. `ac_set_mode("vr", csp_preset,
video_preset)` stores the pair in `modes.json` in the data folder; `ac_switch_mode("vr")` applies both, refuses while AC
is running and changes nothing if either preset is missing.

**Mod install.** `.7z` and `.rar` need [7-Zip](https://www.7-zip.org/); `.zip` and extracted folders work without it.
Archive entries that would land outside the game folder are refused, and executables/scripts are never copied.

## pimax-mcp

| Tool | Source |
|---|---|
| `pimax_status`, `pimax_doctor` | Pimax CLI |
| `pimax_settings` | Pimax CLI: quality, brightness, local dimming, overlay scale, eye tracking |
| `pimax_runtime_state` | PiService log: per-app render scale, FOV, foveated/quad views, smart smoothing, upscaling actually read by the runtime |
| `pimax_runtime_stats` | Compositor log: app vs compositor FPS, % missed frames, stale/discarded, GPU%/CPU% per session (`exe="acs"` for AC) |
| `pimax_save_session` | Saves one session's summary under a label, so it can be compared after the logs rotate |
| `pimax_compare` | Before/after: two sessions (saved label, PID or `latest`) metric by metric, with the threshold each delta must pass and a verdict |
| `pimax_set` | Pimax CLI, closed list of settings, `confirm=True` required |

Refresh rate, FOV, foveated rendering and Smart Smoothing are not exposed by the Pimax CLI; change them in Pimax Play.
The PimaxClient `config.json` (login token) is never read.

## shakeit-mcp

| Tool | What it returns |
|---|---|
| `shakeit_audit` | Findings for the active bass and motor profiles, following [one event, one owner](simhub-haptics-one-event-one-owner.md) |
| `shakeit_effects` | Effects of the active `bass` or `motors` profile: enabled, gain, filter, output, routed |
| `shakeit_outputs` | Shaker sound outputs (filters, latency mode, channels) and the motor routing table per output |
| `shakeit_profiles` | Profiles for `bass` or `motors`: active one and which games use each |
| `shakeit_set_profile` | Makes a profile active (and the one loaded for a game). `confirm=True` required, SimHub must be closed, backed up |
| `shakeit_undo` | Restores the settings file from a backup; the current file is backed up first |

`shakeit_set_profile` changes only `activeProfileId` and `LastGameProfiles[game]` in the settings file and keeps
the rest byte for byte. SimHub keeps settings in memory and saves them on exit, so it refuses while SimHub is open.

**Measuring a change.** Drive a few minutes in VR, `pimax_save_session("before")`, make one change, drive the same
car and track again, then `pimax_compare("before", "latest")`. Each metric has a minimum delta (2 FPS mean, 3 FPS 1%
low, 0.5 points of missed frames, 5 stale frames per minute, 5 points of GPU/CPU p95); smaller deltas count as noise,
and sessions under 60 s are inconclusive.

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
| `PIMAX_MCP_HOME` | `%LOCALAPPDATA%\pimax-mcp` (`changes.log`, saved sessions) |
| `PIMAX_MCP_READ_ONLY` | off |
| `SIMHUB_DIR` | `%ProgramFiles(x86)%\SimHub` (settings read from `PluginsData\Common`) |
| `SHAKEIT_MCP_HOME` | `%LOCALAPPDATA%\shakeit-mcp` (backups and `changes.log`) |
| `SHAKEIT_MCP_READ_ONLY` | off |

## Development

```powershell
uv sync
uv run pytest
uv run ruff check .
```

Tests run against temporary folders and fake processes; they never touch a real game or headset.
