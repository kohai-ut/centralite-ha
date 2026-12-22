# Changelog

All notable changes to this project will be documented in this file. The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [3.1.0] - 2026-12-22

Elegance changes how it appears in Home Assistant, the way JetStream did in 3.0. JetStream is unchanged. See [docs/ELEGANCE_PER_LOAD.md](docs/ELEGANCE_PER_LOAD.md).

Nothing moves on update. An existing Elegance panel keeps its single device until its owner chooses **Configure → Move to one device per load**. That move removes the Elegance input switches, so anything using them must be updated; light and scene entity IDs do not change.

### Added

- **One Home Assistant device per Elegance load.** Each load is its own device linked to the panel, named from the `.elg`, with the light as its main entity. New panels start this way; an existing one moves when its owner chooses, after a preview that lists the input switches to be removed and the Home Assistant automations and scripts that use them. A light that carries its own stored name becomes the main entity of its device, and the move asks whether the device takes that name or the one in the `.elg`, so no name is shown twice. A Repairs notice describes the new layout; the old one has no removal date.
- **Event and button entities for Elegance inputs.** On the new layout each named input has an event entity (`press_start` when the button goes down, `press_end` when it comes up, for presses at the wall only) and a "Tap …" button to press it from Home Assistant. They replace the input switches. The panel also reports presses sent to it from Home Assistant; those are recognised and kept from the event entity.
- **Reconfigure from the Elegance `.elg`.** Re-reads the file after the panel is reprogrammed, shows what is new, missing, renamed or changed, and applies only what is confirmed. New items can be declined and missing ones are kept unless ticked. Matched by number.
- **Reporting options are read from the `.elg`.** The import now keeps each input's Third Party Spontaneous Output setting and each load's Load Report setting, and lists anything that will not report, at import, at Reconfigure and under Configure → Inputs and scenes.
- **What each Elegance input controls.** Kept from the `.elg` and shown under Configure → Inputs and scenes, with each input's position as the programming software shows it (for example B22 (46)) and each scene's number.
- **Stuck input warning.** An input pressed for a minute with no release raises a Repairs notice naming it and turns on a "Stuck input" problem sensor on the panel. Both clear when it is released.
- **Load number shown on each Elegance load's device page**, as a diagnostic entity; diagnostics downloads list every load and input.
- **Delete on an Elegance load's device page** removes that load.

### Changed

- An Elegance load that is used by a scene or input but has no name is now imported enabled when its Load Report is on. Before, every such load was imported disabled. On the new layout it is a device called "Load 007" (its number).
- On the Elegance one-device-per-load layout the panel no longer offers the older "pressed" / "released" device triggers for new automations. Automations that already use them keep working.
- Reconfigure on an Elegance panel still on the single-device layout now says to move first, instead of saying it is for JetStream only.

## [3.0.0] - 2026-12-02

Version 3. JetStream changes how it appears in Home Assistant; Elegance is unchanged. See [docs/UPGRADING_TO_V3.md](docs/UPGRADING_TO_V3.md).

### Breaking

- **Requires Home Assistant 2026.12 or newer.** On an older Home Assistant, stay on v2.0.x.
- **JetStream keypad button switches are replaced when a bridge moves to the new layout** ([#41](https://github.com/kohai-ut/centralite-ha/issues/41)). An existing bridge is not changed on update: it keeps its layout and its switches until you choose **Configure → Move to one device per JetStream unit**, which shows what will change first. A notice under Settings → Repairs explains this. The old layout keeps working and gets no new features; a later major version will remove it, with notice beforehand and no date set.

### Added

- **One Home Assistant device per JetStream unit** ([#40](https://github.com/kohai-ut/centralite-ha/issues/40)). Each dimmer, switch and keypad is its own device linked to the bridge, named from the JetStream project, with its own area. Lights keep their entity IDs, names, icons and areas when a bridge moves. New installs start on this layout.
- **Event and button entities for JetStream keypad buttons** ([#41](https://github.com/kohai-ut/centralite-ha/issues/41)). "Button N" records presses at the wall (a tap is a single press; a hold is a long press start and end; a double tap is two single presses). "Tap button N" presses the button from Home Assistant. "Hold button N", off by default, holds it for two seconds.
- **Add, change and remove JetStream devices after setup** ([#42](https://github.com/kohai-ut/centralite-ha/issues/42), requested by @pgyrogear, whose patch supplied the batch format and two cases the plan had missed). From Configure: add a device, add several from a list, change a light between dimmer and on/off, or remove a device.
- **Delete on a JetStream device's own page** removes that device, the same as Configure → Remove a device.
- **Reconfigure from the JetStream project file.** Available once a bridge is on the new layout. After a system is reprogrammed, the bridge entry's Reconfigure option re-reads the `.jts` file, shows every difference and applies what you confirm. A device whose Device ID changed keeps its entities, names, area and history. Nothing is removed unless chosen. **Change a device's ID** in Configure does the same for one device. (Problem reported by @pgyrogear in [#43](https://github.com/kohai-ut/centralite-ha/issues/43).)
- **Keypad buttons: what each one controls.** The import now keeps the device or scene each keypad button acts on, which the project file records and earlier versions discarded. Configure lists it for every button, and it appears in the Remove a keypad button list and in diagnostics. Buttons are still named by number. An existing bridge gets the data the first time it is reconfigured from the project file.
- **Remove a keypad button** and **Remove a scene** from Configure (requested by @pgyrogear).
- **Device ID shown on each JetStream device page**, as a diagnostic entity, and a **Download diagnostics** file listing every stored ID and name (need reported by @pgyrogear).
- **Labels for the button device triggers.** The automation editor now shows "tapped", "pressed (JetStream: held)" and "released (JetStream: after a hold)" instead of raw words (reported by @pgyrogear).

### Changed

- A light the bridge has not reported on since a restart or reload keeps its last known state. Before, it showed off until it was next used. This mainly helps JetStream units that miss the level query.
- A JetStream unit device does not offer the old button device triggers. Its buttons are event entities, which work with Home Assistant's Button pressed, Button held and Button hold ended triggers (2026.12). The bridge device still lists every button, so existing automations are unaffected.
- Fallback entity names ("Load 001" and so on) and "Sync Clock" now come from the translation file. The text and entity IDs are unchanged.
- README: taps sent from Home Assistant do not fire JetStream button events or triggers (the README previously said they did).

### Fixed

- Replaced two Home Assistant device-registry calls that stop working in Home Assistant 2027.8.

### Development

- Tests run with Home Assistant's official `pytest-homeassistant` plugin, against the current Home Assistant release.

## [2.0.2] - 2026-11-15

### Added

- **JetStream light levels are now read after startup and reconnect** ([#35](https://github.com/kohai-ut/centralite-ha/issues/35), suggested and first tested by @pgyrogear). JetStream has no bulk-state command, so Home Assistant used to show a light as off after a restart until someone operated it. The integration now asks each configured load for its level with `^F` and applies the replies through the normal push-event path, so on/off state and brightness are both corrected.
  - It runs as a background task: Home Assistant startup and bridge reconnect never wait for it, and entities are available immediately.
  - Each query waits up to 2 seconds. A device that doesn't answer (for example a keypad that controls no load) is skipped and re-asked once at the end. If the first 5 queries all go unanswered the refresh stops, and a whole refresh is capped at 5 minutes.
  - One summary line is logged at info level; per-device misses are debug only.
  - Elegance is unchanged (it already reads every load at once with `^G`).

### Changed

- **JetStream `.jts` import now reports duplicate Device IDs instead of silently dropping a device.** When two usable devices in the file share a Device ID, setup still completes and one is imported (a named device before an unnamed one, otherwise the first in the file; previously the last one won with no message). A notice under Settings → Repairs lists each duplicated ID and both device names. Existing installs are not affected; this only applies when a `.jts` is imported.

## [2.0.1] - 2026-05-26

### Changed

- **New brand icon.** Replaced the integration icon with a bolder, higher-contrast mark (white sunburst on CentraLite orange) that stays legible at the small size Home Assistant renders it in the integrations list.

## [2.0.0] - 2026-05-26

First stable release of the v2 rewrite. Consolidates the `2.0.0a1`–`a3` alpha series, with the full v1→v2 migration path validated end-to-end against real Elegance and JetStream hardware. The fixes below were hardened by a live upgrade test; anyone still on a pre-release alpha should restore their pre-upgrade backup and re-migrate on `2.0.0`.

### Fixed

- **v1→v2 JetStream migration now adopts entities instead of orphaning them.** The v1 JetStream integration ran under its own platform (`centralite-jetstream`), while v2 is `centralite`. Because the entity registry keys on (domain, **platform**, unique_id), renaming only the unique_id left every JetStream light/switch as a stranded, unavailable entity while v2 created fresh duplicates (confirmed on a real upgrade). The migration now moves the platform too (`async_update_entity_platform`), so JetStream entities keep their `entity_id`, history, and customizations — matching how Elegance already behaved (its v1 platform was already `centralite`).
- **Elegance keypad switch-index formula corrected.** The `.elg` `[letter][number]` → global switch index used `(number-1)*16 + (letter-'A') + 1`, which produced wrong indices (the input layout is tabs × 24 buttons, not 16). It's now `(letter-'A')*24 + number`, confirmed against a real install (B20→44, B22→46, D3→75, E4→100, E10→106, E11→107). This also means a v1→v2 migration now lines up: the imported switch indices match the v1 `SW0xx` entities, so they're adopted instead of orphaned.
- **v1 scene migration no longer leaves orphaned `scene.*` entities.** A v1 scene is a `scene.*` entity, but a v2 scene is a `switch.*` entity (different domain). The migration previously *renamed* the old scene rows' unique_ids, which the entity registry (keyed on domain + platform + unique_id) could never let the v2 switch adopt — so every scene became a stranded, unavailable `scene.*` entity. The migration now **deletes** the old scene entities (both `*ON` and `*OFF`); v2 creates the scene-switch fresh. (The bug slipped through because the migration test created the scene orphan in the `switch` domain instead of the real-world `scene` domain.)

## [2.0.0a2] - 2026-05-25

This alpha rolls up all the post-`2.0.0a1` work: the protocol/hardware fixes,
`.elg`/`.jts` import improvements, device triggers, auto-reconnect, the clock
features, and debug logging — plus the **critical `serialx` dependency fix**
without which the integration cannot load on current Home Assistant cores.

### Added

- **Debug visibility into the serial link.** With debug logging on, the reader now logs every inbound line (`rx: ...`) — including spontaneous push events that parse cleanly, which previously produced no log output at all — and the coordinator logs the decoded form of each event (`switch event: idx=… button=… action=…`, `load event: …`, `scene event: …`). Together with the existing `send:`/`recv:` command logs, this makes hardware testing observable: you can watch exactly what the bridge emits when you press a physical keypad and confirm the reported index, which is especially useful for verifying the experimental Elegance switch mapping. See the README "Watching the logs" section for how to enable it.
- **Optional automatic clock sync on connect (Elegance).** A new options toggle, *Sync bridge clock on connect*, sets the bridge's real-time clock to Home Assistant's local time after every successful connection — at startup and after an auto-reconnect. Because it runs only once the serial link is up, it sidesteps the boot-time race an `homeassistant.start` automation would face. Off by default; Elegance-only (the option isn't shown for JetStream). For occasional drift correction the **Sync Clock** button (below) on a monthly automation also works.
- **"Sync Clock" button for Elegance bridges.** A config-category button entity writes Home Assistant's current local time to the bridge's real-time clock (`^L`), keeping the panel's time-of-day schedules aligned with HA. Automate the press (e.g. nightly) to correct clock drift without a trip to the panel. Created only for systems with a settable clock — JetStream has no clock command, so no button appears there (new `supports_clock` capability flag).
- **JetStream `.jts` import now creates button switch entities.** Each device's `<buttonList>` is parsed for configured buttons (any tap/press-hold/double-tap with a non-zero action); button IDs 0-2 map to the protocol's buttons 1-3. These become `CentraliteJetStreamButtonSwitch` entities named `<device> Button N`. (Physical presses already drive device triggers; this adds the HA-controllable button switches.)
- **Automatic reconnect after a serial drop.** A transient disconnect (USB hiccup, bridge power-cycle) previously left every entity unavailable until a manual reload. The coordinator now retries the connection on an exponential backoff (5s → capped at 300s), re-primes state, re-arms the safety poll, and restores availability — and stops cleanly on unload. The safety poll is also cancelled while disconnected (no error spam).
- **Device triggers for physical keypad buttons.** Button activity (JetStream `ACT` tap/press/release; Elegance `P`/`R` press/release) now fires a `centralite_event` bus event, and `device_trigger.py` exposes these as Home Assistant device triggers — automations can run on a physical wall-switch press. Triggers enumerate from the configured buttons (JetStream) / switches (Elegance); the raw event is available for any button.
- **Elegance keypad switch import.** Named keypad buttons in the `.elg` are imported as switch entities with their labels, using the global switch-index mapping `idx = (letter-'A')*24 + number` (input tab A-P × 24 buttons). Switch *state* requires the bridge to be programmed to emit press/release events; press-via-HA works regardless.
- **JetStream `^N` device-name discovery scan.** For JetStream setups without a `.jts`, an optional setup-time scan probes the bridge with `^N` across the device range and imports the names of every device that responds. Uses a short per-probe timeout (unconfigured slots are silent and time out), runs once during config (never on boot), and surfaces a clear error if the bridge can't be reached.
- **JetStream `.jts` config import.** Paste a JetStream Designer `.jts` (XML) export in the config flow to bulk-import devices (as lights, with names and dimmer/on-off type) and scenes — the JetStream equivalent of `.elg` import. Only devices set to report third-party output are imported (others can't be observed over RS-232); physical keypad buttons are not imported as entities yet. Format is auto-detected from the pasted text.
- **Phantom-load filtering on `.elg` import.** A `.elg` lists all 192 load slots, most of which are unused defaults. Only loads that are named, or referenced by a scene or an active keypad button, are created; the rest are skipped. Referenced-but-unnamed loads are created disabled-by-default so they can be enabled in the UI without re-importing. Hand-entered load IDs are always created enabled. (One real config dropped from 192 entities to 73.)
- **Load-type-aware light entities.** The `.elg` parser now reads each load's `DIMMER=Y/N` flag; loads flagged non-dimmable are exposed as on/off lights (`ColorMode.ONOFF`) instead of dimmers with a non-functional brightness slider. (In a typical install most loads are on/off relays.) Manual-ID setups, with no `.elg`, still default to dimmable.
- **"Which integration should I use?" README section** comparing this integration with the built-in Home Assistant LiteJet integration, so LiteJet owners are pointed to the built-in one and Elegance/JetStream owners know to use this.

### Fixed

- **`serialx` requirement no longer hard-pins `==1.8.0`.** Current Home Assistant cores bundle `serialx==1.7.3`, and a hard `==1.8.0` pin made the dependency unsolvable on those installs — the requirements step failed and the config flow returned a 500 ("Config flow could not be loaded"). Relaxed to `serialx>=1.7.3`; the integration only uses `open_serial_connection`, which is unchanged across those versions.
- **Device triggers now enumerate for every device's buttons.** They previously listed only from the configured button list, which a `.jts` import never populates — so JetStream users got zero triggers and buttons 2/3 were unreachable. Now each known device offers buttons 1-3 (the protocol's range), so any physical press is trigger-able.
- **Mid-scan disconnect during the `^N` scan surfaces as `scan_failed`** instead of escaping the config flow as an unhandled error; the scan's open-failure path also cleans up a partial connection.
- **Bridge device id is looked up fresh per button event** rather than cached, so a deleted-and-recreated device can't leave triggers pointing at a dead id.
- **Config import routes by selected system type**, not by sniffing the pasted text. Fixes a BOM-prefixed `.jts` being misrouted to the Elegance parser and the wrong parser running when the paste didn't match the chosen system.
- **JetStream `^N` discovery scan hardened**: aborts with a clear error if the link drops mid-scan (was silently returning a partial device list), bounds the `connect()` open with a 10s timeout, and scans the documented 001-096 device range (≈30s) instead of 001-199.
- **Elegance keypad import tolerates stray sections**: a keypad button number outside 1-24 is skipped instead of producing an out-of-range switch index that aborted the entire import.
- **`.jts` parser rejects implausibly large input** before handing it to the XML parser (guards against an accidental huge paste / entity expansion).

- **JetStream CRLF line framing.** JetStream terminates every line with `CR`+`LF`, but the reader split on `CR` only, leaving the `LF` to become the first byte of the next line — which then failed length/prefix dispatch, so every spontaneous `DEV`/`ACT`/`SCN` event after the first was mis-parsed on real hardware. The reader now skips `LF`. (Elegance uses `CR` only and is unaffected.)
- **JetStream `^N` device-name parsing.** The reply format (confirmed on hardware) is `NAM` + the 3-digit device number + the name, e.g. `NAM002GAME RM E-1-E GAME CANS`. The parser stripped only `NAM`, so it returned the device number glued to the name (`002GAME RM…`). It now strips the index too and matches the specific device so an unrelated `NAM` can't fulfill the request.

- **Integration now declares its `serialx` dependency.** `manifest.json` had an empty `requirements`, so a HACS install would fail on first connect because Home Assistant never installed `serialx` (it is not a HA core dependency).
- **Options flow no longer crashes on open.** It assigned the now read-only `OptionsFlow.config_entry`, which raises on HA 2024.11+. Reworked to the current pattern where `self.config_entry` is framework-provided.
- **JetStream is correctly treated as push-only.** JetStream has no bulk-state command (`^G`/`^H` do not exist in its protocol); the old code sent them and timed out on every initial query and safety poll, logging a traceback every interval. Added a `supports_bulk_query` capability flag; the coordinator now skips priming and the safety poll for JetStream and relies on spontaneous `DEV`/`ACT`/`SCN` output.
- **`light.turn_on` with low brightness no longer turns the light off.** Brightness 1-2 rounded down to level 0 (= OFF); now floored to level 1.
- **Serial reader death surfaces as unavailable.** When the link drops, entities now go unavailable (and any in-flight command fails fast) instead of showing stale state forever.
- **v1 migration is scoped per system.** An Elegance entry no longer adopts JetStream v1 orphans (and vice versa) in a mixed install.
- **eLite removed from the config flow.** It had no setup path and produced an entry that could never load.
- **Config-flow import validation.** Out-of-range device IDs are rejected with a clear error; pasting unrecognized text (e.g. a `.jts` file, which is not supported yet) now errors instead of silently importing nothing.

### Removed

- **Dead "Append CR" option.** The integration cannot set the Elegance Customer Option bit over RS-232 (CR framing is a hard requirement, set in the Programming Software), so the toggle did nothing.

### Changed

- CI now runs `ruff` and the full `pytest` suite (previously only hassfest + HACS validation).
- Test suite expanded to cover the coordinator, config/options flow, entities, full registry migration, and setup/unload via `pytest-homeassistant-custom-component`, plus regression tests for each fix above.

## [2.0.0a1] - 2026-05-24

First alpha release of the v2 greenfield rewrite. Unifies the v1 Elegance and JetStream integrations into one HACS-compatible package.

### Added

- **Async protocol layer** with separate Elegance and JetStream implementations behind a common `CentraliteProtocol` ABC. Built on [`serialx`](https://github.com/home-assistant-libs/serialx). Single asyncio reader task with shape-based dispatch and request/response correlation via Futures.
- **DataUpdateCoordinator** (push-primary, no `update_interval`) with optional safety-net `^G` poll for loads not programmed for spontaneous output.
- **Config flow** with system type, serial port, and baud rate. Two-step setup with optional `.elg`/`.jts` bulk-import OR comma-separated device IDs.
- **Options flow** for safety-net poll interval and Elegance Customer Option bit #6 (append CR).
- **Entities**: `CentraliteLight`, `CentraliteEleganceButtonSwitch`, `CentraliteJetStreamButtonSwitch`, `CentraliteSceneSwitch`. Shared `DeviceInfo` per entry; `has_entity_name = True` for auto-composing display names.
- **Scene-as-switch** — single stateful switch per Centralite scene. JetStream uses real `SCN` push state; Elegance uses commanded state (documented limitation).
- **`.elg` parser** with tolerant INI-style parsing. Tested against a real 192-load, 22-scene config.
- **One-time v1 -> v2 migration** of entity-registry unique_ids. Renames v1 entries (`elegance.L001`, `jetstream.JSSW04401`, etc.) to the new index-based scheme. Removes obsolete `scene*OFF` entries. Preserves all user customizations. Surfaces a Repairs issue listing the changes so users can update automations.
- **HACS metadata** (`hacs.json`), GitHub Actions for hassfest + HACS validation, MIT license, comprehensive README, issue templates.
- **Corporate PDFs** preserved in `docs/protocols/` — Elegance and JetStream protocol guides, programming manuals.
- **Test suite** with 113 unit tests covering bit-layout decoders, both protocol implementations (against a fake serial transport), .elg parsing against real-world quirks, and migration classifier idempotency. All tests run as standalone scripts without pytest installed (also pytest-compatible).

### Migration from v1

This is a fresh repository. Users of the v1 integrations should:

1. Install v2 via HACS as a custom repository.
2. Add a Centralite integration via the UI.
3. On first load, v2 detects v1 entities and migrates them in place.
4. Check **Settings → Repairs** for the migration log.
5. Update any automations referencing the old entity IDs (HA does not auto-rewrite YAML).

The v1 repositories are archived at `v1.0.1`:
- [centralite_elegance @ v1.0.1](https://github.com/kohai-ut/centralite_elegance/releases/tag/v1.0.1)
- [centralite_jetstream @ v1.0.1](https://github.com/kohai-ut/centralite_jetstream/releases/tag/v1.0.1)
