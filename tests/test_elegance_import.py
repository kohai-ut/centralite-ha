"""Slice 1 of the Elegance per-load design: what the .elg says about reporting
and what each input controls, kept at import."""

from custom_components.centralite.const import (
    CONF_DISABLED_LOADS,
    CONF_INPUT_SEND_ACTION,
    CONF_INPUT_TARGETS,
    CONF_LOAD_IDS,
    CONF_LOAD_REPORT_OFF,
    CONF_SWITCH_IDS,
    DOMAIN,
)
from custom_components.centralite.elegance_devices import (
    input_label,
    reporting_gaps,
)
from custom_components.centralite.parsers.elg import parse_elg

ELG = """\
[LOAD 005]
  NAME=Master Bath
  DIMMER=Y
  AUX2=YES
  AUX3=YES
[LOAD 007]
  NAME=
  DIMMER=N
  AUX3=YES
[LOAD 034]
  NAME=Mantle Outlet
  DIMMER=N
  AUX3=NO
[LOAD 096]
  NAME=
  DIMMER=N
  AUX3=NO
[SCENE 22- Upstairs ALL]
  LOAD_007- x
  LOAD_096- x
[B3]
  LOAD/SCENE=S
  #=22
  NAME=Front Entry - Upstairs ALL
  TOGGLE/CONTACT=Contact
  SENDACTION=False
  ACTIVE=1
[B22]
  LOAD/SCENE=L
  #=5
  NAME=Office - Recessed SW
  TOGGLE/CONTACT=Toggle
  SENDACTION=True
  ACTIVE=1
[C24]
  LOAD/SCENE=L
  #=5
  NAME=
  SENDACTION=True
  ACTIVE=1
"""


def test_parser_reads_send_action_for_every_input():
    cfg = parse_elg(ELG)
    # B3 = 27, B22 = 46, C24 = 72
    assert cfg.send_action == {27: False, 46: True, 72: True}


def test_parser_reads_input_targets():
    cfg = parse_elg(ELG)
    assert cfg.input_targets == {27: ("S", 22), 46: ("L", 5), 72: ("L", 5)}


def test_parser_reads_load_report():
    cfg = parse_elg(ELG)
    assert cfg.load_report == {5: True, 7: True, 34: False, 96: False}


def test_parser_load_report_absent_key_is_unknown():
    cfg = parse_elg("[LOAD 001]\n  NAME=Hall\n")
    assert cfg.load_report == {}


def test_parser_ignores_out_of_range_and_garbage_inputs():
    cfg = parse_elg("[A99]\n  SENDACTION=True\n  LOAD/SCENE=L\n  #=x\n[A1]\n  #=3\n")
    assert cfg.send_action == {}
    assert cfg.input_targets == {}


def test_input_label_matches_the_programming_software():
    assert input_label(46) == "B22 (46)"
    assert input_label(118) == "E22 (118)"
    assert input_label(1) == "A1 (1)"
    assert input_label(384) == "P24 (384)"


def test_reporting_gaps_lists_named_inputs_and_imported_loads_only():
    data = {
        CONF_SWITCH_IDS: [27, 46],
        CONF_LOAD_IDS: [5, 7, 34, 96],
        CONF_INPUT_SEND_ACTION: [46],
        CONF_LOAD_REPORT_OFF: [34, 96],
    }
    gaps = reporting_gaps(data)
    assert gaps.known is True
    assert gaps.silent_inputs == [27]
    assert gaps.silent_loads == [34, 96]


def test_reporting_gaps_unknown_for_an_entry_from_before_this_release():
    gaps = reporting_gaps({CONF_SWITCH_IDS: [27], CONF_LOAD_IDS: [5]})
    assert gaps.known is False
    assert gaps.silent_inputs == []
    assert gaps.silent_loads == []


async def _import(hass, elg, **extra):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"system_type": "elegance", "port": "/dev/ttyUSB0", "baud": 19200},
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "elg_text": elg,
            "load_ids_csv": "",
            "scene_ids_csv": "",
            "switch_ids_csv": "",
            **extra,
        },
    )


async def test_import_stores_reporting_and_targets(hass):
    result = await _import(hass, ELG)
    assert result["type"] == "create_entry"
    data = result["data"]
    assert data[CONF_SWITCH_IDS] == [27, 46]
    assert data[CONF_INPUT_SEND_ACTION] == [46]
    # Only the imported (named) inputs are kept.
    assert data[CONF_INPUT_TARGETS] == {"27": ["S", 22], "46": ["L", 5]}
    assert data[CONF_LOAD_REPORT_OFF] == [34, 96]


async def test_unnamed_load_is_enabled_when_it_reports_and_disabled_when_not(hass):
    result = await _import(hass, ELG)
    data = result["data"]
    assert data[CONF_LOAD_IDS] == [5, 7, 34, 96]
    # 007 is unnamed but has Load Report on: enabled. 096 has it off: disabled.
    assert data[CONF_DISABLED_LOADS] == [96]


async def test_import_tells_the_user_what_will_not_report(hass):
    result = await _import(hass, ELG)
    assert result["description"] == "elegance_reporting"
    ph = result["description_placeholders"]
    assert "B3 (27) Front Entry - Upstairs ALL" in ph["inputs"]
    assert "B22" not in ph["inputs"]
    assert "034 Mantle Outlet" in ph["loads"]
    assert "096" in ph["loads"]


async def test_import_with_everything_reporting_has_no_notice(hass):
    elg = "[LOAD 001]\n  NAME=Hall\n  AUX3=YES\n[A1]\n  NAME=Hall SW\n  SENDACTION=True\n"
    result = await _import(hass, elg)
    assert result.get("description") is None
    assert result["data"][CONF_INPUT_SEND_ACTION] == [1]
    assert result["data"][CONF_LOAD_REPORT_OFF] == []


async def test_typed_ids_without_a_file_store_nothing_about_reporting(hass):
    result = await _import(hass, "", load_ids_csv="1,2", switch_ids_csv="10")
    assert CONF_INPUT_SEND_ACTION not in result["data"]
    assert CONF_LOAD_REPORT_OFF not in result["data"]
    assert CONF_INPUT_TARGETS not in result["data"]
