# (C) Copyright 2024-2026 Blue Ocean Technologies, Inc., Toronto, ON
# All rights reserved.
#
# This software is provided without warranty under the terms of the AGPL-3.0
# license included in LICENSE and may be redistributed only under the
# conditions described in the aforementioned license. The license is also
# available online at https://www.gnu.org/licenses/agpl-3.0.txt
#
# Thanks for using Microdrop open source!

"""Hardware-free tests for the heater typed-command formatting.

Each typed request validates a JSON payload and formats the matching plain-text
command; these assert the wire strings without touching a serial port.
"""

# Standard library imports.
import json
import threading

# Third-party imports.
import pytest

# Microdrop package imports.
import heater_controller.services.heater_command_setter_service as svc_mod
from heater_controller.consts import DEFAULT_HEATER
from heater_controller.heater_serial_proxy import HeaterSerialProxy
from heater_controller.services.heater_command_setter_service import (
    HeaterCommandSetterService,
)


class _Msg:
    """Stand-in for a TimestampedMessage (only .content is used)."""

    def __init__(self, content):
        self.content = content


def _make_service(available_heaters=("tec1", "tec2")):
    """A command-setter wired to a fake proxy that records sent commands. The
    proxy is a real HeaterSerialProxy instance (so the Instance trait accepts it)
    built without opening a serial port."""
    proxy = HeaterSerialProxy.__new__(HeaterSerialProxy)
    proxy.transaction_lock = threading.Lock()
    proxy.available_heaters = list(available_heaters)
    proxy.sent = []
    proxy.send_command = lambda cmd: proxy.sent.append(cmd)
    return HeaterCommandSetterService(proxy=proxy)


@pytest.mark.parametrize(
    "payload,expected",
    [
        ('{"heater": "tec1", "temperature": 40}', "pid_tec1_40.0"),
        ('{"temperature": 41.2}', "pid_tec1_41.2"),  # first reported heater
        (
            '{"heater": "tec2", "temperature": 37, "sensor_group": "top"}',
            "pid_tec2_37.0_top",
        ),
    ],
)
def test_set_temperature(payload, expected):
    svc = _make_service()
    svc.on_set_temperature_request(_Msg(payload))
    assert svc.proxy.sent == [expected]


@pytest.mark.parametrize(
    "payload,expected",
    [
        ('{"heater": "tec1", "pwm": 50}', "pwm_tec1_50"),
        ('{"pwm": 0}', "pwm_tec1_0"),  # first reported heater
    ],
)
def test_set_pwm(payload, expected):
    svc = _make_service()
    svc.on_set_pwm_request(_Msg(payload))
    assert svc.proxy.sent == [expected]


@pytest.mark.parametrize("mode", ["enable", "disable", "stop"])
def test_set_pid_mode(mode):
    svc = _make_service()
    svc.on_set_pid_mode_request(_Msg(f'{{"heater": "tec1", "mode": "{mode}"}}'))
    assert svc.proxy.sent == [f"pid_tec1_{mode}"]


# --- which heater a request targets -----------------------------------------

#: (handler, payload fields, command format) of each single-command request.
HEATER_REQUESTS = [
    ("on_set_temperature_request", {"temperature": 40}, "pid_{}_40.0"),
    ("on_set_pwm_request", {"pwm": 50}, "pwm_{}_50"),
    ("on_set_pid_mode_request", {"mode": "enable"}, "pid_{}_enable"),
]


@pytest.mark.parametrize("handler,fields,command", HEATER_REQUESTS)
def test_omitted_heater_is_the_first_reported(handler, fields, command):
    svc = _make_service(available_heaters=["heater1", "tec1"])
    getattr(svc, handler)(_Msg(json.dumps(fields)))
    assert svc.proxy.sent == [command.format("heater1")]


@pytest.mark.parametrize("handler,fields,command", HEATER_REQUESTS)
def test_named_heater_on_the_board_is_used(handler, fields, command):
    svc = _make_service(available_heaters=["heater1", "tec1"])
    getattr(svc, handler)(_Msg(json.dumps({"heater": "tec1", **fields})))
    assert svc.proxy.sent == [command.format("tec1")]


@pytest.mark.parametrize("handler,fields,command", HEATER_REQUESTS)
def test_unknown_heater_is_refused(handler, fields, command, monkeypatch):
    errors = []
    monkeypatch.setattr(svc_mod.logger, "error", errors.append)
    svc = _make_service(available_heaters=["heater1", "heater2"])

    getattr(svc, handler)(_Msg(json.dumps({"heater": "tec1", **fields})))

    assert svc.proxy.sent == []
    assert len(errors) == 1
    assert "'tec1'" in errors[0] and "heater1, heater2" in errors[0]


@pytest.mark.parametrize(
    "named,expected", [({}, DEFAULT_HEATER), ({"heater": "heater1"}, "heater1")]
)
@pytest.mark.parametrize("handler,fields,command", HEATER_REQUESTS)
def test_no_heaters_reported_uses_the_legacy_fallback(
    handler, fields, command, named, expected, monkeypatch
):
    warnings = []
    monkeypatch.setattr(svc_mod.logger, "warning", warnings.append)
    svc = _make_service(available_heaters=[])

    getattr(svc, handler)(_Msg(json.dumps({**named, **fields})))

    assert svc.proxy.sent == [command.format(expected)]
    assert len(warnings) == 1 and "reported no heaters" in warnings[0]


@pytest.mark.parametrize("heater", ["", "  "], ids=["empty", "whitespace"])
@pytest.mark.parametrize("handler,fields,command", HEATER_REQUESTS)
def test_blank_heater_name_is_invalid(handler, fields, command, heater):
    svc = _make_service(available_heaters=[])  # where the fallback would apply
    getattr(svc, handler)(_Msg(json.dumps({"heater": heater, **fields})))
    assert svc.proxy.sent == []


@pytest.mark.parametrize(
    "payload,expected",
    [
        ('{"group": "all"}', "stream_all"),
        ('{"group": "stop"}', "stream_stop"),
        ('{"group": "top"}', "stream_top"),
        ("{}", "stream_all"),  # default group
    ],
)
def test_set_stream(payload, expected):
    svc = _make_service()
    svc.on_set_stream_request(_Msg(payload))
    assert svc.proxy.sent == [expected]


@pytest.mark.parametrize(
    "payload,expected",
    [
        ('{"on": true}', "fan_on"),
        ('{"on": false}', "fan_off"),
    ],
)
def test_set_fan(payload, expected):
    svc = _make_service()
    svc.on_set_fan_request(_Msg(payload))
    assert svc.proxy.sent == [expected]


def test_all_off_ignores_payload():
    svc = _make_service()
    svc.on_all_off_request(_Msg(""))
    assert svc.proxy.sent == ["all_off"]


def test_generic_send_command_passthrough():
    svc = _make_service()
    svc.on_send_command_request(_Msg("whoami"))
    assert svc.proxy.sent == ["whoami"]


def test_empty_generic_command_ignored():
    svc = _make_service()
    svc.on_send_command_request(_Msg(""))
    assert svc.proxy.sent == []


@pytest.mark.parametrize(
    "handler,payload",
    [
        ("on_start_stream_request", "{}"),
        ("on_set_temperature_request", '{"temperature": 40}'),
    ],
)
def test_no_board_connected_requests_are_ignored(handler, payload):
    svc = _make_service()
    svc.proxy = None

    getattr(svc, handler)(_Msg(payload))


@pytest.mark.parametrize(
    "handler,payload",
    [
        ("on_set_pwm_request", '{"pwm": 200}'),  # out of 0-100 range
        ("on_set_pid_mode_request", '{"mode": "boost"}'),  # not a valid mode
        ("on_set_temperature_request", '{"heater": "tec1"}'),  # missing temperature
        ("on_set_pwm_request", "not json"),
    ],
)
def test_invalid_payloads_send_nothing(handler, payload):
    svc = _make_service()
    getattr(svc, handler)(_Msg(payload))
    assert svc.proxy.sent == []
