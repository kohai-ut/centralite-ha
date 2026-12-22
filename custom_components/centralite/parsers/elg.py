"""Parser for Centralite Elegance .elg config files.

The .elg format is INI-style plain text exported by the Centralite Elegance
Programming Software (REV 1.1 as of the sample we tested). It contains
sections like [LOAD nnn] with NAME=... key-value bodies, and scene names
embedded in section headers like [SCENE nn- Friendly Scene Name].

This parser extracts what the integration needs (load names indexed by load
number, and scene names indexed by scene number) and ignores everything else.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

SECTION_RE = re.compile(r"^\[(.+?)\]\s*$")
LOAD_HEADER_RE = re.compile(r"^LOAD\s+(\d+)$")
SCENE_HEADER_RE = re.compile(r"^SCENE\s+(\d+)-\s*(.+)$")
# A keypad button section header is a letter A-P plus a button number, e.g. [A1].
BUTTON_HEADER_RE = re.compile(r"^([A-P])(\d+)$")
# Inside a scene body, each controlled load is listed as "LOAD_053- Some Name".
SCENE_LOAD_RE = re.compile(r"^LOAD_(\d+)-")


@dataclass(frozen=True, slots=True)
class ElgConfig:
    """Result of parsing a .elg file.

    `dimmable` maps each load number to whether it is a dimmer (DIMMER=Y) or a
    plain on/off relay (DIMMER=N). Most loads in a real install are relays, so
    this lets the light platform expose them as on/off lights instead of giving
    every load a meaningless brightness slider. Loads with no DIMMER key default
    to True (dimmable) to preserve the prior all-dimmable behavior.

    `referenced_loads` is the set of load numbers actually used somewhere in the
    config — controlled by a scene or assigned to an active keypad button. A
    `.elg` lists all 192 load slots (most are unnamed, unused defaults), so the
    config flow creates only loads that are named OR referenced, skipping the
    phantom slots.
    """

    loads: dict[int, str] = field(default_factory=dict)
    scenes: dict[int, str] = field(default_factory=dict)
    dimmable: dict[int, bool] = field(default_factory=dict)
    referenced_loads: set[int] = field(default_factory=set)
    switches: dict[int, str] = field(default_factory=dict)
    # Per input (global switch index), for every input section in the file:
    # whether Third Party Spontaneous Output is on (SENDACTION), and what
    # the input controls: ("L" or "S", load or scene number).
    send_action: dict[int, bool] = field(default_factory=dict)
    input_targets: dict[int, tuple[str, int]] = field(default_factory=dict)
    # Per load: the Load Report checkbox (AUX3). A load whose section has
    # no AUX3 key is left out, meaning unknown.
    load_report: dict[int, bool] = field(default_factory=dict)


def _referenced_load_ids(text: str) -> set[int]:
    """Collect loads used by any scene or assigned to any active keypad button.

    Scene bodies list controlled loads as ``LOAD_nnn- name``. Keypad button
    sections (``[A1]`` .. ``[P24]``) assign a target with ``LOAD/SCENE=L`` and
    ``#=nnn`` and are gated by ``ACTIVE=1``. We group by section first so a
    button's multi-line fields can be evaluated together.
    """
    referenced: set[int] = set()
    section: str | None = None
    fields: dict[str, str] = {}

    def flush_button() -> None:
        if (
            section
            and BUTTON_HEADER_RE.match(section)
            and fields.get("LOAD/SCENE") == "L"
            and fields.get("ACTIVE") == "1"
            and fields.get("#", "").isdigit()
        ):
            referenced.add(int(fields["#"]))

    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r")
        section_match = SECTION_RE.match(line)
        if section_match:
            flush_button()
            section = section_match.group(1).strip()
            fields = {}
            continue
        if section is None:
            continue
        if section.startswith("SCENE "):
            load_match = SCENE_LOAD_RE.match(line.strip())
            if load_match:
                referenced.add(int(load_match.group(1)))
        elif BUTTON_HEADER_RE.match(section) and "=" in line:
            key, _, value = line.strip().partition("=")
            fields[key.strip()] = value.strip()

    flush_button()  # finalize the last section
    return referenced


def _named_switches(text: str) -> dict[int, str]:
    """Map each NAMED keypad button to its global switch index (1-384).

    A section ``[<letter><number>]`` is one keypad input: the LETTER is the
    input tab (the Elegance Programming Software shows tabs A-F; the protocol
    allows up to 16, A-P) and the NUMBER is the button within that tab (1-24).
    Only buttons the installer NAMED are imported — the labeled ones are the
    ones worth exposing.

    Index mapping (CONFIRMED against a real install's known indices):

        idx = (letter - 'A') * 24 + number

    i.e. the tab is the high-order term (24 buttons per tab), the button number
    the low-order term. With A-P that spans 1-384, matching the ^H switch-bitmap
    capacity. Verified end-to-end against six labeled buttons whose v1 indices
    were known: B20->44, B22->46, D3->75, E4->100, E10->106, E11->107.
    """
    switches: dict[int, str] = {}
    section: str | None = None
    name: str | None = None

    def flush() -> None:
        if section is None or not name:
            return
        m = BUTTON_HEADER_RE.match(section)
        if m:
            letter, number = m.group(1), int(m.group(2))
            # Buttons are 1-24 per keypad chain. Skip anything out of range so a
            # stray/garbage section can't produce an idx > 384 and abort the
            # whole import on the later range check.
            if 1 <= number <= 24:
                idx = (ord(letter) - ord("A")) * 24 + number
                switches[idx] = name

    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r")
        section_match = SECTION_RE.match(line)
        if section_match:
            flush()
            section = section_match.group(1).strip()
            name = None
            continue
        if (
            section is not None
            and BUTTON_HEADER_RE.match(section)
            and line.strip().startswith("NAME=")
        ):
            name = line.strip().partition("=")[2].strip() or None

    flush()  # finalize the last section
    return switches


def _sections(text: str) -> list[tuple[str, dict[str, str]]]:
    """Every section as (header, key/value fields), in file order."""
    out: list[tuple[str, dict[str, str]]] = []
    fields: dict[str, str] | None = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r")
        section_match = SECTION_RE.match(line)
        if section_match:
            fields = {}
            out.append((section_match.group(1).strip(), fields))
        elif fields is not None and "=" in line:
            key, _, value = line.strip().partition("=")
            fields[key.strip()] = value.strip()
    return out


def input_index(letter: str, number: int) -> int | None:
    """Global switch index of input ``<letter><number>``, or None if invalid."""
    if not ("A" <= letter <= "P") or not 1 <= number <= 24:
        return None
    return (ord(letter) - ord("A")) * 24 + number


def _reporting(
    text: str,
) -> tuple[dict[int, bool], dict[int, tuple[str, int]], dict[int, bool]]:
    """Reporting options and input targets, as the programming software shows.

    SENDACTION is the input's "Third Party Spontaneous Output" option: the
    panel announces that input's press and release only when it is set.
    AUX3 is the load's "Load Report" checkbox.
    """
    send_action: dict[int, bool] = {}
    targets: dict[int, tuple[str, int]] = {}
    load_report: dict[int, bool] = {}
    for header, fields in _sections(text):
        button = BUTTON_HEADER_RE.match(header)
        if button:
            idx = input_index(button.group(1), int(button.group(2)))
            if idx is None:
                continue
            if "SENDACTION" in fields:
                send_action[idx] = fields["SENDACTION"].upper() == "TRUE"
            kind, number = fields.get("LOAD/SCENE", ""), fields.get("#", "")
            if kind in ("L", "S") and number.isdigit():
                targets[idx] = (kind, int(number))
            continue
        load = LOAD_HEADER_RE.match(header)
        if load and "AUX3" in fields:
            load_report[int(load.group(1))] = fields["AUX3"].upper() == "YES"
    return send_action, targets, load_report


def parse_elg(text: str) -> ElgConfig:
    """Parse a .elg INI-style file and return load and scene name mappings.

    Loads: every [LOAD nnn] section contributes one entry, keyed on the load
    number, with the NAME= value (or empty string if NAME is missing/blank).

    Scenes: every [SCENE nn- name] section header contributes one entry,
    keyed on the scene number, with the friendly name parsed from the
    header itself.

    Lines that don't match either pattern are ignored. The parser is
    tolerant: malformed sections don't raise, they're skipped.
    """
    loads: dict[int, str] = {}
    scenes: dict[int, str] = {}
    dimmable: dict[int, bool] = {}

    current_load: int | None = None

    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r")
        stripped = line.strip()
        if not stripped:
            continue

        section_match = SECTION_RE.match(line)
        if section_match:
            section = section_match.group(1).strip()
            current_load = None

            load_match = LOAD_HEADER_RE.match(section)
            if load_match:
                current_load = int(load_match.group(1))
                loads.setdefault(current_load, "")
                dimmable.setdefault(current_load, True)
                continue

            scene_match = SCENE_HEADER_RE.match(section)
            if scene_match:
                scenes[int(scene_match.group(1))] = scene_match.group(2).strip()
                continue

            continue

        if current_load is not None and "=" in stripped:
            key, _, value = stripped.partition("=")
            key = key.strip()
            if key == "NAME":
                loads[current_load] = value.strip()
            elif key == "DIMMER":
                # Values seen: "Y" / "N". Treat anything starting with Y as
                # dimmable; everything else (N, blank) as on/off.
                dimmable[current_load] = value.strip().upper().startswith("Y")

    send_action, input_targets, load_report = _reporting(text)
    return ElgConfig(
        send_action=send_action,
        input_targets=input_targets,
        load_report=load_report,
        loads=loads,
        scenes=scenes,
        dimmable=dimmable,
        referenced_loads=_referenced_load_ids(text),
        switches=_named_switches(text),
    )


def parse_csv_ids(text: str) -> list[int]:
    """Parse a comma-separated list of integer IDs from user input."""
    if not text.strip():
        return []
    ids: set[int] = set()
    for token in text.split(","):
        t = token.strip()
        if not t:
            continue
        ids.add(int(t))
    return sorted(ids)
