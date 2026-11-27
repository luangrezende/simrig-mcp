# Assetto Corsa in CSP's native OpenXR mode with eye-tracked foveated rendering (Pimax)

Most Assetto Corsa VR guides for Pimax headsets go through **OpenComposite**: AC speaks OpenVR, OpenComposite
translates it to the Pimax OpenXR runtime. That works, but the OpenVR API has no gaze data, so **no foveated
rendering in CSP can follow your eyes** on that path.

CSP 0.3.x ships its own OpenXR client. With it, CSP's variable rate shading (VRS) can follow the headset's eye
tracker. This page shows how to switch it on and what happened when I measured it. It is undocumented in the
community guides I found, so treat it as experimental.

## Test system

| | |
|---|---|
| Headset | Pimax Crystal OG (eye tracking), 90 Hz |
| Runtime | Pimax Play 2.0.4, Pimax OpenXR runtime active |
| PC | RTX 4090 (driver 621.14), Ryzen 7 7800X3D, Windows 11 |
| Game | Assetto Corsa + CSP 0.3.1 + Content Manager, Pure 3.x |

## How it was found

Strings inside CSP 0.3.1 (`dwrite.dll`) show an OpenXR client (`xrCreateInstance`, `OpenXR: instance ready`), the
camera mode value `__EXT_OPENXR` next to `OCULUS` / `OPENVR`, the message *"OpenXR requested; ACS will construct
StereoCameraVive"*, and a request for `XR_EXT_eye_gaze_interaction`. The Pimax OpenXR runtime
(`PiOpenXR_64.dll`) exposes that extension. CSP's own `extension\config\vr_tweaks.ini` documents
`[OPENXR_TWEAKS] EYE_TRACKING=1`: *"detailed areas of VRS follow the gaze, as long as the runtime provides that data"*.

## Setup

Take a backup of `Documents\Assetto Corsa\cfg` first (or let `ac-config-mcp` do it, see the end).

1. **Pimax Play**: calibrate eye tracking, turn **Pimax Play foveated rendering off** (do not stack two foveation layers).
2. **`Documents\Assetto Corsa\cfg\video.ini`**:
   ```ini
   [CAMERA]
   MODE=__EXT_OPENXR
   ```
   The Content Manager build I used has no UI entry for this value. Save it as a separate CM video preset so your normal
   OpenVR preset stays one click away, and re-check the file after picking a preset in CM.
3. **`Documents\Assetto Corsa\cfg\extension\vr_tweaks.ini`** (CSP overrides):
   ```ini
   [SINGLE_PASS_STEREO]
   USE_VRS=1
   VRS_PRESET=PIMAX_RECOMMENDED
   VRS_GAZE_DEBUG=1        ; first launch only: draws the VRS areas so you can see them follow your eyes

   [OPENXR_TWEAKS]
   EYE_TRACKING=1
   RESOLUTION_MULTIPLIER=0.8
   ```
   When CM applies a CSP preset it drops keys that equal the CSP default (`USE_VRS=1`, `EYE_TRACKING=1` may vanish
   from the file). They are still active.
4. Launch from Content Manager. It opens directly in the headset; OpenComposite is not used in this mode.

### Check it is really working

`Documents\Assetto Corsa\logs\custom_shaders_patch.log` should mention the OpenXR session, `eye gaze tracking` and
`VRS gaze from eye tracker`. With `VRS_GAZE_DEBUG=1` the sharp area visibly follows your eyes. Turn the debug
overlay off afterwards; it costs performance.

## Results

Fixed scenario: BMW Z4 GT3, Red Bull Ring GP, clear 12:00, no AI, 90 Hz, Pimax render quality "high".
Frame times from [XRFrameTools](https://github.com/fredemmott/XRFrameTools) (OpenXR API layer, per frame);
missed frames from the Pimax compositor log (`pimax_runtime_stats` in this repo).

| Run | Per-eye resolution | Avg FPS | GPU render p95 | App CPU p95 | Late frames (> 1.5× budget) | Pimax missed |
|---|---|---|---|---|---|---|
| OpenXR + gaze VRS, multiplier 1.0, mirror 256 | 4560×5396 | 60 | 18.1 ms | 14.2 ms | 46% | n/a |
| OpenXR + gaze VRS, multiplier 0.8, mirror 1024 (2 per frame) | ≈3648×4317 | **88.7** | **10.4 ms** | 1.3 ms | **0.5%** | 1.4% |

The 90 Hz budget is 11.1 ms. The second run holds it, with little headroom.

**Read this honestly:**
- One run per condition; my own protocol asks for three. Driving variation is not ruled out.
- Run 2 changed several things at once; most of the gain is the resolution multiplier (−36% pixels). The gaze-driven
  VRS is what makes 0.8 look acceptable in the centre of view, but its isolated cost/benefit was not measured.
- I did **not** measure the OpenComposite path on the same scenario, so this is not a proof that OpenXR mode beats it.
  It is proof that eye-tracked VRS works in AC on a Pimax, and a working starting point.
- `RESOLUTION_MULTIPLIER` belongs to `[OPENXR_TWEAKS]` and only applies in this mode. On the OpenComposite path the
  game renders at the full Pimax resolution, which matters if you compare the two.

## What crashed or did not help (CSP 0.3.1, driver 621.14)

| Change | Result |
|---|---|
| `VRS_PRESET=CUSTOM` with narrow areas (`VRS_RATE=6`, `VRS_AREA=4`) | Crash in the NVIDIA driver (`nvwgf2umx`) ~9 ms after "VRS gaze from eye tracker", twice. Stick to the built-in presets. |
| DLSS (CSP `[FSR] OLD_IMPLEMENTATION=3`) **with** VRS, two variants | Crash in `nvwgf2umx` during load, both times. **DLSS + VRS = crash** on this combination. |
| DLSS **without** VRS, multiplier 1.0, MSAA off | Ran: 86.6 FPS, GPU p95 11.1 ms. No FPS gain over gaze VRS and visibly softer at distance. Dropped. |
| `VRS_PRESET=PIMAX_LOW` instead of `PIMAX_RECOMMENDED` | No gain (GPU p95 11.3 vs 10.4 ms, late frames 2.7% vs 0.5%, one run). Kept RECOMMENDED. |
| DLSS log says *"Failed to activate ... enable Allow in VR"* | Needs `ALLOW_IN_VR=1` in `extra_fx.ini`; did not avoid the crash. |

## Small fixes found along the way

- **Apps taskbar pops up in VR**: CSP's `[CONTROLLERS_INTEGRATION] INTERACT_WITH_UI=1` turns the Pimax controller into
  a pointer; resting near the edge opens the taskbar. `gui.ini [HIDE] HIDE_TASKBAR=1` in the VR CSP preset fixes it
  and the pointer still clicks menus.
- **First launch closed while loading**: another process (a local LLM server) held ~18 GB of VRAM. After closing it,
  the session loaded normally. Check VRAM before the first OpenXR launch; CSP rebuilds shader caches then.
- **Image too dark** at Pimax local dimming 100: 60 looked better on the Crystal OG (`pimax_set local_dimming 60`).

## Doing it with the MCP servers

The whole procedure is a handful of `ac-config-mcp` calls, each backed up and undoable:

```text
ac_set_many([
  {file: "cfg/video.ini",        section: "CAMERA",             key: "MODE",                  value: "__EXT_OPENXR"},
  {file: "ext/vr_tweaks.ini",    section: "SINGLE_PASS_STEREO", key: "USE_VRS",               value: "1"},
  {file: "ext/vr_tweaks.ini",    section: "SINGLE_PASS_STEREO", key: "VRS_PRESET",            value: "PIMAX_RECOMMENDED"},
  {file: "ext/vr_tweaks.ini",    section: "OPENXR_TWEAKS",      key: "EYE_TRACKING",          value: "1"},
  {file: "ext/vr_tweaks.ini",    section: "OPENXR_TWEAKS",      key: "RESOLUTION_MULTIPLIER", value: "0.8"}
])
ac_save_video_preset("VR (OpenXR CSP)")
ac_save_csp_preset("VR gaze VRS")
# drive, then:
pimax_runtime_stats(exe="acs")
# not happy:
ac_undo()
```
