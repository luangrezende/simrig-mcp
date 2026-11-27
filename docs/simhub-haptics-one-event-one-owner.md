# SimHub haptics: one event, one owner

A rig with a direct drive wheel, bass shakers, vibration motors and an active belt can tell you everything the car
is doing, or it can turn into a constant buzz where you no longer notice ABS or a locking wheel. The difference is
rarely gain. It is **how many devices say the same thing at the same time**.

The rule this guide (and `simrig-mcp shakeit-audit`) is built on:

> **Every physical event has one main owner device.** The others stay silent for that event, or add something clearly
> different. Choose the owner by physical meaning, not by intensity.

## Why it matters

- **Same event on several devices adds up into noise.** ABS on the seat shaker, the pedal motor and the belt at once
  feels strong but tells you less: you can no longer tell ABS from a kerb.
- **Continuous effects mask short events.** Speed, RPM, road texture and G-forces all running on one shaker compete
  for amplitude. The amplifier saturates sooner and short, important events (ABS, wheel lock, gear shift) get lost.
- **Redundant pairs say the same thing twice.** `Speed` and `Localized speed`, `RPM` and `RPM sound`, `Wheels rumble`
  and `Road texture` mostly represent the same physics.

## A matrix that works

A starting point for a rig with all four device types. Fill in yours; the point is one owner per row.

| Event | Wheel (FFB) | Belt | Bass shaker | Motors |
|---|---|---|---|---|
| Braking (deceleration) | weight change (game) | **owner**: surge | off (`Deceleration G-force`) | off |
| ABS | — | off | **owner** (or motors) | alternative owner: localized ABS |
| Wheel lock | lightness (game) | — | — | **owner**: lock per corner |
| Cornering (lateral G) | steering force (game) | **owner**: sway, tighten only | off (`Lateral G-force`) | — |
| Loss of grip / slip | lightness, counter-steer (game) | — | — | **owner**: slip / traction loss per corner |
| Kerbs, grass | texture in the rim (game) | — | complement: rumble | **owner**: localized rumble |
| Road texture | (game) | — | **owner**: ONE of `Road vibration` / `Simulated road texture` | — |
| Impacts | peak (game) | — | **owner**: impacts | optional: localized impacts |
| Engine | — | — | **owner**: ONE of `RPM` / `Engine vibration` | — |
| Gear shift | — | alternative owner: gear pulse | **owner** (or belt) | — |
| Speed | — | — | off: `Speed` has no physical meaning | wind fan |

Notes:
- A belt servo is too slow to render vibration well. ABS and gear pulses usually read better on a shaker.
- Belt heave can pull over bumps and kerbs and feel like braking. Keep it only if it adds something you can name.
- Without a belt, sustained forces (braking, cornering) belong to the wheel and, at most, one low-gain shaker effect.

## Order of changes

One change per session, same car, same track, three laps each. Make a new ShakeIt profile first so the old one stays
one click away.

1. Turn off G-force effects on the bass shaker if a belt owns sustained forces.
2. Keep one engine effect (`RPM` *or* `Engine vibration`).
3. Keep one texture effect (`Road vibration` *or* `Simulated road texture`).
4. Turn off `Speed` / `Speed with curving` on the shaker (or keep one, low).
5. ABS: A/B between bass shaker and motors; turn it off on the belt.
6. Gear shift: A/B between belt and bass shaker.
7. Only now adjust gains. The headroom you freed usually lets lower gains feel clearer.

Rate each A/B blind if you can (someone else switches profiles) on three things, 1–5: can you read the event,
fatigue after a stint, and does it hide other effects.

## Filters on the shaker output

- **High-pass at 15–20 Hz**: below that, most transducers spend excursion without useful feel.
- **Low-pass at roughly 100–200 Hz**: above that the shaker is mostly heard, not felt.
- Check your transducer's specified range and set the filters inside it.

## Clipping: measure it, don't guess

The gain sum the audit prints is a headroom heuristic, not a measurement. To see real digital clipping:

1. Set the amplifier at your normal level.
2. Record the shaker's sound output by loopback (for example Audacity, WASAPI loopback on that device) for two laps
   with kerbs and ABS.
3. Look for samples at full scale (|x| ≥ 0.99). If there are any, lower the profile's global gain, not the amplifier.

Analog clipping in the amplifier can't be measured this way; watch its clip LED.

## Let the audit do the counting

```powershell
uvx simrig-mcp shakeit-audit
```

It reads SimHub's ShakeIt settings files (bass shakers, every motor output such as Arduino, Fanatec or Simagic, and the
SimParts belt plugin if present), checks the active profiles against the rules above and prints the findings. It never
writes anything. Through MCP (`uvx simrig-mcp shakeit`), an assistant can run the same audit and walk you through the
changes, one at a time.
