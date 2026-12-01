# simrig-mcp

[![CI](https://github.com/luangrezende/simrig-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/luangrezende/simrig-mcp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/luangrezende/simrig-mcp/blob/main/LICENSE)
[![simrig-mcp MCP server](https://glama.ai/mcp/servers/luangrezende/simrig-mcp/badges/score.svg)](https://glama.ai/mcp/servers/luangrezende/simrig-mcp)

Three [MCP](https://modelcontextprotocol.io) servers that let an AI assistant (Claude Code, Claude Desktop, Cursor, ...)
work on a Windows sim racing rig the way a careful engineer would: read the real configuration, change one thing,
keep a backup, measure, and roll back if it got worse.

```mermaid
flowchart LR
    client["MCP client<br/>Claude Code, Claude Desktop, Cursor"]
    ac["ac-config-mcp"]
    pm["pimax-mcp"]
    sh["shakeit-mcp"]
    acf["AC cfg, CSP and Content Manager files"]
    bk["ac-config-mcp backups, manifest, changes.log"]
    sbk["shakeit-mcp backups with manifest"]
    cli["Pimax Play CLI pimax.exe"]
    plog["Pimax PiService logs and runtime"]
    shf["SimHub ShakeIt settings JSON"]
    client --> ac
    client --> pm
    client --> sh
    ac -->|"edits"| acf
    ac -->|"backup, undo"| bk
    pm -->|"get, set with confirm"| cli
    pm -->|"reads"| plog
    sh -->|"audit, switch profile"| shf
    sh -->|"backup, undo"| sbk
```

| Server | What it does |
|---|---|
| **`ac-config-mcp`** | Reads and edits **Assetto Corsa**, **Custom Shaders Patch** and **Content Manager** configuration: `video.ini`, CSP overrides, Pure config, CM video/CSP presets, post-processing filters, Python/Lua apps, VR/monitor modes, crash reports, mod install from .zip/.7z/.rar. Every write is backed up and undoable. |
| **`pimax-mcp`** | Reads and adjusts a **Pimax** headset through the official Pimax Play CLI, and parses the Pimax runtime logs for what the CLI does not show: the render settings actually in effect per game, and per-session app/compositor FPS with missed, stale and discarded frames. Compares two sessions before/after a change. |
| **`shakeit-mcp`** | Audits **SimHub ShakeIt** haptics (bass shakers and motor outputs such as Arduino, Fanatec or Simagic, and a SimParts belt): the same event on several devices, continuous effects stacked on one shaker, gain headroom, effects that are on but routed nowhere. Switches the active profile only with your OK and SimHub closed. |

**Status:** beta, actively maintained (0.5.1, November 2026). I use it on my own rig every week; Windows only. Bug reports and ideas go in
[issues](https://github.com/luangrezende/simrig-mcp/issues).

## Why not just edit the files, or use Content Manager presets?

You can, and CM presets stay the right tool for setups you already trust. simrig-mcp lets an assistant try one
change at a time on the real files without you losing track.

- **Backup before every write**, one folder per change with a manifest, plus a JSON-lines `changes.log`.
- **`ac_undo`** restores any backup, and backs up the current state first, so undo is undoable. `ac_diff` shows,
  key by key, what undo would revert.
- **Surgical edits**: comments, BOM and CRLF line endings survive; only the key you set changes.
- **Fenced paths**: known roots and text extensions only. No `..`, no executables, no arbitrary files.
- **Mod install is a dry run by default**, refuses archive entries that escape the game folder, never copies `.exe/.dll/.bat/.ps1/...`,
  and refuses to install while the game is open.
- **Pimax changes need `confirm=True`**, which the model is told to pass only after you approve, against a closed list.
- **Tools say what they do**: reads are marked `readOnlyHint`, writes `destructiveHint`, so your client can auto-approve reads.
- **Read-only mode**: `AC_CONFIG_MCP_READ_ONLY=1` / `PIMAX_MCP_READ_ONLY=1` / `SHAKEIT_MCP_READ_ONLY=1` and the write tools are not even registered.

## Quick start

You need Windows and [uv](https://docs.astral.sh/uv/), which brings its own Python. In Claude Code:

```powershell
claude mcp add acconfig -- uvx simrig-mcp acconfig
claude mcp add pimax -- uvx simrig-mcp pimax
claude mcp add shakeit -- uvx simrig-mcp shakeit
```

Any other MCP client (Claude Desktop, Cursor, ...):

```json
{
  "mcpServers": {
    "acconfig": { "command": "uvx", "args": ["simrig-mcp", "acconfig"] },
    "pimax":    { "command": "uvx", "args": ["simrig-mcp", "pimax"] },
    "shakeit":  { "command": "uvx", "args": ["simrig-mcp", "shakeit"] }
  }
}
```

Add only the servers for the gear you have:

- `acconfig`: Assetto Corsa (Steam). CSP and Content Manager are optional, but most tools assume them.
- `pimax`: Pimax Play running (tested with Pimax Play 2.0.4 and a Crystal OG). The CLI ships with Pimax Play.
- `shakeit`: SimHub installed. Reading works with SimHub open or closed; switching a profile needs it closed.

Without uv: `pip install simrig-mcp` (Python 3.10+) puts `ac-config-mcp`, `pimax-mcp` and `simrig-mcp` on your PATH.
Published on [PyPI](https://pypi.org/project/simrig-mcp/) and in the official
[MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.luangrezende/ac-config-mcp`,
`io.github.luangrezende/pimax-mcp` and `io.github.luangrezende/shakeit-mcp`.

<!-- mcp-name: io.github.luangrezende/ac-config-mcp -->
<!-- mcp-name: io.github.luangrezende/pimax-mcp -->
<!-- mcp-name: io.github.luangrezende/shakeit-mcp -->

## Try it

Check your haptics without any AI, straight from a terminal:

```powershell
uvx simrig-mcp shakeit-audit
```

```text
Source: C:\Program Files (x86)\SimHub\PluginsData\Common
Bass profile: <your bass profile> | Motors profile: <your motors profile>
[INFO] Belt heave is on
        Heave on the belt pulls over bumps and kerbs and can be confused with braking. Check it adds something.
```

Add `--json` for the full result. With the servers added to your client, ask something like:

> "AC in VR feels choppy on the straight after turn 1. Check what the Pimax runtime is doing and suggest one change."

The assistant reads `pimax_runtime_stats(exe="acs")` (missed frames, GPU%), `pimax_runtime_state` and
`ac_read("ext/vr_tweaks.ini")`, proposes a single change, applies it with `ac_set` after you agree, and after
your next stint compares the stats again. If it got worse: `ac_undo`.

More things people ask:

> "I just downloaded a ppfilter zip to Downloads. Install it and make it the filter in my VR preset."

`ac_install_mod` shows the plan first (files, overwrites, skipped executables), installs with a backup, then
`ac_set_pp_filter` and `ac_save_video_preset` keep your old preset untouched as a way back.

> "AC crashed while loading the track. What happened?"

`ac_crash_report` pulls the crash stack from the AC log, the fatal lines from the CSP log, the track and the dump file.

> "It felt better yesterday. What did we change since then?"

`ac_list_backups` + `ac_diff` list every key that moved since that backup, before anything is undone.

> "Switch to monitor" / "back to VR"

`ac_switch_mode` applies the CSP preset and the video preset together, so VR-only CSP options never end up on the
monitor (a common cause of crashes on load).

## What it does not do

- Run on Linux or macOS: Assetto Corsa, Pimax Play and SimHub are Windows tools, and so are the paths here.
- Change Pimax refresh rate, FOV, foveated rendering or Smart Smoothing: the Pimax CLI does not expose them, so set
  them in Pimax Play. The PimaxClient `config.json` (login token) is never read.
- Edit SimHub effects or gains: `shakeit-mcp` only reads them and switches between profiles you already have.
- Stop an open Content Manager from writing its own settings back: every write warns you to restart CM first.

## Guides

Two guides came out of this work and are useful without any AI at all:

- [Eye-tracked foveated rendering in Assetto Corsa on a Pimax](https://github.com/luangrezende/simrig-mcp/blob/main/docs/assetto-corsa-csp-openxr-eye-tracked-vrs.md),
  in CSP's native OpenXR mode. I couldn't find this written anywhere else.
- [SimHub haptics: one event, one owner](https://github.com/luangrezende/simrig-mcp/blob/main/docs/simhub-haptics-one-event-one-owner.md).

Every tool, the file roots, the environment variables and how to run the tests:
[docs/tools.md](https://github.com/luangrezende/simrig-mcp/blob/main/docs/tools.md).

## Why I built this

I'm a huge sim racing fan. My rig is a Fanatec direct drive wheel, a Pimax Crystal in VR and a SimHub setup with
bass shakers, vibration motors, wind and an active belt tensioner, mostly driving Assetto Corsa with CSP.

Anyone with a rig like that knows the pain: hundreds of settings spread across `video.ini`, CSP overrides, Content
Manager presets, Pimax Play and the runtime, and every forum thread swears by a different combination. I wanted an
assistant to tune it like an engineer would, so I built these servers to give it exactly that, safely. I'm sharing
it in case it saves other sim racers some evenings of trial and error.

## License

[MIT](https://github.com/luangrezende/simrig-mcp/blob/main/LICENSE). Not affiliated with Kunos Simulazioni,
Ilja Jusupov (CSP / Content Manager), Pimax or SimHub.
