"""Re-reading an Elegance .elg for an existing entry (pure: no Home Assistant).

``compare`` says how the file differs from what the entry holds; ``apply``
returns new entry data and options for the parts the user accepted. Elegance
has no hardware identifier like a JetStream MAC, so everything is matched by
its number: a load renumbered in the programming software shows as one load
missing and one new.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .const import (
    CONF_DISABLED_LOADS,
    CONF_LOAD_IDS,
    CONF_LOAD_REPORT_OFF,
    CONF_SCENE_IDS,
    CONF_SWITCH_IDS,
    OPT_LOAD_NAMES,
    OPT_NONDIMMABLE_LOADS,
    OPT_SCENE_NAMES,
    OPT_SWITCH_NAMES,
)
from .elegance_devices import stored_reporting

if TYPE_CHECKING:
    from .parsers.elg import ElgConfig

KIND_LOAD = "load"
KIND_INPUT = "input"
KIND_SCENE = "scene"


@dataclass
class ElgComparison:
    """How a .elg differs from what an entry holds."""

    new_loads: list[int] = field(default_factory=list)
    new_inputs: list[int] = field(default_factory=list)
    new_scenes: list[int] = field(default_factory=list)
    # In the entry, but not named or used in the file. Kept unless removed.
    missing_loads: list[int] = field(default_factory=list)
    missing_inputs: list[int] = field(default_factory=list)
    missing_scenes: list[int] = field(default_factory=list)
    # (kind, number, name held now, name in the file)
    renamed: list[tuple[str, int, str, str]] = field(default_factory=list)
    # Loads whose dimmer / on-off setting differs from what is held.
    dimmer_changed: list[int] = field(default_factory=list)
    unchanged: int = 0


def file_loads(cfg: ElgConfig) -> set[int]:
    """Loads the importer takes from a file: named, or used by a scene or input."""
    named = {idx for idx, name in cfg.loads.items() if name}
    return named | (cfg.referenced_loads & set(cfg.loads))


def _ints(values: Any) -> set[int]:
    return {v for v in (values or []) if isinstance(v, int)}


def compare(
    data: Mapping[str, Any], options: Mapping[str, Any], cfg: ElgConfig
) -> ElgComparison:
    held = {
        KIND_LOAD: _ints(data.get(CONF_LOAD_IDS)),
        KIND_INPUT: _ints(data.get(CONF_SWITCH_IDS)),
        KIND_SCENE: _ints(data.get(CONF_SCENE_IDS)),
    }
    in_file = {
        KIND_LOAD: file_loads(cfg),
        KIND_INPUT: set(cfg.switches),
        KIND_SCENE: set(cfg.scenes),
    }
    file_names = {
        KIND_LOAD: cfg.loads,
        KIND_INPUT: cfg.switches,
        KIND_SCENE: cfg.scenes,
    }
    held_names = {
        KIND_LOAD: options.get(OPT_LOAD_NAMES, {}),
        KIND_INPUT: options.get(OPT_SWITCH_NAMES, {}),
        KIND_SCENE: options.get(OPT_SCENE_NAMES, {}),
    }
    result = ElgComparison(
        new_loads=sorted(in_file[KIND_LOAD] - held[KIND_LOAD]),
        new_inputs=sorted(in_file[KIND_INPUT] - held[KIND_INPUT]),
        new_scenes=sorted(in_file[KIND_SCENE] - held[KIND_SCENE]),
        missing_loads=sorted(held[KIND_LOAD] - in_file[KIND_LOAD]),
        missing_inputs=sorted(held[KIND_INPUT] - in_file[KIND_INPUT]),
        missing_scenes=sorted(held[KIND_SCENE] - in_file[KIND_SCENE]),
    )
    changed: set[tuple[str, int]] = set()
    for kind in (KIND_LOAD, KIND_INPUT, KIND_SCENE):
        for idx in sorted(held[kind] & in_file[kind]):
            now = held_names[kind].get(str(idx)) or ""
            new = file_names[kind].get(idx) or ""
            if new and now != new:
                result.renamed.append((kind, idx, now, new))
                changed.add((kind, idx))
    nondimmable = _ints(options.get(OPT_NONDIMMABLE_LOADS))
    for idx in sorted(held[KIND_LOAD] & in_file[KIND_LOAD]):
        if cfg.dimmable.get(idx, True) == (idx in nondimmable):
            result.dimmer_changed.append(idx)
            changed.add((KIND_LOAD, idx))
    both = sum(len(held[k] & in_file[k]) for k in held)
    result.unchanged = both - len(changed)
    return result


def remove_load(
    data: Mapping[str, Any], options: Mapping[str, Any], idx: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Entry data and options without one load."""
    new_data, new_options = dict(data), dict(options)
    new_data[CONF_LOAD_IDS] = sorted(_ints(data.get(CONF_LOAD_IDS)) - {idx})
    for key in (CONF_DISABLED_LOADS, CONF_LOAD_REPORT_OFF):
        if key in data:
            new_data[key] = sorted(_ints(data.get(key)) - {idx})
    if OPT_NONDIMMABLE_LOADS in options:
        new_options[OPT_NONDIMMABLE_LOADS] = sorted(
            _ints(options.get(OPT_NONDIMMABLE_LOADS)) - {idx}
        )
    if OPT_LOAD_NAMES in options:
        new_options[OPT_LOAD_NAMES] = {
            k: v for k, v in options[OPT_LOAD_NAMES].items() if k != str(idx)
        }
    return new_data, new_options


def _remove_input(
    data: dict[str, Any], options: dict[str, Any], idx: int
) -> None:
    data[CONF_SWITCH_IDS] = sorted(_ints(data.get(CONF_SWITCH_IDS)) - {idx})
    if OPT_SWITCH_NAMES in options:
        options[OPT_SWITCH_NAMES] = {
            k: v for k, v in options[OPT_SWITCH_NAMES].items() if k != str(idx)
        }


def _remove_scene(data: dict[str, Any], options: dict[str, Any], idx: int) -> None:
    data[CONF_SCENE_IDS] = sorted(_ints(data.get(CONF_SCENE_IDS)) - {idx})
    if OPT_SCENE_NAMES in options:
        options[OPT_SCENE_NAMES] = {
            k: v for k, v in options[OPT_SCENE_NAMES].items() if k != str(idx)
        }


def _take_name(
    names: dict[str, str], idx: int, name: str, *, is_new: bool, take_names: bool
) -> None:
    if name and (is_new or take_names or not names.get(str(idx))):
        names[str(idx)] = name


def apply(
    data: Mapping[str, Any],
    options: Mapping[str, Any],
    cfg: ElgConfig,
    comparison: ElgComparison,
    *,
    skip_loads: Iterable[int] = (),
    skip_inputs: Iterable[int] = (),
    skip_scenes: Iterable[int] = (),
    remove_loads: Iterable[int] = (),
    remove_inputs: Iterable[int] = (),
    remove_scenes: Iterable[int] = (),
    take_names: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """New entry data and options after a confirmed re-read.

    Only what is listed as missing can be removed and only what is listed as
    new can be declined; anything else in those arguments is ignored. Names
    held now are kept unless ``take_names``; a name set by the user inside
    Home Assistant lives in the registry and is never touched by this.
    """
    new_data, new_options = dict(data), dict(options)
    for idx in sorted(set(remove_loads) & set(comparison.missing_loads)):
        new_data, new_options = remove_load(new_data, new_options, idx)
    for idx in sorted(set(remove_inputs) & set(comparison.missing_inputs)):
        _remove_input(new_data, new_options, idx)
    for idx in sorted(set(remove_scenes) & set(comparison.missing_scenes)):
        _remove_scene(new_data, new_options, idx)

    add_loads = set(comparison.new_loads) - set(skip_loads)
    add_inputs = set(comparison.new_inputs) - set(skip_inputs)
    add_scenes = set(comparison.new_scenes) - set(skip_scenes)

    loads = _ints(new_data.get(CONF_LOAD_IDS)) | add_loads
    inputs = _ints(new_data.get(CONF_SWITCH_IDS)) | add_inputs
    scenes = _ints(new_data.get(CONF_SCENE_IDS)) | add_scenes

    load_names = dict(new_options.get(OPT_LOAD_NAMES, {}))
    input_names = dict(new_options.get(OPT_SWITCH_NAMES, {}))
    scene_names = dict(new_options.get(OPT_SCENE_NAMES, {}))
    nondimmable = _ints(new_options.get(OPT_NONDIMMABLE_LOADS))
    disabled = _ints(new_data.get(CONF_DISABLED_LOADS))

    for idx in sorted(loads & file_loads(cfg)):
        _take_name(
            load_names,
            idx,
            cfg.loads.get(idx, ""),
            is_new=idx in add_loads,
            take_names=take_names,
        )
        if cfg.dimmable.get(idx, True):
            nondimmable.discard(idx)
        else:
            nondimmable.add(idx)
        # Created disabled only while it is unnamed and does not report.
        if not load_names.get(str(idx)) and cfg.load_report.get(idx) is not True:
            if idx in add_loads:
                disabled.add(idx)
        else:
            disabled.discard(idx)
    for idx in sorted(inputs & set(cfg.switches)):
        _take_name(
            input_names,
            idx,
            cfg.switches[idx],
            is_new=idx in add_inputs,
            take_names=take_names,
        )
    for idx in sorted(scenes & set(cfg.scenes)):
        _take_name(
            scene_names,
            idx,
            cfg.scenes[idx],
            is_new=idx in add_scenes,
            take_names=take_names,
        )

    new_data[CONF_LOAD_IDS] = sorted(loads)
    new_data[CONF_SWITCH_IDS] = sorted(inputs)
    new_data[CONF_SCENE_IDS] = sorted(scenes)
    new_data[CONF_DISABLED_LOADS] = sorted(disabled & loads)
    # Always written, so an entry made before these were stored has them
    # after its first re-read, even when nothing else differs.
    new_data.update(stored_reporting(cfg, loads, inputs))
    new_options[OPT_LOAD_NAMES] = load_names
    new_options[OPT_SWITCH_NAMES] = input_names
    new_options[OPT_SCENE_NAMES] = scene_names
    new_options[OPT_NONDIMMABLE_LOADS] = sorted(nondimmable & loads)
    return new_data, new_options
