# Elegance: One Device per Load, and Inputs as Event and Button Entities (Design)

> **Status: proposed 2026-12-02. Not approved. Authorises no implementation.**
> No external review was done. Sections marked *unverified* have not been checked on hardware.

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

### 1.2 What the Elegance system and its file actually contain

Checked against the owner's current `.elg` (by script, counts only) and the manuals in `docs/protocols/`.

- **There is no keypad object.** Inputs are individual contact closures wired to STAR boards, 24 inputs per board. The XL installation manual (p. 9): "Each individual keypad button is considered a STAR input... A four-button switch plate is counted as four inputs." Which inputs share a wall plate is recorded only on paper (the manual's "Keypad Assignment Sheets") and, by the installer's habit, in free-text input names.
- The file has one section per input, `[A1]` to `[P24]` (384), and a list of active STAR boards. In the owner's file 6 boards are active (144 wired inputs) and 30 inputs are named.
- Each input section carries: `NAME`, `LOAD/SCENE` plus `#` (what it controls), `TOGGLE/CONTACT`, `RAISE/LOWER`, `SENDACTION` and others. The importer reads only `NAME`.
- **`SENDACTION`** is the "Third Party Spontaneous Output" option (programming guide p. 24): the panel announces that input's press and release on RS-232 only when it is set. In the owner's file it is set on 8 of 144 inputs.
- Loads: 192 slots, 63 named in the owner's file. Load keys include `DIMMER`, `FAN` and others; the importer reads `NAME` and `DIMMER`.

Consequences:

1. A per-keypad device cannot be imported. It can only come from the user (as `homeworks` does) or not exist.
2. An input without `SENDACTION` can be pressed from Home Assistant but never reports a wall press. An event entity for it would never fire.
3. The file states what each input controls as documented fields (a load number or scene number), not as inferred action codes. This is the same data v3 began keeping for JetStream.

## 2. Proposed model (new layout)

| Thing | Today | Proposed |
|---|---|---|
| Panel | one device, everything on it | one device: scenes, Sync Clock, and inputs not placed on a keypad |
| Load | light entity on the panel | **own device**, linked to the panel; the light is its main entity (no name of its own) |
| Input that reports presses (`SENDACTION` set) | switch, on while held | **event entity** "name" with `press_start` / `press_end`, plus **button entity** "Press name" |
| Input that does not report | switch that never changes | **button entity** only |
| Scene | switch on the panel | unchanged |
| Sync Clock | button on the panel | unchanged |
| Old device triggers (pressed / released) | on the panel | stay on the panel only |

### 2.1 Loads

- Device name = the imported load name; fallback from the translation file ("Load {id}").
- Identifier: a new marker distinct from JetStream's (`<entry_id>_elegance_load_<nnn>`). Light unique IDs do not change, so entity IDs, history and settings are kept. Only the device the entity sits on changes.
- A load imported as disabled (referenced but unnamed) keeps its disabled entity; its device then shows no enabled entities. Acceptable, same as JetStream.

### 2.2 Inputs

- **Event types.** Elegance reports a true press edge and a true release edge (`P`, `R`). Home Assistant 2026.12 has standard types for exactly that: `press_start` and `press_end`, both accepted by the Button pressed trigger. No `single_press` and no long-press types: the panel does not classify, and the integration must not time presses itself. *Unverified on hardware: that every press yields exactly one `P` and one `R`.*
- **Button entity** sends press then release, as the switch's turn-on does today (`press_switch(..., auto_release=True)`).
- **Names.** An imported input name is the installer's label for that control, so it is used verbatim for the event entity, as `lutron` does. The button entity needs a different name on the same device: "Press {name}" from the translation file. Wording is this design's choice and is effectively permanent once shipped.
- **Which inputs are imported** stays as today: named inputs only. Whether to also import unnamed inputs that have `SENDACTION` set is decision E4.
- **`SENDACTION` is stored at import.** An install set up before this change has no stored flag; see §4.

### 2.3 Where inputs live (decision E2)

| Option | What the user sees | Cost |
|---|---|---|
| A. On the panel device | One panel page listing all inputs | Nothing to build; inputs cannot have their own area |
| B. User-defined keypads | Configure → "Keypads": name a keypad, tick its inputs; that keypad becomes a device with its own area. Unplaced inputs stay on the panel | A Configure step, stored keypad list, device create/remove; matches `homeworks` |
| C. One device per input | A device per button | Wrong model: a button is not a product |

Recommendation: ship A in the first release and build B as an optional step in the same release only if the owner wants keypads as devices. A alone is a correct model; B is a convenience.

### 2.4 What each input controls

Store `LOAD/SCENE` and `#` per imported input at import and show them on a read-only Configure page ("Inputs: what each one controls"), in diagnostics, and nowhere in entity names. Same rules as the JetStream page: resolved to the current load or scene name when shown; a snapshot of the file.

## 3. Moving an existing install

Same shape as v3 slice 4, reusing `topology_migrate.py` where the logic is system-neutral.

- New Elegance installs start on the new layout. Existing installs are unchanged on update.
- Configure → "Move to one device per load" shows a preview: number of load devices, the input switches that will be removed, their replacements, the Home Assistant automations and scripts that use those switches or target the panel device, and the statement that Node-RED flows, dashboards and templates are not visible to it.
- On confirm: create load devices (a light's own area passes to its device, others take the panel's area, panel labels copied once), set the flag, reload. Input switch registry rows are removed in setup when the flag is set, as for JetStream.
- One Repairs notice per old-layout Elegance entry, worded like the approved JetStream notice: old layout keeps working, no new features, removal announced later, no date.
- Going back is a backup restore. The preview says so.
- Refused while the panel device is disabled or the entry is not loaded.

**What breaks at opt-in, and only then:** automations, scripts, dashboards and Node-RED flows that use an Elegance input `switch.*` entity. Light and scene entity IDs do not change. Automations using the old device triggers on the panel keep working.

## 4. Existing installs have no stored `SENDACTION` or targets

Three ways to get them; decision E3.

| Option | Effect |
|---|---|
| A. Ask for the `.elg` again on the move screen | One paste; the move knows which inputs report. Optional field: if left empty, every imported input gets both entities |
| B. Elegance Reconfigure (re-read the `.elg`) as its own feature | Larger: comparison screen, renamed/new/missing loads and inputs. No hardware ID exists to follow a renumbered load, so it matches by number only |
| C. Do without | Every imported input gets an event entity; some never fire |

Recommendation: A now. B is worth having but is a separate design.

## 5. Out of scope

- Any JetStream change.
- Elegance add/change/remove after setup and a full Elegance Reconfigure (candidates for a later design).
- Multi-panel (2 to 4 MCP) support.
- Using `FAN`, `RAISE/LOWER` or `TOGGLE/CONTACT`. Their meaning for Home Assistant is not established; see H-E4.
- Scenes as anything other than switches.

## 6. Release

The change is opt-in and nothing moves on update, so by the v3 precedent it could ship as **3.1.0**. The opt-in itself removes switches, which v3 treated as major-release material; that argues for **4.0.0**. Decision E5.

## 7. Slices (if approved)

Each is a PR into a `v3.1` (or `v4`) branch, tests first.

1. Parser: `EleganceConfig` gains `send_action` and `input_targets`; stored at import. No behaviour change.
2. Layout flag for Elegance and per-load devices; lights re-link. Flag cannot yet be set.
3. Event and button entities for inputs on the new layout; input switches not created there and their rows removed.
4. Opt-in move with preview, optional `.elg` field, Repairs notice.
5. "Inputs: what each one controls" page; diagnostics.
6. (Only if E2 = B) user-defined keypads.
7. Docs, changelog, upgrade guide; pre-release for hardware testing.

Files likely to change: `parsers/elg.py`, `entity.py`, `light.py`, `switch.py`, `event.py`, `button.py`, `config_flow.py`, `topology_migrate.py`, `__init__.py`, `device_trigger.py`, `diagnostics.py`, `translations/en.json`, a new `elegance_devices.py` for the pure helpers; tests alongside each.

## 8. Hardware checks needed before coding the input entities

| # | Action on the owner's panel | Records | Settles |
|---|---|---|---|
| H-E1 | Tap, then hold, one input that has `SENDACTION` set, with debug logging | The `P`/`R` lines and their timing | One `P` and one `R` per press; `press_start`/`press_end` mapping |
| H-E2 | Press an input without `SENDACTION` | Whether anything is reported | That such inputs need no event entity |
| H-E3 | Press an input from Home Assistant | Whether the panel reports `P`/`R` for it | Whether the event entity also fires for presses sent from Home Assistant (it does not on JetStream) |
| H-E4 | In the programming software, look at one input set to Contact and one to Toggle | What the option is labelled and does | Whether `TOGGLE/CONTACT` matters to the model (a door contact would be a binary sensor) |

## 9. Risks

- Few Elegance users are known besides the owner; the opt-in limits exposure.
- A second system on the per-device pattern doubles the old-layout code kept frozen. Accepted under D18.
- Input names are long free text in real files; as entity names under a panel device they display as "panel name + input name". Acceptable; the user can rename.
- If H-E1 shows presses are not reported as clean pairs, the event mapping in §2.2 must be revisited before slice 3.

## 10. Decisions for the owner

| # | Decision | Recommendation | Owner |
|---|---|---|---|
| E1 | Adopt one device per load for Elegance, opt-in, no scheduled removal of the old layout | Yes | open |
| E2 | Inputs on the panel (A), or also user-defined keypad devices (B) | A; B only if wanted | open |
| E3 | How existing installs supply `SENDACTION`: optional `.elg` paste on the move screen (A) | A | open |
| E4 | Also import unnamed inputs that have `SENDACTION` set | No; named only, as today | open |
| E5 | Version: 3.1.0 or 4.0.0 | 3.1.0 | open |
| E6 | Button entity wording "Press {name}" | As stated | open |

## 11. Sources

- Home Assistant 2026.12.0 source: `components/litejet`, `lutron`, `homeworks`, `control4`, `elkm1`; `components/event` (`ButtonEventType`); `components/button/trigger.py` (accepted event types).
- `docs/protocols/elegance-programming-guide.pdf` pp. 4, 22 to 24; `elegance-xl-installation-manual.pdf` pp. 7 to 9, 53; `elegance-rs232-protocol.pdf`.
- The owner's current `.elg`, read by script for section shapes and counts.
- `.hermes/plans/2026-11-15_213000-v3-release-design.md` (pattern, D17, D18).
