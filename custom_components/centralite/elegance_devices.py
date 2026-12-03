"""Pure helpers for Elegance: input positions, reporting options, stored lists.

No Home Assistant imports, so these are fast to test and safe to call from the
config flow, diagnostics and entities alike.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from .const import (
    CONF_INPUT_SEND_ACTION,
    CONF_INPUT_TARGETS,
    CONF_LOAD_IDS,
    CONF_LOAD_REPORT_OFF,
    CONF_SWITCH_IDS,
    CONF_SYSTEM_TYPE,
    DOMAIN,
    OPT_LOAD_NAMES,
    OPT_SWITCH_NAMES,
    SYSTEM_ELEGANCE,
)
from .jetstream_devices import CONF_TOPOLOGY, TOPOLOGY_PER_DEVICE

if TYPE_CHECKING:
    from .parsers.elg import ElgConfig

INPUTS_PER_STAR = 24
# Shown where a list has nothing in it. Flow text is Markdown: a lone hyphen
# would turn the line above it into a heading.
NONE_MARK = "—"

_LOAD_MARKER: Final = "_elegance_load_"


def is_per_load(data: Mapping[str, Any]) -> bool:
    """True when this Elegance entry puts each load on its own device.

    The same stored flag as the JetStream per-device layout; which system
    the entry is decides what it means. Absent means the original single
    panel device, so an existing install is never reorganised unasked.
    """
    return (
        data.get(CONF_SYSTEM_TYPE) == SYSTEM_ELEGANCE
        and data.get(CONF_TOPOLOGY) == TOPOLOGY_PER_DEVICE
    )


def load_identifier(entry_id: str, idx: int) -> tuple[str, str]:
    """Device-registry identifier for one load, scoped to its panel entry."""
    return (DOMAIN, f"{entry_id}{_LOAD_MARKER}{idx:03d}")


def parse_load_identifier(entry_id: str, identifier: tuple[str, str]) -> int | None:
    """Load number for one of this entry's load identifiers, else None."""
    domain, value = identifier
    prefix = f"{entry_id}{_LOAD_MARKER}"
    if domain != DOMAIN or not value.startswith(prefix):
        return None
    tail = value[len(prefix) :]
    return int(tail) if tail.isascii() and tail.isdigit() else None


def input_label(idx: int) -> str:
    """An input as the programming software shows it, e.g. ``B22 (46)``."""
    star, number = divmod(idx - 1, INPUTS_PER_STAR)
    return f"{chr(ord('A') + star)}{number + 1} ({idx})"


def stored_reporting(
    cfg: ElgConfig, load_ids: Iterable[int], switch_ids: Iterable[int]
) -> dict[str, Any]:
    """Entry-data keys describing reporting and targets for what was imported."""
    inputs = sorted(set(switch_ids))
    return {
        CONF_INPUT_SEND_ACTION: [i for i in inputs if cfg.send_action.get(i)],
        CONF_INPUT_TARGETS: {
            str(i): list(cfg.input_targets[i]) for i in inputs if i in cfg.input_targets
        },
        CONF_LOAD_REPORT_OFF: sorted(
            i for i in set(load_ids) if cfg.load_report.get(i) is False
        ),
    }


@dataclass
class ReportingGaps:
    """Imported inputs and loads the panel will not announce."""

    # False for an entry that never stored the options (made before 3.1, or
    # from typed-in IDs): nothing is known, so nothing is listed.
    known: bool = False
    silent_inputs: list[int] = field(default_factory=list)
    silent_loads: list[int] = field(default_factory=list)


def reporting_gaps(data: Mapping[str, Any]) -> ReportingGaps:
    if CONF_INPUT_SEND_ACTION not in data or CONF_LOAD_REPORT_OFF not in data:
        return ReportingGaps()
    sending = set(data[CONF_INPUT_SEND_ACTION])
    loads = set(data.get(CONF_LOAD_IDS, []))
    return ReportingGaps(
        known=True,
        silent_inputs=[i for i in sorted(data.get(CONF_SWITCH_IDS, [])) if i not in sending],
        silent_loads=sorted(set(data[CONF_LOAD_REPORT_OFF]) & loads),
    )


def reporting_placeholders(
    gaps: ReportingGaps, options: Mapping[str, Any]
) -> dict[str, str]:
    """``inputs`` and ``loads`` text for a flow description."""
    input_names = options.get(OPT_SWITCH_NAMES, {})
    load_names = options.get(OPT_LOAD_NAMES, {})
    inputs = [
        f"- {input_label(i)} {input_names.get(str(i), '')}".rstrip()
        for i in gaps.silent_inputs
    ]
    loads = [
        f"- {i:03d} {load_names.get(str(i), '')}".rstrip() for i in gaps.silent_loads
    ]
    return {
        "inputs": "\n".join(inputs) or NONE_MARK,
        "loads": "\n".join(loads) or NONE_MARK,
    }
