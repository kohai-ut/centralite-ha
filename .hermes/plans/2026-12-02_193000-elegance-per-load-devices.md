# Elegance: One Device per Load, and Inputs as Event and Button Entities (Design)

> **Status: proposed 2026-12-02, revised 2026-12-03 after hardware tests, software screenshots and a gap review against the v3 design. Not approved. Authorises no implementation.**
> No external review was done. Items marked *untested* have not been checked on hardware.

**Goal:** Bring the Elegance side of the integration in line with how Home Assistant models centrally wired lighting systems, the same way v3.0 did for JetStream, without changing anything for an existing install until its owner chooses.

**Architecture:** Reuse the v3 pattern: a layout flag in entry data whose absence means today's behaviour, an opt-in move from Configure with a preview, one Repairs notice, and no scheduled removal of the old layout (v3 design, D18). On the new layout each load is its own device linked to the panel, and each imported input gets an event entity and a button entity in place of its switch.

**Tech stack:** Home Assistant 2026.12 (current minimum), existing `.elg` parser and Elegance protocol class, `pytest-homeassistant`.

---

## 1. Why

Elegance today is one Home Assistant device holding every light, every named input as a switch, every scene as a switch, and Sync Clock. JetStream moved off that shape in v3.0. The owner asked whether the Elegance shape is best practice given that Elegance is centrally wired.

### 1.1 What comparable Core integrations do (read in Home Assistant 2026.12.0 source)

| Integration | Controller | Each load | Each keypad | Wall press |
|---|---|---|---|---|
| `litejet` (Centralite sibling, same protocol family) | own device | own device, via controller | own device, via controller | switch, on while held; disabled by default |
| `lutron` (RadioRA 2 / HomeWorks QS) | own device | own device, via controller | own device, via controller | event entity |
| `homeworks` (legacy, centrally wired) | none | own device | own device, defined by the user in the config flow | bus event; button entity to press from Home Assistant |
| `control4` | own device | own device, via controller | not exposed | n/a |
| `elkm1` | own device | own device, via panel | own device | bus event |

Conclusion: central wiring does not change the model. A Home Assistant device is the thing a person names and places in a room. All five give each load its own device. None mirrors what a button is programmed to do.

## 2. Established facts

### 2.1 From the manuals and the owner's `.elg`

- **There is no keypad object.** Inputs are individual contact closures wired to STAR boards, 24 per board (XL installation manual p. 9: "A four-button switch plate is counted as four inputs"). Which inputs share a wall plate is recorded only on paper and in free-text names.
- The file has one section per input, `[A1]` to `[P24]` (384), and a list of active STAR boards. Input number = (letter − A) × 24 + number; the Loads screen confirms it ("B22 (46)").
- Owner's file: 6 active boards (144 inputs), 117 with a real target or name, 30 named. 192 load slots, 63 named.
- Names exist only in the `.elg`. The panel does not store them.

### 2.2 `.elg` fields matched to the programming software (owner's screenshots, 2026-12-03)

| Software screen | `.elg` field | Confidence |
|---|---|---|
| Input: Third Party Spontaneous Output, Send Data | `SENDACTION=True` | confirmed (B22, B3) |
| Input: Switch Type Normal | `TOGGLE/CONTACT=Toggle` | confirmed |
| Input: Switch Type second option. Labelled "Contact" when the input controls a load, "Dimming Scene" when it controls a scene | `TOGGLE/CONTACT=Contact` | confirmed for scene inputs (B3); load-input Contact not seen in use |
| Input: Switch Attribute Regular / Simple | `REG/SIM` | by name |
| Input: controls Load or Scene, and which | `LOAD/SCENE`, `#` | confirmed |
| Load: Dimmer, Soft On/Off, All On/Off, Vacation, Alarm Flash, rates, Preset | same names | confirmed (loads 5, 55) |
| Load: Minimum | `AUX2` | confirmed (load 5 ticked = YES, load 55 unticked = NO) |
| Load: Load Report | `AUX3` | by elimination; YES on both loads seen |

In the owner's file all 26 "Contact" inputs control scenes, so all are Dimming Scene buttons. The owner has no door-contact inputs.

### 2.3 From hardware tests on the owner's panel (debug logs, 2026-12-03)

| Finding | Evidence |
|---|---|
| One `P` and one `R` per press, whatever the duration | Taps 0.11 to 0.22 s; holds 2.6 s, 3.1 s, 5 s, 15 s (stuck button) and 45 s |
| The panel does not classify tap versus hold | Only the time between `P` and `R` differs |
| A tap acts on release; a hold starts ramping 0.5 to 0.7 s after `P` | Load report follows `R` on taps |
| During a hold only load levels are sent, about 9 per second | 409 level reports in the 45 s hold, no gaps; Home Assistant kept up |
| Separate holds continue in the same direction; direction turns only at 0 or 99 | Holds 98→73 then 72→54; the 45 s hold swept 0↔99 every 10 s |
| No reporting cutoff for a long press, up to 45 s | `R` arrived on release |
| An input with Send Data off sends nothing | B14: only its load changed |
| **The panel echoes presses sent by Home Assistant** | `^I046` / `^J046` came back as `P0046` / `R0046` 26 to 38 ms later (two presses). JetStream does not do this |

*Untested:* a press longer than 45 s; the `^H` command (which inputs are down now), which the protocol class implements but nothing calls.

The installation manual (p. 43) describes stuck switches only as a blinking red light at power-up and a "Find Stuck Switches" software tool. No panel-side cutoff is documented.

### 2.4 What the importer does today

| Thing | Rule | Owner's file |
|---|---|---|
| Inputs | imported if named; `SENDACTION` not read | 30 switches, 8 with Send Data on |
| Loads | imported if named, or unnamed but used by a scene or input (created disabled) | 63 named + 10 disabled |
| Scenes | all listed | 25 |

So 22 of the owner's input switches can press a button but never show a wall press.

## 3. Proposed model (new layout)

| Thing | Today | Proposed |
|---|---|---|
| Panel | one device, everything on it | one device: scenes, Sync Clock, inputs, Stuck input sensor |
| Load number | not shown | diagnostic sensor "Load number" on each load device |
| Load | light entity on the panel | **own device**, linked to the panel; the light is its main entity |
| Named input | switch, on while held | **event entity** "name" (`press_start`, `press_end`) plus **button entity** "Tap name" |
| Scene | switch on the panel | unchanged |
| Sync Clock | button on the panel | unchanged |
| Old device triggers (pressed / released) | offered on the panel | **no longer offered**; ones already saved keep working |

### 3.1 Loads

- Device name = the imported load name; fallback from the translation file ("Load {id}").
- Identifier: a new marker distinct from JetStream's (`<entry_id>_elegance_load_<nnn>`). Light unique IDs do not change, so entity IDs, history and settings are kept. Only the device the entity sits on changes.
- An unnamed load that a scene or input uses is still imported disabled, on its own device named "Load 007" (owner decision). If its Load Report is off it appears in the §3.5 list.
- Each load device has a diagnostic sensor "Load number" (owner decision), the counterpart of JetStream's Device ID sensor.
- Delete on a load device's page removes that load from the integration (owner decision). Reconfigure (§4A) can bring it back. The panel device cannot be deleted this way.
- A light the user renamed displays as "device name + their name" after the move; the preview lists these, as for JetStream.

### 3.2 Inputs

- **Every named input gets both entities** (owner decision): a name in the file means the owner identified the button. Unnamed inputs stay skipped (owner decision).
- **Event types** are `press_start` and `press_end`, Home Assistant's standard types for a true press edge and release edge. Both are accepted by the Button pressed trigger. No `single_press` or long-press types: the panel does not classify and the integration must not time presses itself (§2.3).
- **Wall presses only** (owner decision). The event entity ignores the panel's echo of a press Home Assistant sent, so it behaves like JetStream. Mechanism: each `^I` sent for an input records one expected `P` and one expected `R` for that input, discarded after 2 s; a matching report inside that window is consumed and not fired. The legacy bus event and device triggers on the panel are left as they are.
- **Button entity** sends press then release, as the switch's turn-on does today.
- **Names.** The imported input name is used verbatim for the event entity, as `lutron` does. The button entity is "Tap {name}" from the translation file with the input name as a placeholder, matching JetStream's "Tap button N" (owner decision). An input entered by number with no name falls back to "Input {id}" and "Tap input {id}", also from the translation file. Carrying the imported name in both entities is this design's choice: with no keypad device, the name is the only thing that tells inputs apart.
- **An input with Send Data off has an event entity that never fires.** The integration cannot change that setting; the user turns it on in the programming software. The integration reports which inputs need it (§3.5).
- A true Contact input (the option on a load input, for door sensors) is imported as an ordinary input. Not used by the owner; untested. A door-style sensor could be added later if anyone needs it.

### 3.3 Where inputs live

On the panel device (owner decision: grouping buttons into keypad devices is not worth it). An input entity can still be given its own area in Home Assistant, separate from the panel's.

**Old device triggers.** On the new layout the panel no longer offers the integration's pressed / released device triggers (owner decision, same reasoning as v3 for JetStream units: old and new must not sit side by side on one device). A trigger already saved still attaches and fires. On the old layout nothing changes. Home Assistant adds its own "has been pressed" trigger for each Tap button; it fires on presses from Home Assistant, not at the wall, and the docs say so.

### 3.4 Numbers and what each input controls

Store `LOAD/SCENE` and `#` per imported input and show them on a read-only Configure page ("Inputs and scenes"), and in diagnostics. Each input row shows its position as the programming software shows it ("E22 (118)"), what it controls, and whether Send Data is on. The page also lists each scene with its number. Not in entity names. A snapshot of the file, resolved to current load and scene names when shown.

### 3.5 Reporting warnings (owner decision)

At import and at every Reconfigure, list on the confirmation screen:

- named inputs with Send Data off ("wall presses will not be seen"),
- imported loads with Load Report off ("level updates only at the periodic check").

The same list appears on the Inputs and scenes page and in diagnostics. No Repairs notice for these: they are settings the user may have chosen.

### 3.6 Stuck input warning (owner decision)

- An input is treated as stuck when a `P` has had no `R` for 60 seconds. A full dim sweep takes about 10 s.
- While any input is stuck: a Repairs notice naming the input, cleared automatically on release; and one "Stuck input" problem sensor on the panel device, with the input names as its state detail, for use in flows.
- Cleared on reconnect or reload as well, since a release may have been missed.
- Covers inputs with Send Data on. Covering the rest needs `^H` polling: a later item, only after `^H` is tested on hardware.
- The echo filter (§3.2) applies first, so a Home Assistant press cannot raise it.

## 4. Moving an existing install

Same shape as v3 slice 4, reusing `topology_migrate.py` where the logic is system-neutral.

- New Elegance installs start on the new layout. Existing installs are unchanged on update.
- Configure → "Move to one device per load" shows a preview: number of load devices, the input switches that will be removed and their replacements, the Home Assistant automations and scripts that use those switches or target the panel device, and the statement that Node-RED flows, dashboards and templates are not visible to it.
- The move screen takes no file. An install set up before this release has no stored Send Data, Load Report or input targets until its owner runs Reconfigure (§4A) once; until then the Inputs and scenes page says they are unknown.
- On confirm: create load devices (a light's own area passes to its device, others take the panel's area, panel labels copied once), set the flag, reload. Input switch registry rows are removed in setup when the flag is set, as for JetStream.
- One Repairs notice per old-layout Elegance entry, worded like the approved JetStream notice: old layout keeps working, no new features, removal announced later, no date.
- Going back is a backup restore. The preview says so.
- Refused while the panel device is disabled or the entry is not loaded.

**What breaks at opt-in, and only then:** anything that uses an Elegance input `switch.*` entity. Light and scene entity IDs do not change. Automations using the old device triggers on the panel keep working. The owner's flows watch loads, so none are expected to break.

## 4A. Reconfigure for Elegance (owner decision)

The entry's Reconfigure asks for the `.elg` text in a paste box, the same way JetStream's asks for the `.jts`. Offered on the new layout only; on the old layout it aborts with the existing "move first" message.

- Matching is by number (load, input, scene). Elegance has no hardware ID to follow a renumbered item, so a renumbered load is seen as one missing and one new.
- A comparison screen lists: new named loads, inputs and scenes (each can be declined); items no longer named or used in the file (kept unless ticked for removal); renamed items; loads whose dimmer setting changed; and the §3.5 reporting list.
- Applying it updates the stored names, dimmer flags, Send Data, Load Report and input targets, and adds or removes only what was accepted. Device and entity names the user set in Home Assistant are never touched; an untouched imported name follows the file.
- Stored values are saved even when the comparison finds no differences, so the first run on an older install fills them in.
- One save, one reload.

## 5. Out of scope

- Any JetStream change.
- Adding or changing Elegance items by hand in Configure (a menu like JetStream's). Reconfigure and device-page Delete cover it.
- A "Hold" button entity for Elegance. Nothing sends a hold today.
- Keypad devices.
- Multi-panel (2 to 4 MCP) support.
- Using `FAN`, `RAISE/LOWER`, `REG/SIM`, dim rates or preset level.
- Scenes as anything other than switches.
- `^H` polling.

## 6. Release

**3.1.0** (owner decision). Opt-in; nothing moves on update. Minimum Home Assistant stays 2026.12.

## 7. Slices (if approved)

Each is a PR into a `v3.1` branch, tests first.

1. Parser: `EleganceConfig` gains `send_action`, `load_report` and `input_targets`; stored at import; reporting list on the import confirmation. No entity change.
2. Layout flag for Elegance (the stored flag and its check become system-neutral) and per-load devices with the Load number sensor; lights re-link. Flag cannot yet be set.
3. Event and Tap button entities for inputs on the new layout, with the echo filter; input switches not created there and their rows removed; panel stops offering the old device triggers there.
4. Stuck input sensor and Repairs notice; timers cancelled on unload.
5. Opt-in move with preview; layout Repairs notice.
6. Reconfigure for Elegance; Delete on a load device.
7. "Inputs and scenes" page; diagnostics.
8. Docs (README no longer calls the input import experimental), changelog, upgrade guide; pre-release for hardware testing.

Files likely to change: `parsers/elg.py`, `entity.py`, `light.py`, `switch.py`, `event.py`, `button.py`, `sensor.py`, `binary_sensor.py` (new), `coordinator.py`, `config_flow.py`, `topology_migrate.py`, `__init__.py`, `device_trigger.py`, `diagnostics.py`, `translations/en.json`, new `elegance_devices.py` and `elegance_reimport.py` for pure helpers; tests alongside each.

## 8. Hardware checks for the pre-release

| # | Action | Settles |
|---|---|---|
| P1 | Press a wall button; press the same input from Home Assistant | Event fires for the first only |
| P2 | Hold a button past 60 s, release | Stuck notice and sensor appear and clear |
| P3 | After the owner turns Send Data on for more inputs and runs Reconfigure with the new file | Those inputs fire events; the reporting list shrinks |
| P5 | Delete a spare load's device, then Reconfigure | Load gone, then offered again |
| P4 | Move on the live install | Light and scene entity IDs unchanged; areas kept |

## 9. Risks

- The echo window (2 s) rests on two observed echoes of about 30 ms. A wall press of the same button within 2 s of a Home Assistant press would be swallowed. Accepted.
- A second system on the per-device pattern doubles the frozen old-layout code. Accepted under D18.
- Input names are long free text; under the panel device they display as "panel name + input name". The user can rename.
- `AUX3` = Load Report is matched by elimination, not by toggling it. A wrong match would only produce a wrong warning.

## 10. Decisions

All decided by the owner on 2026-12-03 unless marked.

| # | Decision | Outcome |
|---|---|---|
| E1 | One device per load for Elegance, opt-in, no scheduled removal of the old layout | Yes |
| E2 | Inputs on the panel device; no keypad devices | Panel only |
| E3 | How an existing install supplies the file | Reconfigure with a paste box (§4A); no file box on the move screen |
| E4 | Import unnamed inputs | No |
| E5 | Version | 3.1.0 |
| E6 | Button entity wording | "Tap {name}" |
| E7 | Every named input gets an event entity; the user turns Send Data on | Yes |
| E8 | Event entity fires for wall presses only (echo filtered) | Yes |
| E9 | Stuck input: Repairs notice plus one problem sensor, 60 s | Yes |
| E10 | List inputs and loads with reporting off at import and Reconfigure | Yes |
| E11 | Panel stops offering the old device triggers on the new layout | Yes |
| E12 | Unnamed loads get their own device, "Load 007" | Yes |
| E13 | Delete on a load device removes the load | Yes |
| E14 | Load number sensor; input and scene numbers on the lookup page | Yes |
| E15 | Approval to implement | **open** |

## 11. Sources

- Home Assistant 2026.12.0 source: `components/litejet`, `lutron`, `homeworks`, `control4`, `elkm1`; `components/event` (`ButtonEventType`); `components/button/trigger.py`.
- `docs/protocols/elegance-programming-guide.pdf` pp. 22 to 25, 42; `elegance-xl-installation-manual.pdf` pp. 9, 43; `elegance-rs232-protocol.pdf` pp. 2 to 7.
- The owner's current `.elg`, read by script; the owner's screenshots of the Inputs and Loads screens; two debug logs from the owner's panel, 2026-12-03.
- `.hermes/plans/2026-11-15_213000-v3-release-design.md` (pattern, D17, D18).
