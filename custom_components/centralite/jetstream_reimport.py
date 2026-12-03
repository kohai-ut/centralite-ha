"""Bring a JetStream entry back in line with a re-read project file.

Pure functions, no Home Assistant imports. A JetStream system can be
reprogrammed so that a unit's Device ID (its RS-232 address) changes. The
project file carries each unit's factory MAC (``EmberID``), which does not
change when the file is saved again, so a unit can be followed from its old
ID to its new one and keep its entities.

``compare`` describes the differences and changes nothing. ``apply_comparison``
returns new entry data and options. Nothing is removed unless asked for.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from .const import (
    CONF_BUTTON_IDS,
    CONF_DISABLED_LOADS,
    CONF_LOAD_IDS,
    CONF_SCENE_IDS,
    OPT_LOAD_NAMES,
    OPT_NONDIMMABLE_LOADS,
    OPT_SCENE_NAMES,
    OPT_SWITCH_NAMES,
)
from .jetstream_buttons import merge_targets, rekey_targets
from .jetstream_devices import (
    CONF_BUTTON_TARGETS,
    MAX_DEVICE_ID,
    DeviceEditError,
    remove_scene,
    remove_unit,
    unit_addresses,
)

if TYPE_CHECKING:
    from .parsers.jts import JtsConfig

# Entry data: {"<device id>": "<factory MAC>"} for units that came from a
# project file. Units added by hand have no entry here.
CONF_UNIT_MACS: Final = "unit_macs"


@dataclass(frozen=True)
class Comparison:
    """How a project file differs from what an entry has stored."""

    # (old id, new id): same MAC, different Device ID.
    moved: tuple[tuple[int, int], ...] = ()
    # Moves whose new ID is still held by a stored unit the file no longer
    # has. They can only be applied if that unit is removed.
    blocked: tuple[tuple[int, int], ...] = ()
    new_units: tuple[int, ...] = ()
    missing_units: tuple[int, ...] = ()
    # (id in the file, stored name, name in the file)
    renamed: tuple[tuple[int, str, str], ...] = ()
    # ids (in the file) whose dimmer / on-off setting differs
    type_changed: tuple[int, ...] = ()
    # (id in the file, button) present in the file, not stored
    new_buttons: tuple[tuple[int, int], ...] = ()
    new_scenes: tuple[int, ...] = ()
    missing_scenes: tuple[int, ...] = ()
    unchanged: int = 0

    @property
    def has_changes(self) -> bool:
        return any(
            (
                self.moved,
                self.new_units,
                self.missing_units,
                self.renamed,
                self.type_changed,
                self.new_buttons,
                self.new_scenes,
                self.missing_scenes,
            )
        )


def _stored_macs(data: Mapping[str, Any]) -> dict[int, str]:
    macs: dict[int, str] = {}
    for key, value in (data.get(CONF_UNIT_MACS) or {}).items():
        try:
            macs[int(key)] = str(value)
        except (TypeError, ValueError):
            continue
    return macs


def _pairs(data: Mapping[str, Any]) -> set[tuple[int, int]]:
    return {
        (pair[0], pair[1])
        for pair in data.get(CONF_BUTTON_IDS, [])
        if isinstance(pair, (list, tuple))
        and len(pair) == 2
        and all(isinstance(part, int) for part in pair)
    }


def compare(
    data: Mapping[str, Any], options: Mapping[str, Any], jts: JtsConfig
) -> Comparison:
    """Describe what re-importing ``jts`` would change. Changes nothing."""
    stored = unit_addresses(data)
    stored_set = set(stored)
    in_file = set(jts.loads)
    macs = _stored_macs(data)

    # A MAC identifies a unit only if exactly one usable record has it and
    # that record's Device ID is not one the file uses twice.
    seen: dict[str, list[int]] = {}
    for idx, mac in jts.macs.items():
        seen.setdefault(mac, []).append(idx)
    file_by_mac = {
        mac: ids[0]
        for mac, ids in seen.items()
        if len(ids) == 1 and ids[0] not in jts.duplicates
    }

    mapping: dict[int, int] = {}
    for idx in stored:
        mac = macs.get(idx)
        target = file_by_mac.get(mac) if mac else None
        if target is not None and target != idx:
            mapping[idx] = target

    blocked = tuple(
        (old, new)
        for old, new in sorted(mapping.items())
        if new in stored_set and new not in mapping
    )
    blocked_targets = {new for _, new in blocked}
    missing = tuple(
        idx
        for idx in stored
        if idx not in mapping and (idx not in in_file or idx in blocked_targets)
    )
    after_move = {mapping.get(idx, idx) for idx in stored}
    new_units = tuple(sorted(in_file - after_move))

    names = options.get(OPT_LOAD_NAMES, {})
    nondimmable = set(options.get(OPT_NONDIMMABLE_LOADS, []))
    loads = set(data.get(CONF_LOAD_IDS, []))
    pairs = _pairs(data)
    renamed: list[tuple[int, str, str]] = []
    type_changed: list[int] = []
    new_buttons: list[tuple[int, int]] = []
    unchanged = 0
    for idx in stored:
        if idx in missing:
            continue
        now = mapping.get(idx, idx)
        differs = idx in mapping
        old_name = names.get(str(idx), "")
        new_name = jts.loads.get(now, "")
        if new_name and old_name and new_name != old_name:
            renamed.append((now, old_name, new_name))
            differs = True
        if idx in loads and jts.dimmable.get(now, True) == (idx in nondimmable):
            type_changed.append(now)
            differs = True
        for device, button in sorted(jts.buttons):
            if device == now and (idx, button) not in pairs:
                new_buttons.append((now, button))
                differs = True
        if not differs:
            unchanged += 1

    stored_scenes = set(data.get(CONF_SCENE_IDS, []))
    file_scenes = set(jts.scenes)
    return Comparison(
        moved=tuple(sorted(mapping.items())),
        blocked=blocked,
        new_units=new_units,
        missing_units=missing,
        renamed=tuple(sorted(renamed)),
        type_changed=tuple(sorted(type_changed)),
        new_buttons=tuple(sorted(new_buttons)),
        new_scenes=tuple(sorted(file_scenes - stored_scenes)),
        missing_scenes=tuple(sorted(stored_scenes - file_scenes)),
        unchanged=unchanged,
    )


def move_ids(
    data: Mapping[str, Any], options: Mapping[str, Any], mapping: Mapping[int, int]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """New entry data and options with units renumbered, all at once.

    Every stored trace of a unit follows it: its load, buttons, names, type
    and MAC. A swap is fine. A target held by a unit that is not itself
    moving is refused.
    """
    units = set(unit_addresses(data))
    targets = list(mapping.values())
    for old, new in mapping.items():
        if old not in units:
            raise DeviceEditError("unknown_device")
        if not 1 <= new <= MAX_DEVICE_ID:
            raise DeviceEditError("id_out_of_range")
        if new in units and new not in mapping:
            raise DeviceEditError("id_occupied")
    if len(set(targets)) != len(targets):
        raise DeviceEditError("id_occupied")

    def to(idx: int) -> int:
        return mapping.get(idx, idx)

    new_data = dict(data)
    new_data[CONF_LOAD_IDS] = sorted(to(i) for i in data.get(CONF_LOAD_IDS, []))
    new_data[CONF_BUTTON_IDS] = [
        list(pair) for pair in sorted((to(d), b) for d, b in _pairs(data))
    ]
    if CONF_DISABLED_LOADS in data:
        new_data[CONF_DISABLED_LOADS] = sorted(to(i) for i in data[CONF_DISABLED_LOADS])
    if CONF_UNIT_MACS in data:
        new_data[CONF_UNIT_MACS] = {
            str(to(idx)): mac for idx, mac in _stored_macs(data).items()
        }
    if CONF_BUTTON_TARGETS in data:
        new_data[CONF_BUTTON_TARGETS] = rekey_targets(
            data[CONF_BUTTON_TARGETS], mapping
        )

    new_options = dict(options)
    if OPT_NONDIMMABLE_LOADS in options:
        new_options[OPT_NONDIMMABLE_LOADS] = sorted(
            to(i) for i in options[OPT_NONDIMMABLE_LOADS]
        )
    if OPT_LOAD_NAMES in options:
        new_options[OPT_LOAD_NAMES] = {
            (str(to(int(key))) if key.isdigit() else key): value
            for key, value in options[OPT_LOAD_NAMES].items()
        }
    if OPT_SWITCH_NAMES in options:
        renamed: dict[str, Any] = {}
        for key, value in options[OPT_SWITCH_NAMES].items():
            device, dot, button = key.partition(".")
            if dot and device.isdigit():
                key = f"{to(int(device)):03d}.{button}"
            renamed[key] = value
        new_options[OPT_SWITCH_NAMES] = renamed
    return new_data, new_options


def apply_comparison(
    data: Mapping[str, Any],
    options: Mapping[str, Any],
    jts: JtsConfig,
    comparison: Comparison,
    *,
    remove_units: Iterable[int] = (),
    remove_scenes: Iterable[int] = (),
    skip_units: Iterable[int] = (),
    skip_scenes: Iterable[int] = (),
    take_names: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """New entry data and options after a confirmed re-import.

    Order matters: asked-for removals first (they can free an ID a moved unit
    needs), then the moves, then everything the file adds or updates.
    ``skip_units`` and ``skip_scenes`` are new items the user declined; they
    are left out entirely.
    """
    declined = set(skip_units) & set(comparison.new_units)
    declined_scenes = set(skip_scenes) & set(comparison.new_scenes)
    new_data: dict[str, Any] = dict(data)
    new_options: dict[str, Any] = dict(options)
    macs = _stored_macs(data)

    for idx in sorted(set(remove_units)):
        new_data, new_options = remove_unit(new_data, new_options, idx)
        macs.pop(idx, None)
    new_data[CONF_UNIT_MACS] = {str(idx): mac for idx, mac in macs.items()}
    for idx in sorted(set(remove_scenes)):
        new_data, new_options = remove_scene(new_data, new_options, idx)

    new_data, new_options = move_ids(new_data, new_options, dict(comparison.moved))

    known = set(unit_addresses(new_data))
    loads = set(new_data.get(CONF_LOAD_IDS, []))
    pairs = _pairs(new_data)
    nondimmable = set(new_options.get(OPT_NONDIMMABLE_LOADS, []))
    names = dict(new_options.get(OPT_LOAD_NAMES, {}))
    macs = _stored_macs(new_data)
    switch_names = dict(new_options.get(OPT_SWITCH_NAMES, {}))

    for idx, name in jts.loads.items():
        if idx in declined:
            continue
        is_new = idx not in known
        if is_new:
            loads.add(idx)
        if name and (is_new or take_names or not names.get(str(idx))):
            names[str(idx)] = name
        if idx in loads:
            if jts.dimmable.get(idx, True):
                nondimmable.discard(idx)
            else:
                nondimmable.add(idx)
        if idx in jts.macs:
            macs[idx] = jts.macs[idx]
    for (device, button), label in jts.buttons.items():
        if (
            device in jts.loads
            and device not in declined
            and (device, button) not in pairs
        ):
            pairs.add((device, button))
            if label and OPT_SWITCH_NAMES in new_options:
                switch_names.setdefault(f"{device:03d}.{button:02d}", label)

    scenes = set(new_data.get(CONF_SCENE_IDS, []))
    scene_names = dict(new_options.get(OPT_SCENE_NAMES, {}))
    for idx, name in jts.scenes.items():
        if idx not in scenes and idx not in declined_scenes:
            scenes.add(idx)
            if name:
                scene_names[str(idx)] = name

    new_data[CONF_LOAD_IDS] = sorted(loads)
    new_data[CONF_BUTTON_IDS] = [list(pair) for pair in sorted(pairs)]
    new_data[CONF_BUTTON_TARGETS] = merge_targets(
        new_data.get(CONF_BUTTON_TARGETS),
        jts.button_targets,
        pairs,
        set(jts.loads) - declined,
    )
    new_data[CONF_SCENE_IDS] = sorted(scenes)
    new_data[CONF_UNIT_MACS] = {str(idx): mac for idx, mac in sorted(macs.items())}
    new_options[OPT_NONDIMMABLE_LOADS] = sorted(nondimmable)
    new_options[OPT_LOAD_NAMES] = names
    if scene_names:
        new_options[OPT_SCENE_NAMES] = scene_names
    if OPT_SWITCH_NAMES in new_options:
        new_options[OPT_SWITCH_NAMES] = switch_names
    return new_data, new_options


def rekey_unique_id(
    entry_id: str, unique_id: str, mapping: Mapping[int, int]
) -> str | None:
    """The unique ID an entity gets when its unit is renumbered, else None.

    Covers a unit's light, Device ID sensor and button entities (both the
    per-device ones and the original layout's button switches). Scenes and
    anything belonging to another entry are left alone.
    """
    prefix = f"{entry_id}_"
    if not unique_id.startswith(prefix):
        return None
    rest = unique_id[len(prefix) :]
    match = re.fullmatch(r"(load|unit_id)_(\d{3})", rest)
    if match:
        idx = int(match.group(2))
        if idx in mapping:
            return f"{prefix}{match.group(1)}_{mapping[idx]:03d}"
        return None
    match = re.fullmatch(r"button_((?:event|press|hold)_)?(\d{3})_(\d{2})", rest)
    if match:
        idx = int(match.group(2))
        if idx in mapping:
            kind = match.group(1) or ""
            return f"{prefix}button_{kind}{mapping[idx]:03d}_{match.group(3)}"
    return None
