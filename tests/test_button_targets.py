"""What each keypad button controls: read from the file, stored, and shown."""

from __future__ import annotations

import json
from unittest.mock import patch

from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.centralite.const import (
    CONF_BUTTON_IDS,
    CONF_LOAD_IDS,
    CONF_SCENE_IDS,
    CONF_SYSTEM_TYPE,
    DOMAIN,
    OPT_LOAD_NAMES,
    OPT_SCENE_NAMES,
    SYSTEM_JETSTREAM,
)
from custom_components.centralite.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.centralite.jetstream_buttons import (
    _UNIT_MACS,
    describe_button,
)
from custom_components.centralite.jetstream_devices import (
    CONF_BUTTON_TARGETS,
    CONF_TOPOLOGY,
    TOPOLOGY_PER_DEVICE,
    remove_button,
    remove_unit,
)
from custom_components.centralite.jetstream_reimport import (
    CONF_UNIT_MACS,
    apply_comparison,
    compare,
    move_ids,
)
from custom_components.centralite.parsers.jts import parse_jts

from .conftest import FakeProtocol

_JS = "custom_components.centralite.protocol.jetstream.JetStreamProtocol"

HALL = "DEA91C00006F0D00"
KEYPAD = "E73C1603006F0D00"
GONE = "0123456789ABCDEF"


def _action(code, remote=None):
    remote_xml = "" if remote is None else f"<RemoteID>{remote}</RemoteID>"
    return f"<BtnAction>{code}</BtnAction>{remote_xml}"


def _button(bid, tap=(0, None), hold=(0, None), double=(0, "0")):
    return (
        f"<Button><tap>{_action(*tap)}</tap>"
        f"<pressandhold>{_action(*hold)}</pressandhold>"
        f"<doubletap>{_action(*double)}</doubletap><ID>{bid}</ID></Button>"
    )


def _device(idx, name, mac, buttons):
    return (
        f"<Device><DeviceID>{idx}</DeviceID><Name>{name}</Name>"
        f"<EmberID>{mac}</EmberID><Dimmer>true</Dimmer>"
        "<SendThirdParty>true</SendThirdParty><Active>true</Active>"
        f"<buttonList>{''.join(buttons)}</buttonList></Device>"
    )


def _xml(night="&amp;H7"):
    return (
        "<GulfStreamCL><DeviceList>"
        + _device(8, "Hall", HALL.lower(), [_button(0, tap=(1, HALL), hold=(2, ""))])
        + _device(
            55,
            "Keypad",
            KEYPAD,
            [
                _button(0, tap=(1, KEYPAD), hold=(2, "")),
                _button(1, tap=(4, HALL), double=(4, GONE)),
                _button(2, tap=(7, night)),
                _button(3, tap=(4, HALL)),  # button 4: not addressable
            ],
        )
        + "</DeviceList><SceneList><Scene><ID>7</ID><Name>Night</Name></Scene>"
        "</SceneList></GulfStreamCL>"
    )


def test_the_storage_key_for_macs_is_the_reimport_one():
    assert _UNIT_MACS == CONF_UNIT_MACS


def test_parser_reads_each_buttons_targets():
    cfg = parse_jts(_xml())
    assert cfg.button_targets == {
        (8, 1): {"tap": f"mac:{HALL}"},
        (55, 1): {"tap": f"mac:{KEYPAD}"},
        (55, 2): {"tap": f"mac:{HALL}", "double_tap": f"mac:{GONE}"},
        (55, 3): {"tap": "scene:7"},
    }
    # A hold with an action but no target (dimming) is programmed, so the
    # button is imported, but there is nothing to record for it.
    assert set(cfg.buttons) == {(8, 1), (55, 1), (55, 2), (55, 3)}


def _stored():
    data = {
        CONF_SYSTEM_TYPE: SYSTEM_JETSTREAM,
        "port": "/dev/ttyUSB0",
        "baud": 19200,
        CONF_LOAD_IDS: [8, 55],
        CONF_BUTTON_IDS: [[8, 1], [55, 1], [55, 2], [55, 3]],
        CONF_SCENE_IDS: [7],
        CONF_TOPOLOGY: TOPOLOGY_PER_DEVICE,
        CONF_UNIT_MACS: {"8": HALL, "55": KEYPAD},
        CONF_BUTTON_TARGETS: {
            "008.01": {"tap": f"mac:{HALL}"},
            "055.01": {"tap": f"mac:{KEYPAD}"},
            "055.02": {"tap": f"mac:{HALL}", "double_tap": f"mac:{GONE}"},
            "055.03": {"tap": "scene:7"},
        },
    }
    options = {
        OPT_LOAD_NAMES: {"8": "Hall", "55": "Keypad"},
        OPT_SCENE_NAMES: {"7": "Night"},
    }
    return data, options


def test_describe_button():
    data, options = _stored()
    assert describe_button(data, options, 55, 1) == "this device"
    assert describe_button(data, options, 55, 3) == "scene 007 Night"
    assert describe_button(data, options, 55, 2) == (
        "tap: 008 Hall; double tap: a device that is not set up in Home Assistant"
    )
    assert describe_button(data, options, 55, 9) == ""
    assert describe_button({}, {}, 55, 1) == ""
    # The name is looked up when shown, so it follows the stored name and ID.
    options[OPT_LOAD_NAMES]["8"] = "East hall"
    moved, moved_options = move_ids(data, options, {8: 9})
    assert describe_button(moved, moved_options, 55, 2).startswith("tap: 009 East hall")
    data[CONF_SCENE_IDS] = []
    assert describe_button(data, options, 55, 3) == (
        "scene 007 Night (not set up in Home Assistant)"
    )


def test_targets_follow_a_renumbered_unit_and_leave_with_a_removed_one():
    data, options = _stored()
    moved, _ = move_ids(data, options, {55: 60})
    assert set(moved[CONF_BUTTON_TARGETS]) == {"008.01", "060.01", "060.02", "060.03"}

    less, _ = remove_button(data, options, 55, 2)
    assert "055.02" not in less[CONF_BUTTON_TARGETS]
    assert "055.03" in less[CONF_BUTTON_TARGETS]

    gone, _ = remove_unit(data, options, 55)
    assert set(gone[CONF_BUTTON_TARGETS]) == {"008.01"}


def test_a_reread_stores_targets_and_the_file_wins_for_devices_it_has():
    data, options = _stored()
    data.pop(CONF_BUTTON_TARGETS)  # an install from before targets were kept
    data[CONF_BUTTON_IDS].append([70, 1])  # added by hand; not in the file
    data[CONF_BUTTON_TARGETS] = {
        "070.01": {"tap": "scene:7"},
        "055.03": {"tap": "scene:9"},  # stale
        "008.01": {"hold": f"mac:{GONE}"},  # stale
    }
    file = parse_jts(_xml())
    new_data, _ = apply_comparison(data, options, file, compare(data, options, file))
    assert new_data[CONF_BUTTON_TARGETS] == {
        "008.01": {"tap": f"mac:{HALL}"},
        "055.01": {"tap": f"mac:{KEYPAD}"},
        "055.02": {"tap": f"mac:{HALL}", "double_tap": f"mac:{GONE}"},
        "055.03": {"tap": "scene:7"},
        "070.01": {"tap": "scene:7"},
    }


async def test_new_entry_stores_targets(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_SYSTEM_TYPE: SYSTEM_JETSTREAM, "port": "/dev/ttyUSB9", "baud": 19200},
    )
    with patch(_JS, return_value=FakeProtocol(supports_bulk=False, supports_scene_push=True)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"elg_text": _xml()}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_BUTTON_TARGETS]["055.03"] == {"tap": "scene:7"}
    assert set(result["data"][CONF_BUTTON_TARGETS]) == {
        "008.01", "055.01", "055.02", "055.03",
    }


async def test_lookup_page_remove_list_and_diagnostics(hass):
    data, options = _stored()
    entry = MockConfigEntry(
        domain=DOMAIN, data=data, options=options, title="JS",
        unique_id="jetstream@/dev/ttyUSB0",
    )
    entry.add_to_hass(hass)
    with patch(_JS, return_value=FakeProtocol(supports_bulk=False, supports_scene_push=True)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert "buttons" in result["menu_options"]
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "buttons"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "buttons"
        text = result["description_placeholders"]["buttons"]
        assert "**055 Keypad**" in text and "**008 Hall**" in text
        assert "- Button 1: this device" in text
        assert "- Button 3: scene 007 Night" in text
        assert "- Button 2: tap: 008 Hall; double tap:" in text
        assert not any(line.strip() == "-" for line in text.splitlines())
        # Closing the page changes nothing and goes back to the menu.
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {}
        )
        assert result["type"] is FlowResultType.MENU
        assert entry.data == data

        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "remove_button"}
        )
        labels = {
            option["value"]: option["label"]
            for option in result["data_schema"].schema["button"].config["options"]
        }
        assert labels["55.3"].endswith("scene 007 Night")
        assert labels["55.3"].startswith("055 Keypad")

        diag = await async_get_config_entry_diagnostics(hass, entry)
        json.dumps(diag)
        unit = next(u for u in diag["units"] if u["device_id"] == 55)
        assert unit["button_targets"] == {
            "1": "this device",
            "2": "tap: 008 Hall; double tap: a device that is not set up in Home Assistant",
            "3": "scene 007 Night",
        }
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def test_lookup_page_before_any_targets_are_stored(hass):
    data, options = _stored()
    data.pop(CONF_BUTTON_TARGETS)
    entry = MockConfigEntry(
        domain=DOMAIN, data=data, options=options, title="JS",
        unique_id="jetstream@/dev/ttyUSB0",
    )
    entry.add_to_hass(hass)
    with patch(_JS, return_value=FakeProtocol(supports_bulk=False, supports_scene_push=True)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "buttons"}
        )
        text = result["description_placeholders"]["buttons"]
        assert "- Button 3: \u2014" in text
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
