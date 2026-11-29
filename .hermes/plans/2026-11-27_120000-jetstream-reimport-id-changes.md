# JetStream re-import and changed Device IDs: design

**Status: approved by the owner 2026-11-27 and built for v3.0** (PR #70 into `v3`, first shipped in `v3.0.0a3`). Owner decisions: devices missing from the file default to keep (Q3); ship in v3.0 (Q4).

Differences from this document as built: pairing a replaced unit by hand (§4.3) is done with Configure → Change a device's ID, not on the comparison screen; buttons that are no longer in the file are kept, not dropped. Removing a button or scene, the Device ID sensor and diagnostics were built separately (PR #68).

Originally: proposal for the owner's review.
No external review was done. Not checked on hardware.

**Goal:** when a JetStream system is reprogrammed, let the user bring Home Assistant back in line from the project file, keeping each device's entities, names, areas and history, including a device whose Device ID changed.

**Approach:** a standard Home Assistant *reconfigure* step that re-reads the `.jts` file, compares it with what is stored, shows the differences, and applies only what the user confirms. Devices are recognised across an ID change by the factory MAC address in the project file.

---

## 1. The problem

Reported on #42 and #43. A user's JetStream programming changed: two loads moved to different Device IDs, and a keypad was given a new ID because it shared one with a dimmer. Home Assistant kept the old numbers, so those lights showed the wrong state, and the only fix was editing storage files by hand.

v3 already lets a user remove a device and add it again under the new ID. Entity IDs come back, but the device's name, area and the entities' own settings do not. For one device that is tolerable; after a reprogramming it is the wrong tool.

## 2. What is known

| Fact | Source |
|---|---|
| A Device ID is the unit's address on the RS-232 protocol, and is the only number Designer shows | Bridge manual; Designer screen, 2026-11-21 |
| A user cannot edit a Device ID in Designer | Owner's check, 2026-11-21 |
| Device IDs can still change, and two devices can end up sharing one | Contributor's report; his file has two devices with ID 5 |
| Each device record carries `EmberID` (64-bit factory MAC) and `MakoID` (16-bit network address) | Owner's `.jts` |
| `EmberID` was identical for all 28 devices across two saves six months apart, while row order changed | Comparison of the owner's two files |
| The number inside button and scene records is the row in that file, rebuilt on every save. It is not an address | Same comparison |
| The integration stores only Device IDs, button pairs, scene IDs and names. It does not read `EmberID` | `parsers/jts.py`, `config_flow.py` on `v3` |
| Entity and unit-device identity is built from the Device ID (`{entry}_load_065`, `…_jetstream_device_065`) | `light.py`, `jetstream_devices.py` on `v3` |

Not known: how a Device ID comes to change (a replaced unit, a re-capture, a rebuilt network), and whether `EmberID` survives each of those. A replaced unit will have a new MAC; that case is covered in §4.3.

## 3. What Home Assistant offers for this

Checked against the contributor docs and the installed source (2026.10.4).

| Need | Standard mechanism | Used by |
|---|---|---|
| Change what was entered at setup without removing the entry | `async_step_reconfigure` in the config flow, reached from the entry's menu ("Reconfigure"). The docs' stated purpose: keep entities, history and automations | 207 Core integrations |
| Give an entity a new unique ID while keeping its registry row | `entity_registry.async_update_entity(entity_id, new_unique_id=…)` | Core's own migration helpers |
| Give a device new identifiers while keeping its row | `device_registry.async_update_device(device_id, new_identifiers=…)` | Core |
| Let a maintainer see stored configuration | `diagnostics.py` (built in v3, PR #68) | 351 Core integrations |

So nothing here needs a custom mechanism. The integration has no reconfigure step today.

Considered and not proposed: registering the MAC on each unit device as a registry *connection* (`CONNECTION_ZIGBEE`). Home Assistant would then match the device by MAC by itself, but connections are also how devices from different integrations are tied together, and JetStream units are not on a Zigbee network Home Assistant can see. Storing the MAC in the entry's own data is enough and has no side effects.

## 4. Proposed design

### 4.1 Store the MAC

- `parse_jts` also returns `{device_id: ember_id}`.
- A new entry stores it as `unit_macs` in entry data, keyed by Device ID.
- Existing entries have none. They gain it the first time they re-import; until then matching falls back to Device ID alone, which is today's behaviour.
- Devices added by hand (Add a device) have no MAC. They are matched by Device ID only.

### 4.2 Reconfigure: re-import the project file

Entry menu → **Reconfigure** → paste or upload the `.jts`, as at setup. Then one comparison screen, nothing saved yet:

| Section | Meaning | Default |
|---|---|---|
| **Moved** | Same MAC, different Device ID. "Driveway Flood: 8 → 6" | Apply |
| **New** | In the file, not in Home Assistant | Add |
| **Not in the file** | In Home Assistant, not in the file | **Keep.** Listed, with a tick box each to remove |
| **Renamed** | Same device, different name in the file | Keep Home Assistant's name; tick to take the file's |
| **Type changed** | Dimmer ↔ on/off, buttons added or dropped | Apply |
| **Unchanged** | Count only | |

Rules:

- Nothing is removed unless ticked. A device missing from the file may have been added by hand, or the file may be old.
- A duplicate Device ID in the file is reported as today (Repairs notice), and those records are never auto-matched as "moved".
- The same confirmation text as the other removal screens, including the Node-RED caveat.
- Elegance: out of scope. Its `.elg` has no per-device hardware ID.

### 4.3 Applying a move

For a device going from ID *a* to ID *b*:

1. Refuse if *b* is occupied by a device that is not itself moving away. Two devices swapping IDs is handled by doing all moves in one pass through temporary values.
2. Update stored lists: load IDs, button pairs, disabled and on/off lists, names, `unit_macs`.
3. Re-key each entity's unique ID (`…_load_00a` → `…_load_00b`, and the event, button and Device ID sensor likewise). The registry row, entity ID, user name, area and history stay.
4. Re-key the unit device's identifier the same way. Its name, area and labels stay.
5. Save once; the entry reloads once.

A **replaced unit** (new MAC, same or different ID) cannot be recognised. It shows as one device under "Not in the file" and one under "New". The screen offers, per such pair that the user selects, "this replaces that", which applies the same move by hand. No guessing by name.

### 4.4 Change a Device ID by hand

The same move, for users without a current file: Configure → **Change a device's ID**, pick the device, enter the new ID. It reuses 4.3 and costs little once that exists.

## 5. What this replaces

- No "status ID" setting. The reported mismatch was stale configuration, and this corrects the configuration.
- Remove-then-add stays available but is no longer the answer to a reprogramming.

## 6. Open questions

| # | Question | Who |
|---|---|---|
| Q1 | Does a JetStream unit keep its `EmberID` through whatever changes a Device ID? One system, one comparison so far | Contributor's old and new files; owner if a unit is ever re-captured |
| Q2 | What made the contributor's bridge answer a command sent to 008 as device 6? Unexplained, and outside this design | Contributor |
| Q3 | Should "Not in the file" default to keep (proposed) or remove? | Owner |
| Q4 | v3.0 or a later 3.x? Proposed: 3.1. It changes no existing entity and is not breaking, so it does not need to ride with v3.0 | Owner |
| Q5 | The entry menu item is labelled "Reconfigure" by Home Assistant; the first screen should say it re-reads the project file and changes nothing until confirmed | Wording, at build time |

## 7. Tests to write (when implementing)

- Parser returns MACs; a record without one is tolerated.
- Comparison is a pure function: moved, new, missing, renamed, type-changed, swap, duplicate ID, hand-added device, entry with no stored MACs.
- Move keeps registry row IDs, entity IDs, user names, areas and disabled flags for every entity of the unit, and the device row.
- Occupied target ID is refused; a two-way swap succeeds.
- Nothing is removed without a tick; cancelling changes nothing.
- One reload per apply.

## 8. Rough size

Parser and storage: small. Comparison function and its tests: medium. Move (registry re-keying, swap handling): medium, and the part that most needs care. Reconfigure screens and translations: medium. Roughly the size of the v3 opt-in slice (#60).
