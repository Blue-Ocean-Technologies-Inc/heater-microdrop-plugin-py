# (C) Copyright 2024-2026 Blue Ocean Technologies, Inc., Toronto, ON
# All rights reserved.
#
# This software is provided without warranty under the terms of the AGPL-3.0
# license included in LICENSE and may be redistributed only under the
# conditions described in the aforementioned license. The license is also
# available online at https://www.gnu.org/licenses/agpl-3.0.txt
#
# Thanks for using Microdrop open source!

"""Hardware-free tests for the heater temperature protocol column."""

# Standard library imports.
import json

# Third-party imports.
import pytest

# Microdrop package imports.
import heater_protocol_controls.protocol_columns.temperature_column as tc_mod
from heater_controller.consts import (
    ENSURE_STREAM,
    PROTOCOL_SET_TEMPERATURE,
    TELEMETRY,
    TEMPERATURE_REACHED,
)
from heater_protocol_controls.consts import SET_TEMPERATURE_FIELD_ID
from heater_protocol_controls.plugin import HeaterProtocolControlsPlugin
from heater_protocol_controls.protocol_columns.temperature_column import (
    TemperatureCompoundModel,
    TemperatureHandler,
    TemperatureSetpointSpinBoxView,
    make_temperature_column,
)


class _Row:
    set_temperature = True
    target_temperature_c = 55.0
    tolerance_c = 1.5


class _Ctx:
    def __init__(self, preview=False):
        self.protocol = type("P", (), {"preview_mode": preview})()
        self.waited = None

    def wait_for(self, topic, timeout=None):
        self.waited = (topic, timeout)


class _TimedOutCtx(_Ctx):
    """The reached ack never arrives; ``telemetry`` is what the step's
    TELEMETRY mailbox collected during the wait (oldest first)."""

    def __init__(self, telemetry):
        super().__init__()
        self.telemetry = [json.dumps(packet) for packet in telemetry]

    def wait_for(self, topic, timeout=None):
        if topic == TELEMETRY and self.telemetry:
            return self.telemetry.pop(0)

        raise TimeoutError(f"Timed out waiting for a reply on {topic!r}.")


def _run_timed_out_step(monkeypatch, telemetry):
    monkeypatch.setattr(tc_mod, "publish_message", lambda topic, message: None)
    handler = TemperatureHandler()
    handler.ack_time_s = 120.0

    class _HotRow(_Row):
        target_temperature_c = 80.0
        tolerance_c = 1.0

    with pytest.raises(TimeoutError) as excinfo:
        handler.on_step(_HotRow(), _TimedOutCtx(telemetry))

    return excinfo.value


def test_timeout_reports_last_temperatures_against_band(monkeypatch):
    error = _run_timed_out_step(
        monkeypatch,
        [
            {"_frame": "PID_TEC1", "pid_temperature": 77.9},
            {"_frame": "TEMP", "temperatures": {"bath": 81.0}},
            {"_frame": "PID_TEC2", "pid_temperature": 80.2},
            {"_frame": "PID_TEC1", "pid_temperature": 78.7},
        ],
    )

    message = str(error)
    assert "The heater did not reach 80 ± 1 °C within 120 s" in message
    assert "last measured: tec1 78.7 °C, tec2 80.2 °C (needs 79–81 °C)" in message
    assert isinstance(error.__cause__, TimeoutError)


def test_timeout_reports_a_resistive_heater(monkeypatch):
    error = _run_timed_out_step(
        monkeypatch, [{"_frame": "PID_HEATER1", "pid_temperature": 78.7}]
    )

    message = str(error)
    assert "last measured: heater1 78.7 °C (needs 79–81 °C)" in message
    assert "tec1" not in message
    assert "no valid PID temperature reading" not in message


def test_timeout_without_telemetry_says_no_reading(monkeypatch):
    error = _run_timed_out_step(monkeypatch, [])

    message = str(error)
    assert "The heater did not reach 80 ± 1 °C within 120 s" in message
    assert "no valid PID temperature reading arrived during the wait" in message
    assert "last measured" not in message
    assert isinstance(error.__cause__, TimeoutError)


def test_timeout_ignores_a_disconnected_sensors_sentinel(monkeypatch):
    error = _run_timed_out_step(
        monkeypatch,
        [
            {"_frame": "PID_TEC1", "pid_temperature": 78.7},
            {"_frame": "PID_TEC2", "pid_temperature": -127.0},
        ],
    )

    message = str(error)
    assert "last measured: tec1 78.7 °C (needs 79–81 °C)" in message
    assert "-127" not in message


def test_timeout_with_only_sentinels_says_no_valid_reading(monkeypatch):
    error = _run_timed_out_step(
        monkeypatch, [{"_frame": "PID_HEATER1", "pid_temperature": -127.0}]
    )

    message = str(error)
    assert "no valid PID temperature reading arrived during the wait" in message
    assert "last measured" not in message


def test_model_has_three_fields():
    specs = TemperatureCompoundModel().field_specs()
    assert [s.field_id for s in specs] == [
        SET_TEMPERATURE_FIELD_ID,
        "target_temperature_c",
        "tolerance_c",
    ]
    assert specs[0].default_value is False


def test_factory_and_plugin_contribution():
    col = make_temperature_column()
    assert col.handler.wait_for_topics == [TEMPERATURE_REACHED, TELEMETRY]
    assert col.handler.priority == 20
    cols = HeaterProtocolControlsPlugin()._contributed_protocol_columns_default()
    assert len(cols) == 1


def test_on_step_publishes_and_waits(monkeypatch):
    pub = []
    monkeypatch.setattr(
        tc_mod, "publish_message", lambda topic, message: pub.append((topic, message))
    )
    handler = TemperatureHandler()
    handler.ack_time_s = 30.0
    ctx = _Ctx()
    handler.on_step(_Row(), ctx)

    topic, payload = pub[0]
    assert topic == PROTOCOL_SET_TEMPERATURE
    assert json.loads(payload) == {"temperature": 55.0, "tolerance": 1.5}
    assert ctx.waited == (TEMPERATURE_REACHED, 30.0)


def test_pre_protocol_start_ensures_stream(monkeypatch):
    pub = []
    monkeypatch.setattr(
        tc_mod, "publish_message", lambda topic, message: pub.append((topic, message))
    )

    TemperatureHandler().on_pre_protocol_start(type("C", (), {"preview_mode": False})())

    assert [(topic, json.loads(payload)) for topic, payload in pub] == [
        (ENSURE_STREAM, {})
    ]


def test_pre_protocol_start_skips_in_preview(monkeypatch):
    pub = []
    monkeypatch.setattr(
        tc_mod, "publish_message", lambda topic, message: pub.append((topic, message))
    )

    TemperatureHandler().on_pre_protocol_start(type("C", (), {"preview_mode": True})())

    assert pub == []


def test_preview_mode_skips(monkeypatch):
    pub = []
    monkeypatch.setattr(
        tc_mod, "publish_message", lambda topic, message: pub.append((topic, message))
    )
    handler = TemperatureHandler()
    handler.ack_time_s = 30.0
    ctx = _Ctx(preview=True)
    handler.on_step(_Row(), ctx)
    assert pub == [] and ctx.waited is None


def test_zero_ack_publishes_without_waiting(monkeypatch):
    pub = []
    monkeypatch.setattr(
        tc_mod, "publish_message", lambda topic, message: pub.append((topic, message))
    )
    handler = TemperatureHandler()
    handler.ack_time_s = 0.0
    ctx = _Ctx()
    handler.on_step(_Row(), ctx)
    assert len(pub) == 1 and ctx.waited is None


def test_unchecked_step_leaves_heater_untouched(monkeypatch):
    """Set Temp off = no setpoint publish and no reached-ack wait (#9)."""
    pub = []
    monkeypatch.setattr(
        tc_mod, "publish_message", lambda topic, message: pub.append((topic, message))
    )
    handler = TemperatureHandler()
    handler.ack_time_s = 30.0

    class _UncheckedRow(_Row):
        set_temperature = False

    ctx = _Ctx()
    handler.on_step(_UncheckedRow(), ctx)
    assert pub == [] and ctx.waited is None


def test_setpoint_cells_read_only_until_checked():
    view = TemperatureSetpointSpinBoxView(low=0.0, high=150.0)

    class _UncheckedRow(_Row):
        set_temperature = False

    from pyface.qt.QtCore import Qt

    assert not (view.get_flags(_UncheckedRow()) & Qt.ItemIsEditable)
    assert view.get_flags(_Row()) & Qt.ItemIsEditable
