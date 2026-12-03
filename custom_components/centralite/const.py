"""Constants for the Centralite integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "centralite"
MANUFACTURER: Final = "CentraLite Systems"

# System types — selected per config entry
SYSTEM_ELEGANCE: Final = "elegance"
SYSTEM_JETSTREAM: Final = "jetstream"
SYSTEM_ELITE: Final = "elite"  # reserved for legacy eLite

SYSTEM_LABELS: Final[dict[str, str]] = {
    SYSTEM_ELEGANCE: "Elegance",
    SYSTEM_JETSTREAM: "JetStream",
    SYSTEM_ELITE: "eLite",
}

# Config entry data keys
CONF_SYSTEM_TYPE: Final = "system_type"
CONF_PORT: Final = "port"
CONF_BAUD: Final = "baud"
CONF_LOAD_IDS: Final = "load_ids"
CONF_SWITCH_IDS: Final = "switch_ids"  # Elegance: list[int]
CONF_BUTTON_IDS: Final = "button_ids"  # JetStream: list[[device, button]]
CONF_SCENE_IDS: Final = "scene_ids"
# Loads created but disabled-by-default (referenced by a scene/button but never
# named in the .elg). Present in CONF_LOAD_IDS; users can enable them in the UI.
CONF_DISABLED_LOADS: Final = "disabled_loads"
# Elegance, from the .elg. All three are written together by an import of a
# file, so their absence means "not known" (entry made before 3.1, or IDs
# typed in by hand).
# Imported inputs whose Third Party Spontaneous Output is on: list[int].
CONF_INPUT_SEND_ACTION: Final = "input_send_action"
# What each imported input controls: {"046"-style str(idx): ["L"|"S", number]}.
CONF_INPUT_TARGETS: Final = "input_targets"
# Imported loads whose Load Report is off: list[int].
CONF_LOAD_REPORT_OFF: Final = "load_report_off"

# Options keys
OPT_LOAD_NAMES: Final = "load_names"
OPT_SWITCH_NAMES: Final = "switch_names"
OPT_SCENE_NAMES: Final = "scene_names"
OPT_POLL_INTERVAL: Final = "poll_interval"
# When set, sync the bridge real-time clock to HA's local time after each
# successful connect (Elegance only — JetStream has no clock command).
OPT_SYNC_CLOCK_ON_CONNECT: Final = "sync_clock_on_connect"
# Load indices that are on/off relays (DIMMER=N in the .elg). Exposed as
# on/off lights rather than dimmable. Loads not listed default to dimmable.
OPT_NONDIMMABLE_LOADS: Final = "nondimmable_loads"

# Defaults
DEFAULT_BAUD: Final = 19200
DEFAULT_POLL_INTERVAL: Final = 300  # seconds; 0 or None disables safety poll

# Bus event fired on every physical keypad button activity (tap/press/release).
# device_trigger.py exposes these as HA device triggers; automations can also
# listen for it directly. Data: device_id, type (action), subtype (which button).
EVENT_BUTTON: Final = f"{DOMAIN}_event"
# Event-data key naming which button fired. Paired with CONF_TYPE (the action).
CONF_SUBTYPE: Final = "subtype"


# How long the "Hold button" entity keeps a JetStream button pressed before
# releasing it. A press counts as a hold somewhere between about 0.5 s and 1 s
# (measured), so this leaves a clear margin.
BUTTON_HOLD_SECONDS: Final = 2.0

# An Elegance panel reports a press sent to it on RS-232 as if it were a wall
# press (measured: about 30 ms after the command). A report for the same
# input arriving within this long of our own command is that echo.
INPUT_ECHO_SECONDS: Final = 2.0

# An Elegance input reported pressed this long with no release is treated as
# stuck. A full dim sweep of a held button takes about 10 s, and the panel
# was seen to keep a 45 s hold going, so this is well clear of deliberate use.
INPUT_STUCK_SECONDS: Final = 60


def button_subtype(device_idx: int, button: int) -> str:
    """Stable subtype string identifying one keypad button.

    Shared by the coordinator (when firing EVENT_BUTTON) and device_trigger.py
    (when enumerating triggers) so the two always agree. Elegance switches have
    no separate button index and use button 0.
    """
    return f"device_{device_idx:03d}_button_{button}"
