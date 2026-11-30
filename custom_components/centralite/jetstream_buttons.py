"""What each JetStream keypad button is programmed to control.

Pure functions, no Home Assistant imports. The project file records, for a
button's tap, hold and double tap, the device or scene it acts on. The bridge
cannot report this, so it is a snapshot of the file as last read: stored at
import and refreshed by Reconfigure.

It is kept for reference only. Button entities are named by number ("Button
2"), as Home Assistant's naming scheme expects, so no entity name holds a copy
of another device's name. A target is stored as the target unit's factory MAC
or a scene number and turned into a name only when shown, so it follows a
renumbered or renamed device.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .const import CONF_SCENE_IDS, OPT_SCENE_NAMES
from .jetstream_devices import (
    CONF_BUTTON_TARGETS,
    button_target_key,
    unit_name,
)

# Order shown, and the keys used in storage.
KINDS: tuple[str, ...] = ("tap", "hold", "double_tap")

_UNIT_MACS = "unit_macs"  # jetstream_reimport.CONF_UNIT_MACS; pinned by a test
_DEVICE = "mac:"
_SCENE = "scene:"


def device_target(mac: str) -> str:
    """Stored form of a target that is a unit, by factory MAC."""
    return f"{_DEVICE}{mac.upper()}"


def scene_target(number: int) -> str:
    """Stored form of a target that is a scene."""
    return f"{_SCENE}{number}"


def stored_targets(
    targets: Mapping[tuple[int, int], Mapping[str, str]],
    pairs: Iterable[tuple[int, int]] | None = None,
) -> dict[str, dict[str, str]]:
    """The parser's targets in the form kept in entry data."""
    wanted = None if pairs is None else set(pairs)
    return {
        button_target_key(device, button): dict(kinds)
        for (device, button), kinds in sorted(targets.items())
        if kinds and (wanted is None or (device, button) in wanted)
    }


def merge_targets(
    existing: Mapping[str, Mapping[str, str]] | None,
    from_file: Mapping[tuple[int, int], Mapping[str, str]],
    pairs: Iterable[tuple[int, int]],
    devices_in_file: Iterable[int],
) -> dict[str, dict[str, str]]:
    """Targets after a re-read of the project file.

    For a device the file has, the file is the whole truth: a button it gives
    no target for loses any old one. A device the file does not have keeps
    what was stored.
    """
    existing = existing or {}
    in_file = set(devices_in_file)
    merged: dict[str, dict[str, str]] = {}
    for device, button in sorted(set(pairs)):
        key = button_target_key(device, button)
        if device in in_file:
            kinds = from_file.get((device, button))
            if kinds:
                merged[key] = dict(kinds)
        elif key in existing:
            merged[key] = dict(existing[key])
    return merged


def rekey_targets(
    targets: Mapping[str, Mapping[str, str]], mapping: Mapping[int, int]
) -> dict[str, dict[str, str]]:
    """Targets with renumbered units' keys moved to the new Device IDs."""
    moved: dict[str, dict[str, str]] = {}
    for key, kinds in targets.items():
        device, dot, button = key.partition(".")
        if dot and device.isdigit() and button.isdigit():
            key = button_target_key(mapping.get(int(device), int(device)), int(button))
        moved[key] = dict(kinds)
    return moved


def _describe_one(
    data: Mapping[str, Any], options: Mapping[str, Any], device: int, target: str
) -> str:
    if target.startswith(_SCENE):
        raw = target[len(_SCENE) :]
        if not raw.isdigit():
            return ""
        number = int(raw)
        name = options.get(OPT_SCENE_NAMES, {}).get(str(number), "")
        text = f"scene {number:03d} {name}".strip()
        if number not in data.get(CONF_SCENE_IDS, []):
            text += " (not set up in Home Assistant)"
        return text
    if target.startswith(_DEVICE):
        mac = target[len(_DEVICE) :]
        macs = data.get(_UNIT_MACS) or {}
        for key, value in macs.items():
            if str(value).upper() == mac and str(key).isdigit():
                idx = int(key)
                if idx == device:
                    return "this device"
                return f"{idx:03d} {unit_name(options, idx) or ''}".strip()
        return "a device that is not set up in Home Assistant"
    return ""


def describe_button(
    data: Mapping[str, Any], options: Mapping[str, Any], device: int, button: int
) -> str:
    """What a button controls, for lists and diagnostics; "" when not known.

    A button with only a tap target reads as just that target. Hold and
    double-tap targets are added with a label when the file has them.
    """
    kinds = (data.get(CONF_BUTTON_TARGETS) or {}).get(
        button_target_key(device, button)
    ) or {}
    parts: list[tuple[str, str]] = []
    for kind in KINDS:
        target = kinds.get(kind)
        text = _describe_one(data, options, device, target) if target else ""
        if text:
            parts.append((kind, text))
    if not parts:
        return ""
    if len(parts) == 1 and parts[0][0] == "tap":
        return parts[0][1]
    return "; ".join(f"{kind.replace('_', ' ')}: {text}" for kind, text in parts)
