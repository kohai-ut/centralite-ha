"""Config flow + options flow for Centralite."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_BAUD,
    CONF_BUTTON_IDS,
    CONF_DISABLED_LOADS,
    CONF_LOAD_IDS,
    CONF_PORT,
    CONF_SCENE_IDS,
    CONF_SWITCH_IDS,
    CONF_SYSTEM_TYPE,
    DEFAULT_BAUD,
    DEFAULT_POLL_INTERVAL,
    DOMAIN,
    OPT_LOAD_NAMES,
    OPT_NONDIMMABLE_LOADS,
    OPT_POLL_INTERVAL,
    OPT_SCENE_NAMES,
    OPT_SWITCH_NAMES,
    OPT_SYNC_CLOCK_ON_CONNECT,
    SYSTEM_ELEGANCE,
    SYSTEM_JETSTREAM,
    SYSTEM_LABELS,
)
from .elegance_devices import (
    NONE_MARK,
    input_label,
    input_rows,
    is_per_load,
    reporting_gaps,
    reporting_placeholders,
    stored_reporting,
)
from .jetstream_buttons import describe_button, stored_targets
from .jetstream_devices import (
    CONF_BUTTON_TARGETS,
    CONF_TOPOLOGY,
    MAX_DEVICE_ID,
    TOPOLOGY_PER_DEVICE,
    TYPE_DIMMER,
    TYPE_KEYPAD,
    TYPE_SWITCH,
    DeviceAddition,
    DeviceEditError,
    change_load_type,
    is_per_device,
    merge_additions,
    parse_batch,
    remove_button,
    remove_scene,
    remove_unit,
    unit_addresses,
    unit_name,
)
from .jetstream_reimport import (
    CONF_UNIT_MACS,
    Comparison,
    apply_comparison,
    compare,
    move_ids,
)
from .parsers.elg import parse_csv_ids, parse_elg
from .parsers.jts import JtsConfig, parse_jts
from .protocol.common import MAX_LOADS as ELEGANCE_MAX_LOADS
from .protocol.common import MAX_SWITCHES as ELEGANCE_MAX_SWITCHES
from .protocol.elegance import MAX_SCENES as ELEGANCE_MAX_SCENES
from .protocol.jetstream import (
    JETSTREAM_MAX_LOADS,
    JETSTREAM_MAX_SCENES,
    JETSTREAM_MAX_SWITCHES,
    JetStreamProtocol,
)

# Valid ID ranges per system, used to reject out-of-range IDs at config time
# instead of letting them become entities that silently fail on first command.
_SYSTEM_LIMITS: dict[str, dict[str, int]] = {
    SYSTEM_ELEGANCE: {
        "load": ELEGANCE_MAX_LOADS,
        "scene": ELEGANCE_MAX_SCENES,
        "switch": ELEGANCE_MAX_SWITCHES,
    },
    SYSTEM_JETSTREAM: {
        "load": JETSTREAM_MAX_LOADS,
        "scene": JETSTREAM_MAX_SCENES,
        "switch": JETSTREAM_MAX_SWITCHES,
    },
}


class _IdRangeError(ValueError):
    """An imported/entered ID falls outside the valid range for the system."""


class _ScanError(Exception):
    """The optional JetStream ^N discovery scan could not reach the bridge."""


def _check_range(kind: str, ids: set[int], system_type: str) -> None:
    """Raise _IdRangeError if any id is <1 or above the system's max for kind."""
    limit = _SYSTEM_LIMITS[system_type][kind]
    bad = sorted(i for i in ids if i < 1 or i > limit)
    if bad:
        raise _IdRangeError(
            f"{kind} IDs out of range 1-{limit} for {system_type}: {bad}"
        )

_LOGGER = logging.getLogger(__name__)

# Only systems with a working setup path in __init__.async_setup_entry belong
# here. eLite (SYSTEM_ELITE) is reserved in const.py but has no protocol
# implementation yet; offering it would let a user create an entry that can
# never load. Add it back the moment EliteProtocol exists.
SYSTEM_OPTIONS = [
    {"value": SYSTEM_ELEGANCE, "label": "Centralite Elegance"},
    {"value": SYSTEM_JETSTREAM, "label": "Centralite JetStream"},
]

_PORT_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT))
_CSV_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT))
_MULTILINE_SELECTOR = TextSelector(
    TextSelectorConfig(type=TextSelectorType.TEXT, multiline=True)
)
_SYSTEM_SELECTOR = SelectSelector(
    SelectSelectorConfig(options=SYSTEM_OPTIONS, mode=SelectSelectorMode.DROPDOWN)
)
_BAUD_SELECTOR = NumberSelector(
    NumberSelectorConfig(min=1200, max=115200, step=1, mode=NumberSelectorMode.BOX)
)


def _user_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    d = defaults or {}
    return vol.Schema(
        {
            vol.Required(
                CONF_SYSTEM_TYPE, default=d.get(CONF_SYSTEM_TYPE, SYSTEM_ELEGANCE)
            ): _SYSTEM_SELECTOR,
            vol.Required(CONF_PORT, default=d.get(CONF_PORT, "")): _PORT_SELECTOR,
            vol.Required(CONF_BAUD, default=d.get(CONF_BAUD, DEFAULT_BAUD)): _BAUD_SELECTOR,
        }
    )


def _import_schema(system_type: str) -> vol.Schema:
    schema: dict[Any, Any] = {
        vol.Optional("elg_text", default=""): _MULTILINE_SELECTOR,
        vol.Optional("load_ids_csv", default=""): _CSV_SELECTOR,
        vol.Optional("scene_ids_csv", default=""): _CSV_SELECTOR,
        vol.Optional("switch_ids_csv", default=""): _CSV_SELECTOR,
    }
    if system_type == SYSTEM_JETSTREAM:
        # JetStream-only: discover device names by scanning the bridge (^N).
        # No effect for Elegance, which has no per-device name query.
        schema[vol.Optional("scan_jetstream", default=False)] = BooleanSelector()
    return vol.Schema(schema)


_BLOCKED_NOTE = (
    "A device marked (*) is moving to an ID still used by a device that is not "
    "in the file. Choose that device for removal below, or the change cannot "
    "be applied."
)


class CentraliteConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the Centralite config flow."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._options: dict[str, Any] = {}
        self._reimport: tuple[JtsConfig, Comparison] | None = None
        self._reimport_elg: tuple[Any, Any] | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._data[CONF_SYSTEM_TYPE] = user_input[CONF_SYSTEM_TYPE]
            self._data[CONF_PORT] = user_input[CONF_PORT].strip()
            self._data[CONF_BAUD] = int(user_input[CONF_BAUD])
            await self.async_set_unique_id(
                f"{self._data[CONF_SYSTEM_TYPE]}@{self._data[CONF_PORT]}"
            )
            self._abort_if_unique_id_configured()
            return await self.async_step_devices()
        return self.async_show_form(step_id="user", data_schema=_user_schema())

    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                load_names: dict[str, str] = {}
                scene_names: dict[str, str] = {}
                switch_names: dict[str, str] = {}
                load_ids: set[int] = set()
                scene_ids: set[int] = set()
                switch_ids: set[int] = set()
                button_pairs: set[tuple[int, int]] = set()  # JetStream (device, button)
                nondimmable: set[int] = set()
                disabled: set[int] = set()
                jts_duplicates: dict[int, tuple[str, ...]] = {}
                elg_cfg = None

                import_text = user_input.get("elg_text", "").strip()
                is_jetstream = self._data[CONF_SYSTEM_TYPE] == SYSTEM_JETSTREAM
                if import_text and is_jetstream:
                    # JetStream uses the .jts (XML) parser. Route by the selected
                    # system type, not by sniffing the content, so a BOM-prefixed
                    # file or wrong-format paste fails cleanly instead of being
                    # parsed by the wrong parser. Every .jts device is real (no
                    # phantom slots), so all are created and enabled.
                    jts = parse_jts(import_text)
                    if not jts.loads and not jts.scenes:
                        raise ValueError("unrecognized import text")
                    jts_duplicates = jts.duplicates
                    if jts.macs:
                        self._data[CONF_UNIT_MACS] = {
                            str(idx): mac for idx, mac in sorted(jts.macs.items())
                        }
                    if jts.button_targets:
                        self._data[CONF_BUTTON_TARGETS] = stored_targets(
                            jts.button_targets
                        )
                    for idx, name in jts.loads.items():
                        load_ids.add(idx)
                        if name:
                            load_names[str(idx)] = name
                        if not jts.dimmable.get(idx, True):
                            nondimmable.add(idx)
                    for idx, name in jts.scenes.items():
                        scene_ids.add(idx)
                        if name:
                            scene_names[str(idx)] = name
                    # Configured keypad buttons -> button switch entities.
                    for (dev, btn), label in jts.buttons.items():
                        button_pairs.add((dev, btn))
                        if label:
                            switch_names[f"{dev:03d}.{btn:02d}"] = label
                elif import_text:
                    # Elegance (and reserved eLite) use the .elg INI parser.
                    cfg = elg_cfg = parse_elg(import_text)
                    if not cfg.loads and not cfg.scenes:
                        # Non-empty paste that yielded nothing: not a recognized
                        # Elegance .elg file or the wrong file. Tell the user
                        # rather than silently importing zero devices.
                        raise ValueError("unrecognized import text")
                    # A .elg lists all 192 load slots, most unnamed/unused. Create
                    # only loads that are named OR referenced by a scene/keypad
                    # button; skip the phantom defaults. Named loads are enabled.
                    # A used-but-unnamed load is enabled when its Load Report
                    # is on (Home Assistant will see it change), otherwise
                    # created disabled-by-default so it can be turned on in
                    # HA's UI without a re-import.
                    named = {idx for idx, name in cfg.loads.items() if name}
                    used = named | (cfg.referenced_loads & set(cfg.loads))
                    for idx in used:
                        load_ids.add(idx)
                        name = cfg.loads.get(idx, "")
                        if name:
                            load_names[str(idx)] = name
                        elif cfg.load_report.get(idx) is not True:
                            disabled.add(idx)
                        if not cfg.dimmable.get(idx, True):
                            nondimmable.add(idx)
                    for idx, name in cfg.scenes.items():
                        scene_ids.add(idx)
                        if name:
                            scene_names[str(idx)] = name
                    # Named keypad buttons -> switch entities. The
                    # [letter][number] -> global switch index mapping is
                    # (letter-'A')*24 + number (see parsers.elg._named_switches),
                    # confirmed against a real install.
                    for idx, name in cfg.switches.items():
                        switch_ids.add(idx)
                        switch_names[str(idx)] = name

                # IDs typed by hand are explicit intent: always created enabled.
                csv_loads = set(parse_csv_ids(user_input.get("load_ids_csv", "")))
                load_ids.update(csv_loads)
                disabled -= csv_loads
                scene_ids.update(parse_csv_ids(user_input.get("scene_ids_csv", "")))
                switch_ids.update(parse_csv_ids(user_input.get("switch_ids_csv", "")))

                # Optional one-time discovery scan of JetStream device names.
                if (
                    user_input.get("scan_jetstream")
                    and self._data[CONF_SYSTEM_TYPE] == SYSTEM_JETSTREAM
                ):
                    for idx, name in (await self._scan_jetstream_names()).items():
                        load_ids.add(idx)
                        load_names[str(idx)] = name

                system_type = self._data[CONF_SYSTEM_TYPE]
                _check_range("load", load_ids, system_type)
                _check_range("scene", scene_ids, system_type)
                _check_range("switch", switch_ids, system_type)

                self._data[CONF_LOAD_IDS] = sorted(load_ids)
                if disabled:
                    self._data[CONF_DISABLED_LOADS] = sorted(disabled)
                self._data[CONF_SCENE_IDS] = sorted(scene_ids)
                if self._data[CONF_SYSTEM_TYPE] == SYSTEM_JETSTREAM:
                    # Buttons from the .jts plus any hand-entered device IDs
                    # (which default to button 1).
                    button_pairs |= {(idx, 1) for idx in switch_ids}
                    # Validate button device numbers explicitly against the
                    # switch bound (don't rely on it equalling the load bound).
                    _check_range("switch", {d for d, _ in button_pairs}, system_type)
                    self._data[CONF_BUTTON_IDS] = [list(p) for p in sorted(button_pairs)]
                else:
                    self._data[CONF_SWITCH_IDS] = sorted(switch_ids)
                    if elg_cfg is not None:
                        self._data.update(
                            stored_reporting(elg_cfg, load_ids, switch_ids)
                        )

                if load_names:
                    self._options[OPT_LOAD_NAMES] = load_names
                if scene_names:
                    self._options[OPT_SCENE_NAMES] = scene_names
                if switch_names:
                    self._options[OPT_SWITCH_NAMES] = switch_names
                # Only record loads we're actually exposing as on/off.
                nondimmable &= load_ids
                if nondimmable:
                    self._options[OPT_NONDIMMABLE_LOADS] = sorted(nondimmable)

                title = f"Centralite {SYSTEM_LABELS[self._data[CONF_SYSTEM_TYPE]]}"
                # New installs start on one device per JetStream unit, or per
                # Elegance load. Only an existing entry is ever on the old layout.
                self._data[CONF_TOPOLOGY] = TOPOLOGY_PER_DEVICE
                # Only once nothing else can reject the import.
                self._report_duplicate_device_ids(jts_duplicates)
                notice = self._elegance_reporting_notice()
                if notice is not None:
                    return self.async_create_entry(
                        title=title,
                        data=self._data,
                        options=self._options,
                        description="elegance_reporting",
                        description_placeholders=notice,
                    )
                return self.async_create_entry(
                    title=title, data=self._data, options=self._options
                )
            except _ScanError:
                _LOGGER.warning("JetStream device scan failed", exc_info=True)
                errors["base"] = "scan_failed"
            except _IdRangeError:
                _LOGGER.warning("Import rejected: ID out of range", exc_info=True)
                errors["base"] = "ids_out_of_range"
            except ValueError:
                _LOGGER.exception("Import failed")
                errors["base"] = "import_failed"

        return self.async_show_form(
            step_id="devices",
            data_schema=_import_schema(self._data[CONF_SYSTEM_TYPE]),
            errors=errors,
            description_placeholders={
                "system": SYSTEM_LABELS[self._data[CONF_SYSTEM_TYPE]],
            },
        )

    def _report_duplicate_device_ids(
        self,
        duplicates: dict[int, tuple[str, ...]],
        entry: ConfigEntry | None = None,
    ) -> None:
        """Tell the user about Device IDs shared by several .jts records.

        Not an error: a Device ID is one address on the bridge, so one record
        was imported per ID. But the other record is a real device that Home
        Assistant cannot reach, which the user can only fix in JetStream
        Designer — so say which IDs and which names, as a Repairs notice that
        survives restarts, plus a log line.
        """
        unique_id = entry.unique_id if entry is not None else self.unique_id
        issue_id = f"jts_duplicate_ids_{unique_id}"
        if not duplicates:
            # A clean re-import for the same bridge clears an earlier notice.
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
            return

        def label(name: str) -> str:
            return f'"{name}"' if name else "(unnamed)"

        lines = []
        for idx, names in sorted(duplicates.items()):
            kept, *dropped = names
            lines.append(
                f"- Device ID {idx}: imported {label(kept)}; "
                f"not imported: {', '.join(label(n) for n in dropped)}"
            )
        _LOGGER.warning(
            "The .jts file uses these Device IDs more than once; one record "
            "per ID was imported:\n%s",
            "\n".join(lines),
        )
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            is_persistent=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key="jts_duplicate_ids",
            translation_placeholders={
                "count": str(len(duplicates)),
                "details": "\n".join(lines),
            },
        )

    async def _scan_jetstream_names(self) -> dict[int, str]:
        """Open a temporary connection and discover device names via ^N.

        Runs only during setup (never on every boot) and can take up to a
        minute, since unconfigured device slots are silent and time out. Raises
        _ScanError if the bridge can't be reached.
        """
        protocol = JetStreamProtocol(
            self._data[CONF_PORT], baudrate=self._data[CONF_BAUD]
        )
        try:
            # Bound the open so a present-but-unresponsive adapter can't hang
            # the config flow forever.
            await asyncio.wait_for(protocol.connect(), timeout=10)
        except Exception as exc:  # serial failure or timeout opening the bridge
            await protocol.disconnect()  # close a partially-opened transport
            raise _ScanError(str(exc) or "timed out opening the bridge") from exc
        try:
            return await protocol.scan_device_names()
        except Exception as exc:
            # Includes a mid-scan disconnect (ProtocolError) — surface it as the
            # clean scan_failed form error instead of crashing the flow.
            raise _ScanError(str(exc) or "device scan failed") from exc
        finally:
            await protocol.disconnect()

    # --- Reconfigure: re-read the JetStream project file --------------------

    def _elegance_reporting_notice(self) -> dict[str, str] | None:
        """Placeholders naming what will not report, or None when all will."""
        gaps = reporting_gaps(self._data)
        if not gaps.silent_inputs and not gaps.silent_loads:
            return None
        return reporting_placeholders(gaps, self._options)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Paste the project file again; nothing changes until confirmed."""
        entry = self._get_reconfigure_entry()
        if entry.data.get(CONF_SYSTEM_TYPE) == SYSTEM_ELEGANCE:
            if not is_per_load(entry.data):
                # Like JetStream: the old layout gets no new features.
                return self.async_abort(reason="reconfigure_elg_needs_new_layout")
            return await self.async_step_reconfigure_elg()
        if entry.data.get(CONF_SYSTEM_TYPE) != SYSTEM_JETSTREAM:
            return self.async_abort(reason="reconfigure_jetstream_only")
        if not is_per_device(entry.data):
            # Re-keying moved units and per-button data are built on the
            # per-device layout only; the old layout gets no new features.
            return self.async_abort(reason="reconfigure_needs_new_layout")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                jts = parse_jts(user_input.get("jts_text", "").strip())
                if not jts.loads and not jts.scenes:
                    raise ValueError("no devices or scenes in the file")
            except ValueError:
                errors["base"] = "jts_unreadable"
            else:
                self._reimport = (jts, compare(entry.data, entry.options, jts))
                return await self.async_step_reimport_confirm()
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {vol.Required("jts_text"): _MULTILINE_SELECTOR}
            ),
            errors=errors,
        )

    async def async_step_reimport_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show every difference; apply only what is confirmed."""
        from .jetstream_devices import DeviceEditError, unit_name
        from .unit_registry import (
            async_rekey_units,
            async_remove_scene_row,
            async_remove_unit_rows,
        )

        entry = self._get_reconfigure_entry()
        if self._reimport is None:
            return await self.async_step_reconfigure()
        jts, diff = self._reimport
        options = entry.options
        scene_names = options.get(OPT_SCENE_NAMES, {})

        def unit(idx: int, name: str | None = None) -> str:
            shown = name if name is not None else unit_name(options, idx)
            return f"{idx:03d} {shown or ''}".strip()

        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input.get("confirm"):
                errors["confirm"] = "confirm_required"
            else:
                remove_units = {int(i) for i in user_input.get("remove_units", [])}
                remove_scenes = {int(i) for i in user_input.get("remove_scenes", [])}
                try:
                    data, new_options = apply_comparison(
                        entry.data,
                        options,
                        jts,
                        diff,
                        remove_units=remove_units,
                        remove_scenes=remove_scenes,
                        skip_units={int(i) for i in user_input.get("skip_units", [])},
                        skip_scenes={
                            int(i) for i in user_input.get("skip_scenes", [])
                        },
                        take_names=bool(user_input.get("take_names")),
                    )
                except DeviceEditError as err:
                    errors["base"] = err.code
                else:
                    for idx in remove_units:
                        async_remove_unit_rows(self.hass, entry, idx)
                    for idx in remove_scenes:
                        async_remove_scene_row(self.hass, entry, idx)
                    async_rekey_units(self.hass, entry, dict(diff.moved))
                    self._report_duplicate_device_ids(jts.duplicates, entry)
                    # One update; the entry's own listener reloads it once.
                    self.hass.config_entries.async_update_entry(
                        entry, data=data, options=new_options
                    )
                    return self.async_abort(reason="reconfigure_successful")

        schema: dict[Any, Any] = {}
        if diff.new_units:
            schema[vol.Optional("skip_units", default=[])] = SelectSelector(
                SelectSelectorConfig(
                    options=[
                        {"value": str(idx), "label": unit(idx, jts.loads.get(idx, ""))}
                        for idx in diff.new_units
                    ],
                    multiple=True,
                )
            )
        if diff.new_scenes:
            schema[vol.Optional("skip_scenes", default=[])] = SelectSelector(
                SelectSelectorConfig(
                    options=[
                        {
                            "value": str(idx),
                            "label": f"{idx:03d} {jts.scenes.get(idx, '')}".strip(),
                        }
                        for idx in diff.new_scenes
                    ],
                    multiple=True,
                )
            )
        if diff.missing_units:
            schema[vol.Optional("remove_units", default=[])] = SelectSelector(
                SelectSelectorConfig(
                    options=[
                        {"value": str(idx), "label": unit(idx)}
                        for idx in diff.missing_units
                    ],
                    multiple=True,
                )
            )
        if diff.missing_scenes:
            schema[vol.Optional("remove_scenes", default=[])] = SelectSelector(
                SelectSelectorConfig(
                    options=[
                        {
                            "value": str(idx),
                            "label": f"{idx:03d} {scene_names.get(str(idx), '')}".strip(),
                        }
                        for idx in diff.missing_scenes
                    ],
                    multiple=True,
                )
            )
        if diff.renamed:
            schema[vol.Optional("take_names", default=False)] = BooleanSelector()
        schema[vol.Required("confirm", default=False)] = BooleanSelector()

        blocked = {old for old, _ in diff.blocked}
        return self.async_show_form(
            step_id="reimport_confirm",
            data_schema=vol.Schema(schema),
            errors=errors,
            description_placeholders={
                "moved": _markdown_list(
                    [
                        f"{old:03d} \u2192 {new:03d} {unit_name(options, old) or ''}".strip()
                        + (" (*)" if old in blocked else "")
                        for old, new in diff.moved
                    ]
                ),
                "new": _markdown_list(
                    [unit(idx, jts.loads.get(idx, "")) for idx in diff.new_units]
                ),
                "missing": _markdown_list([unit(idx) for idx in diff.missing_units]),
                "renamed": _markdown_list(
                    [f"{idx:03d}: {old} \u2192 {new}" for idx, old, new in diff.renamed]
                ),
                "type_changed": _markdown_list(
                    [
                        unit(idx, jts.loads.get(idx, ""))
                        for idx in sorted(
                            set(diff.type_changed)
                            | {device for device, _ in diff.new_buttons}
                        )
                    ]
                ),
                "new_scenes": _markdown_list(
                    [
                        f"{idx:03d} {jts.scenes.get(idx, '')}".strip()
                        for idx in diff.new_scenes
                    ]
                ),
                "missing_scenes": _markdown_list(
                    [
                        f"{idx:03d} {scene_names.get(str(idx), '')}".strip()
                        for idx in diff.missing_scenes
                    ]
                ),
                "unchanged": str(diff.unchanged),
                # Shown only when a device is marked; empty otherwise.
                "blocked_note": f"\n\n{_BLOCKED_NOTE}" if diff.blocked else "",
            },
        )

    # --- Reconfigure: re-read the Elegance .elg ------------------------------

    async def async_step_reconfigure_elg(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Paste the .elg again; nothing changes until confirmed."""
        from .elegance_reimport import compare as compare_elg

        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            cfg = parse_elg(user_input.get("elg_text", "").strip())
            if not cfg.loads and not cfg.scenes:
                errors["base"] = "elg_unreadable"
            else:
                self._reimport_elg = (
                    cfg,
                    compare_elg(entry.data, entry.options, cfg),
                )
                return await self.async_step_reimport_elg_confirm()
        return self.async_show_form(
            step_id="reconfigure_elg",
            data_schema=vol.Schema({vol.Required("elg_text"): _MULTILINE_SELECTOR}),
            errors=errors,
        )

    async def async_step_reimport_elg_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show every difference; apply only what is confirmed."""
        from .elegance_reimport import apply as apply_elg
        from .unit_registry import (
            async_enable_reporting_loads,
            async_remove_input_rows,
            async_remove_load_rows,
            async_remove_scene_row,
        )

        entry = self._get_reconfigure_entry()
        if self._reimport_elg is None:
            return await self.async_step_reconfigure_elg()
        cfg, diff = self._reimport_elg
        options = entry.options
        held = {
            "load": options.get(OPT_LOAD_NAMES, {}),
            "input": options.get(OPT_SWITCH_NAMES, {}),
            "scene": options.get(OPT_SCENE_NAMES, {}),
        }

        def label(kind: str, idx: int, name: str | None = None) -> str:
            shown = name if name is not None else held[kind].get(str(idx), "")
            number = input_label(idx) if kind == "input" else f"{idx:03d}"
            return f"{number} {shown or ''}".strip()

        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input.get("confirm"):
                errors["confirm"] = "confirm_required"
            else:

                def picked(key: str) -> set[int]:
                    return {int(i) for i in user_input.get(key, [])}

                data, new_options = apply_elg(
                    entry.data,
                    options,
                    cfg,
                    diff,
                    skip_loads=picked("skip_loads"),
                    skip_inputs=picked("skip_inputs"),
                    skip_scenes=picked("skip_scenes"),
                    remove_loads=picked("remove_loads"),
                    remove_inputs=picked("remove_inputs"),
                    remove_scenes=picked("remove_scenes"),
                    take_names=bool(user_input.get("take_names")),
                )
                for idx in picked("remove_loads") & set(diff.missing_loads):
                    async_remove_load_rows(self.hass, entry, idx)
                for idx in picked("remove_inputs") & set(diff.missing_inputs):
                    async_remove_input_rows(self.hass, entry, idx)
                for idx in picked("remove_scenes") & set(diff.missing_scenes):
                    async_remove_scene_row(self.hass, entry, idx)
                # A load the import held back because it did not report, and
                # which now does (or now has a name).
                async_enable_reporting_loads(
                    self.hass,
                    entry,
                    set(entry.data.get(CONF_DISABLED_LOADS, []))
                    - set(data.get(CONF_DISABLED_LOADS, [])),
                )
                # One update; the entry's own listener reloads it once.
                self.hass.config_entries.async_update_entry(
                    entry, data=data, options=new_options
                )
                return self.async_abort(reason="reconfigure_successful")

        file_names = {"load": cfg.loads, "input": cfg.switches, "scene": cfg.scenes}
        schema: dict[Any, Any] = {}
        for key, kind, items, from_file in (
            ("skip_loads", "load", diff.new_loads, True),
            ("skip_inputs", "input", diff.new_inputs, True),
            ("skip_scenes", "scene", diff.new_scenes, True),
            ("remove_loads", "load", diff.missing_loads, False),
            ("remove_inputs", "input", diff.missing_inputs, False),
            ("remove_scenes", "scene", diff.missing_scenes, False),
        ):
            if not items:
                continue
            schema[vol.Optional(key, default=[])] = SelectSelector(
                SelectSelectorConfig(
                    options=[
                        {
                            "value": str(idx),
                            "label": label(
                                kind,
                                idx,
                                file_names[kind].get(idx, "") if from_file else None,
                            ),
                        }
                        for idx in items
                    ],
                    multiple=True,
                )
            )
        if diff.renamed:
            schema[vol.Optional("take_names", default=False)] = BooleanSelector()
        schema[vol.Required("confirm", default=False)] = BooleanSelector()

        # What would not report with everything offered accepted and nothing
        # removed: the fullest list the user could end up with.
        full_data, full_options = apply_elg(entry.data, options, cfg, diff)
        silent = reporting_placeholders(reporting_gaps(full_data), full_options)

        def listed(kind: str, items: list[int], *, from_file: bool) -> str:
            return _markdown_list(
                [
                    label(kind, i, file_names[kind].get(i, "") if from_file else None)
                    for i in items
                ]
            )

        return self.async_show_form(
            step_id="reimport_elg_confirm",
            data_schema=vol.Schema(schema),
            errors=errors,
            description_placeholders={
                "new_loads": listed("load", diff.new_loads, from_file=True),
                "new_inputs": listed("input", diff.new_inputs, from_file=True),
                "new_scenes": listed("scene", diff.new_scenes, from_file=True),
                "missing_loads": listed("load", diff.missing_loads, from_file=False),
                "missing_inputs": listed("input", diff.missing_inputs, from_file=False),
                "missing_scenes": listed("scene", diff.missing_scenes, from_file=False),
                "renamed": _markdown_list(
                    [
                        f"{label(kind, idx, '')}: {old or NONE_MARK} \u2192 {new}"
                        for kind, idx, old, new in diff.renamed
                    ]
                ),
                "dimmer_changed": listed("load", diff.dimmer_changed, from_file=False),
                "silent_inputs": silent["inputs"],
                "silent_loads": silent["loads"],
                "unchanged": str(diff.unchanged),
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return CentraliteOptionsFlow()


def _markdown_list(items: list[str]) -> str:
    """A bulleted list for a flow description, or a dash when it is empty.

    Flow descriptions are rendered as Markdown. An empty list must not be a
    lone hyphen: under a line of text that turns the line into a heading. The
    em dash is plain text and needs no translation.
    """
    return "\n".join(f"- {item}" for item in items) if items else "\u2014"


class CentraliteOptionsFlow(OptionsFlow):
    """Settings, plus moving a JetStream entry to one device per unit.

    `self.config_entry` is provided by Home Assistant; assigning it here (as
    older code did) raises on HA 2024.11+ where it became a read-only property.
    """

    def __init__(self) -> None:
        super().__init__()
        self._pending: list[DeviceAddition] = []
        # What the remove steps are about to delete: (kind, numbers).
        self._removing: tuple[str, tuple[int, ...]] | None = None
        self._changing: int | None = None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        data = self.config_entry.data
        if user_input is None and data.get(CONF_SYSTEM_TYPE) == SYSTEM_JETSTREAM:
            if is_per_device(data):
                return self.async_show_menu(
                    step_id="init",
                    menu_options=[
                        "settings",
                        "add_device",
                        "add_batch",
                        "change_device",
                        "change_id",
                        "buttons",
                        "remove_device",
                        "remove_button",
                        "remove_scene",
                    ],
                )
            # A JetStream entry still on the single-bridge layout can move to
            # one device per unit from here. Devices are edited after the move.
            return self.async_show_menu(
                step_id="init", menu_options=["settings", "organize"]
            )
        if (
            user_input is None
            and data.get(CONF_SYSTEM_TYPE) == SYSTEM_ELEGANCE
            and not is_per_load(data)
        ):
            # An Elegance entry still on the single panel device can move to
            # one device per load from here.
            return self.async_show_menu(
                step_id="init", menu_options=["settings", "organize_loads"]
            )
        if user_input is None and is_per_load(data):
            return self.async_show_menu(
                step_id="init", menu_options=["settings", "inputs"]
            )
        return await self._settings_form("init", user_input)

    # --- Adding, changing and removing JetStream devices -------------------

    def _save_devices(
        self,
        data: dict[str, Any],
        options: dict[str, Any],
        additions: list[DeviceAddition] | None = None,
    ) -> ConfigFlowResult:
        """Store new data and options; the entry's listener reloads it once."""
        from homeassistant.helpers import entity_registry as er

        entry = self.config_entry
        registry = er.async_get(self.hass)
        for addition in additions or []:
            # Asking for a load by ID also switches on a light the import had
            # created disabled. A light the user disabled is left alone.
            entity_id = registry.async_get_entity_id(
                "light", DOMAIN, f"{entry.entry_id}_load_{addition.device_id:03d}"
            )
            row = registry.async_get(entity_id) if entity_id else None
            if (
                row is not None
                and addition.device_type != TYPE_KEYPAD
                and row.disabled_by is er.RegistryEntryDisabler.INTEGRATION
            ):
                registry.async_update_entity(row.entity_id, disabled_by=None)
        self.hass.config_entries.async_update_entry(entry, data=data, options=options)
        return self.async_create_entry(title="", data=options)

    async def async_step_add_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            addition = DeviceAddition(
                int(user_input["device_id"]),
                user_input["device_type"],
                frozenset(int(b) for b in user_input.get("buttons", [])),
                (user_input.get("name") or "").strip() or None,
            )
            try:
                merge_additions(
                    self.config_entry.data,
                    self.config_entry.options,
                    [*self._pending, addition],
                )
            except DeviceEditError as err:
                errors["base"] = err.code
            else:
                self._pending.append(addition)
                return await self.async_step_add_more()

        d = user_input or {}
        schema = vol.Schema(
            {
                vol.Required("device_id", default=d.get("device_id", 1)): NumberSelector(
                    NumberSelectorConfig(
                        min=1, max=MAX_DEVICE_ID, step=1, mode=NumberSelectorMode.BOX
                    )
                ),
                vol.Required(
                    "device_type", default=d.get("device_type", TYPE_DIMMER)
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=[TYPE_DIMMER, TYPE_SWITCH, TYPE_KEYPAD],
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key="device_type",
                    )
                ),
                vol.Optional("buttons", default=d.get("buttons", [])): SelectSelector(
                    SelectSelectorConfig(
                        options=["1", "2", "3"],
                        multiple=True,
                        translation_key="keypad_button",
                    )
                ),
                vol.Optional("name", default=d.get("name", "")): _PORT_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="add_device", data_schema=schema, errors=errors
        )

    async def async_step_add_more(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="add_more",
            menu_options=["add_device", "save_devices"],
            description_placeholders={
                "count": str(len(self._pending)),
                "ids": ", ".join(f"{a.device_id:03d}" for a in self._pending),
            },
        )

    async def async_step_save_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        try:
            data, options = merge_additions(
                self.config_entry.data, self.config_entry.options, self._pending
            )
        except DeviceEditError:
            return self.async_abort(reason="device_list_changed")
        return self._save_devices(data, options, self._pending)

    async def async_step_add_batch(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        line = ""
        if user_input is not None:
            try:
                additions = parse_batch(user_input.get("batch", ""))
                data, options = merge_additions(
                    self.config_entry.data, self.config_entry.options, additions
                )
            except DeviceEditError as err:
                errors["batch"] = err.code
                line = str(err.line) if err.line else ""
            else:
                return self._save_devices(data, options, additions)

        schema = vol.Schema(
            {
                vol.Required(
                    "batch", default=(user_input or {}).get("batch", "")
                ): _MULTILINE_SELECTOR
            }
        )
        return self.async_show_form(
            step_id="add_batch",
            data_schema=schema,
            errors=errors,
            description_placeholders={"line": line},
        )

    def _device_options(self, addresses: list[int]) -> list[dict[str, str]]:
        """Dropdown entries: the address, plus the imported name when known."""
        options = self.config_entry.options
        return [
            {
                "value": str(idx),
                "label": f"{idx:03d} {unit_name(options, idx) or ''}".strip(),
            }
            for idx in addresses
        ]

    async def async_step_change_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self.config_entry
        loads = sorted(entry.data.get(CONF_LOAD_IDS, []))
        if not loads:
            return self.async_abort(reason="no_devices")
        if user_input is not None:
            self._changing = int(user_input["device"])
            return await self.async_step_change_type()
        schema = vol.Schema(
            {
                vol.Required("device"): SelectSelector(
                    SelectSelectorConfig(
                        options=self._device_options(loads),
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                )
            }
        )
        return self.async_show_form(step_id="change_device", data_schema=schema)

    async def async_step_change_id(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Follow a unit to a new Device ID, keeping its entities."""
        from .unit_registry import async_rekey_units

        entry = self.config_entry
        addresses = unit_addresses(entry.data)
        if not addresses:
            return self.async_abort(reason="no_devices")
        errors: dict[str, str] = {}
        if user_input is not None:
            old, new = int(user_input["device"]), int(user_input["new_id"])
            if old == new:
                errors["new_id"] = "id_unchanged"
            else:
                try:
                    data, options = move_ids(entry.data, entry.options, {old: new})
                except DeviceEditError as err:
                    errors["new_id"] = err.code
                else:
                    async_rekey_units(self.hass, entry, {old: new})
                    return self._save_devices(data, options)

        d = user_input or {}
        device_field = (
            vol.Required("device", default=d["device"])
            if "device" in d
            else vol.Required("device")
        )
        schema = vol.Schema(
            {
                device_field: SelectSelector(
                    SelectSelectorConfig(
                        options=self._device_options(addresses),
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required("new_id", default=d.get("new_id", 1)): NumberSelector(
                    NumberSelectorConfig(
                        min=1, max=MAX_DEVICE_ID, step=1, mode=NumberSelectorMode.BOX
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="change_id", data_schema=schema, errors=errors
        )

    async def async_step_change_type(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self.config_entry
        idx = self._changing
        if idx is None:
            return await self.async_step_change_device()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                options = change_load_type(
                    entry.data,
                    entry.options,
                    idx,
                    dimmable=user_input["device_type"] == TYPE_DIMMER,
                )
            except DeviceEditError as err:
                errors["base"] = err.code
            else:
                return self.async_create_entry(title="", data=options)

        # Start on what the light is now, so an unread submit changes nothing.
        current = (
            TYPE_SWITCH
            if idx in entry.options.get(OPT_NONDIMMABLE_LOADS, [])
            else TYPE_DIMMER
        )
        schema = vol.Schema(
            {
                vol.Required("device_type", default=current): SelectSelector(
                    SelectSelectorConfig(
                        options=[TYPE_DIMMER, TYPE_SWITCH],
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key="device_type",
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="change_type",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "device": f"{idx:03d} {unit_name(entry.options, idx) or ''}".strip()
            },
        )

    def _pick_to_remove(
        self,
        step_id: str,
        field: str,
        kind: str,
        choices: list[tuple[str, str]],
    ) -> ConfigFlowResult:
        """One dropdown of things that can be removed; empty aborts."""
        if not choices:
            return self.async_abort(reason="nothing_to_remove")
        schema = vol.Schema(
            {
                vol.Required(field): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            {"value": value, "label": label}
                            for value, label in choices
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                )
            }
        )
        return self.async_show_form(step_id=step_id, data_schema=schema)

    async def async_step_remove_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._removing = ("unit", (int(user_input["device"]),))
            return await self.async_step_remove_confirm()
        addresses = unit_addresses(self.config_entry.data)
        return self._pick_to_remove(
            "remove_device",
            "device",
            "unit",
            [(o["value"], o["label"]) for o in self._device_options(addresses)],
        )

    async def async_step_buttons(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Read-only list of what each keypad button controls."""
        if user_input is not None:
            return await self.async_step_init()
        entry = self.config_entry
        by_device: dict[int, list[int]] = {}
        for pair in entry.data.get(CONF_BUTTON_IDS, []):
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                by_device.setdefault(pair[0], []).append(pair[1])
        if not by_device:
            return self.async_abort(reason="no_buttons")
        blocks = []
        for idx in sorted(by_device):
            title = f"{idx:03d} {unit_name(entry.options, idx) or ''}".strip()
            lines = [
                f"- Button {button}: "
                + (describe_button(entry.data, entry.options, idx, button) or "\u2014")
                for button in sorted(by_device[idx])
            ]
            blocks.append(f"**{title}**\n\n" + "\n".join(lines))
        return self.async_show_form(
            step_id="buttons",
            data_schema=vol.Schema({}),
            description_placeholders={"buttons": "\n\n".join(blocks)},
        )

    async def async_step_inputs(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Read-only: each Elegance input's position and target, and scenes."""
        if user_input is not None:
            return await self.async_step_init()
        entry = self.config_entry
        rows = input_rows(entry.data, entry.options)

        def line(row: Any) -> str:
            head = f"{row.label} {row.name}".strip()
            if row.kind is None:
                return head
            return f"{head} \u2192 {row.number:03d} {row.target_name}".strip()

        silent = reporting_placeholders(reporting_gaps(entry.data), entry.options)
        scene_names = entry.options.get(OPT_SCENE_NAMES, {})
        return self.async_show_form(
            step_id="inputs",
            data_schema=vol.Schema({}),
            description_placeholders={
                "to_loads": _markdown_list([line(r) for r in rows if r.kind == "L"]),
                "to_scenes": _markdown_list([line(r) for r in rows if r.kind == "S"]),
                "unknown": _markdown_list([line(r) for r in rows if r.kind is None]),
                "silent_inputs": silent["inputs"],
                "silent_loads": silent["loads"],
                "scenes": _markdown_list(
                    [
                        f"{idx:03d} {scene_names.get(str(idx), '')}".strip()
                        for idx in sorted(entry.data.get(CONF_SCENE_IDS, []))
                    ]
                ),
            },
        )

    async def async_step_remove_button(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Stop exposing one keypad button; the rest of its device stays."""
        if user_input is not None:
            device, _, button = user_input["button"].partition(".")
            self._removing = ("button", (int(device), int(button)))
            return await self.async_step_remove_confirm()
        entry = self.config_entry
        pairs = sorted(
            (pair[0], pair[1])
            for pair in entry.data.get(CONF_BUTTON_IDS, [])
            if isinstance(pair, (list, tuple)) and len(pair) == 2
        )
        return self._pick_to_remove(
            "remove_button",
            "button",
            "button",
            [
                (
                    f"{idx}.{button}",
                    " \u00b7 ".join(
                        part
                        for part in (
                            f"{idx:03d} {unit_name(entry.options, idx) or ''}".strip(),
                            str(button),
                            describe_button(entry.data, entry.options, idx, button),
                        )
                        if part
                    ),
                )
                for idx, button in pairs
            ],
        )

    async def async_step_remove_scene(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._removing = ("scene", (int(user_input["scene"]),))
            return await self.async_step_remove_confirm()
        entry = self.config_entry
        names = entry.options.get(OPT_SCENE_NAMES, {})
        return self._pick_to_remove(
            "remove_scene",
            "scene",
            "scene",
            [
                (str(idx), f"{idx:03d} {names.get(str(idx), '')}".strip())
                for idx in sorted(entry.data.get(CONF_SCENE_IDS, []))
            ],
        )

    def _unit_entity_rows(self, idx: int) -> list[Any]:
        """Registry rows of every entity that belongs to one unit address."""
        from homeassistant.helpers import entity_registry as er

        entry = self.config_entry
        registry = er.async_get(self.hass)
        tails = (f"_load_{idx:03d}", f"_unit_id_{idx:03d}")
        marks = tuple(
            f"_button_{kind}_{idx:03d}_" for kind in ("event", "press", "hold")
        )
        return [
            row
            for row in er.async_entries_for_config_entry(registry, entry.entry_id)
            if row.platform == DOMAIN
            and (row.unique_id.endswith(tails) or any(m in row.unique_id for m in marks))
        ]

    def _removal_plan(
        self,
    ) -> tuple[str, list[Any], dict[str, Any], dict[str, Any], int | None]:
        """Label, entity rows, new data, new options and any unit that goes.

        Raises DeviceEditError when the thing is no longer configured.
        """
        from homeassistant.helpers import entity_registry as er

        entry = self.config_entry
        assert self._removing is not None
        kind, ids = self._removing
        registry = er.async_get(self.hass)
        rows = er.async_entries_for_config_entry(registry, entry.entry_id)

        if kind == "unit":
            (idx,) = ids
            data, options = remove_unit(entry.data, entry.options, idx)
            label = f"{idx:03d} {unit_name(entry.options, idx) or ''}".strip()
            return label, self._unit_entity_rows(idx), data, options, idx

        if kind == "button":
            idx, button = ids
            data, options = remove_button(entry.data, entry.options, idx, button)
            label = (
                f"{idx:03d} {unit_name(entry.options, idx) or ''}".strip()
                + f" \u00b7 {button}"
            )
            if idx not in unit_addresses(data):
                # A keypad's last button: nothing of the unit remains.
                return label, self._unit_entity_rows(idx), data, options, idx
            wanted = {
                f"{entry.entry_id}_button_{part}_{idx:03d}_{button:02d}"
                for part in ("event", "press", "hold")
            }
            doomed = [r for r in rows if r.platform == DOMAIN and r.unique_id in wanted]
            return label, doomed, data, options, None

        (idx,) = ids
        data, options = remove_scene(entry.data, entry.options, idx)
        name = entry.options.get(OPT_SCENE_NAMES, {}).get(str(idx), "")
        wanted_id = f"{entry.entry_id}_scene_{idx:03d}"
        doomed = [r for r in rows if r.platform == DOMAIN and r.unique_id == wanted_id]
        return f"{idx:03d} {name}".strip(), doomed, data, options, None

    async def async_step_remove_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show what will be deleted; delete only on an explicit yes."""
        from homeassistant.helpers import device_registry as dr
        from homeassistant.helpers import entity_registry as er

        from .jetstream_devices import unit_identifier

        entry = self.config_entry
        if self._removing is None:
            return self.async_abort(reason="device_list_changed")
        try:
            label, rows, data, options, gone_unit = self._removal_plan()
        except DeviceEditError:
            return self.async_abort(reason="device_list_changed")

        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get("confirm"):
                registry = er.async_get(self.hass)
                for row in rows:
                    registry.async_remove(row.entity_id)
                if gone_unit is not None:
                    dev_reg = dr.async_get(self.hass)
                    device = dev_reg.async_get_device_by_identifier(
                        unit_identifier(entry.entry_id, gone_unit), entry.entry_id
                    )
                    if device is not None:
                        dev_reg.async_remove_device(device.id)
                return self._save_devices(data, options)
            errors["confirm"] = "confirm_required"

        return self.async_show_form(
            step_id="remove_confirm",
            data_schema=vol.Schema(
                {vol.Required("confirm", default=False): BooleanSelector()}
            ),
            errors=errors,
            description_placeholders={
                "device": label,
                "entities": _markdown_list([row.entity_id for row in rows]),
            },
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._settings_form("settings", user_input)

    async def _settings_form(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        # The clock-sync toggle only applies to Elegance (JetStream has no
        # clock command), so only offer/persist it there.
        is_elegance = self.config_entry.data.get(CONF_SYSTEM_TYPE) == SYSTEM_ELEGANCE

        if user_input is not None:
            # Merge with existing options (preserving name dicts)
            merged = dict(self.config_entry.options)
            merged[OPT_POLL_INTERVAL] = int(user_input[OPT_POLL_INTERVAL])
            if is_elegance:
                merged[OPT_SYNC_CLOCK_ON_CONNECT] = bool(
                    user_input.get(OPT_SYNC_CLOCK_ON_CONNECT, False)
                )
            return self.async_create_entry(title="", data=merged)

        cur = self.config_entry.options
        schema_dict: dict[Any, Any] = {
            vol.Optional(
                OPT_POLL_INTERVAL,
                default=cur.get(OPT_POLL_INTERVAL, DEFAULT_POLL_INTERVAL),
            ): NumberSelector(
                NumberSelectorConfig(min=0, max=3600, step=1, mode=NumberSelectorMode.BOX)
            ),
        }
        if is_elegance:
            schema_dict[
                vol.Optional(
                    OPT_SYNC_CLOCK_ON_CONNECT,
                    default=cur.get(OPT_SYNC_CLOCK_ON_CONNECT, False),
                )
            ] = BooleanSelector()
        return self.async_show_form(step_id=step_id, data_schema=vol.Schema(schema_dict))

    async def async_step_organize(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Preview and confirm the move to one device per JetStream unit."""
        return await self._organize("organize", user_input)

    async def async_step_organize_loads(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Preview and confirm the move to one device per Elegance load."""
        return await self._organize("organize_loads", user_input)

    async def _organize(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        from .topology_migrate import (
            LIGHT_NAMES_FROM_FILE,
            LIGHT_NAMES_KEEP_MINE,
            async_prepare_units,
            async_settle_light_names,
            build_preview,
            renamed_light_names,
        )

        entry = self.config_entry
        # Elegance only: a load device holds one light, so a light's own
        # stored name is settled as part of the move. JetStream is as it was.
        per_load_move = step_id == "organize_loads"
        if entry.entry_id not in self.hass.data.get(DOMAIN, {}):
            return self.async_abort(reason="not_loaded")
        preview = build_preview(self.hass, entry)
        if preview.bridge_disabled:
            # Home Assistant re-derives "disabled by device" when an entity
            # changes device, which could switch entities back on.
            return self.async_abort(reason="bridge_disabled")

        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get("confirm"):
                async_prepare_units(self.hass, entry)
                if per_load_move:
                    async_settle_light_names(
                        self.hass,
                        entry,
                        user_input.get("light_names", LIGHT_NAMES_KEEP_MINE),
                    )
                # One data change; the entry's update listener reloads it once.
                self.hass.config_entries.async_update_entry(
                    entry, data={**entry.data, CONF_TOPOLOGY: TOPOLOGY_PER_DEVICE}
                )
                return self.async_create_entry(title="", data=dict(entry.options))
            errors["confirm"] = "confirm_required"

        schema: dict[Any, Any] = {}
        renamed = _markdown_list(preview.renamed_lights)
        if per_load_move:
            pairs = renamed_light_names(self.hass, entry)
            renamed = _markdown_list(pairs)
            if pairs:
                schema[
                    vol.Required("light_names", default=LIGHT_NAMES_KEEP_MINE)
                ] = SelectSelector(
                    SelectSelectorConfig(
                        options=[LIGHT_NAMES_KEEP_MINE, LIGHT_NAMES_FROM_FILE],
                        translation_key="light_names",
                        mode=SelectSelectorMode.LIST,
                    )
                )
        schema[vol.Required("confirm", default=False)] = BooleanSelector()
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema(schema),
            errors=errors,
            description_placeholders={
                "units": str(preview.units),
                "lights": str(preview.lights),
                "switches": str(len(preview.removed_switches)),
                "switch_list": _markdown_list(preview.removed_switches),
                "references": _markdown_list(preview.references),
                "renamed": renamed,
            },
        )
