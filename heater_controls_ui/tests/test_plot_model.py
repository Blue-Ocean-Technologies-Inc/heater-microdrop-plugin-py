# (C) Copyright 2024-2026 Blue Ocean Technologies, Inc., Toronto, ON
# All rights reserved.
#
# This software is provided without warranty under the terms of the AGPL-3.0
# license included in LICENSE and may be redistributed only under the
# conditions described in the aforementioned license. The license is also
# available online at https://www.gnu.org/licenses/agpl-3.0.txt
#
# Thanks for using Microdrop open source!

"""Hardware-free tests for the heater plot telemetry extractor, model and
commanded-value echo."""

# Standard library imports.
import json

# Third-party imports.
import pytest

# Microdrop package imports.
import template_status_and_controls.base_message_handler as base_handler_mod
from heater_controls_ui.plots.consts import MAX_PLOT_POINTS
from heater_controls_ui.plots.message_handler import HeaterPlotMessageHandler
from heater_controls_ui.plots.model import HeaterPlotModel
from heater_controls_ui.telemetry import telemetry_samples

# --- telemetry_samples ------------------------------------------------------


def test_samples_temp_frame_returns_numeric_temperatures():
    data = {"_frame": "TEMP", "temperatures": {"inlet": 25.5, "outlet": 30.0}}
    assert telemetry_samples(data) == {"temperatures": {"inlet": 25.5, "outlet": 30.0}}


def test_samples_pid_frame_returns_heater_pid_and_pwm():
    data = {"_frame": "PID_TEC1", "pid_temperature": 41.2, "pwm_percentage": 30}
    assert telemetry_samples(data) == {
        "heater": "tec1",
        "pid_temperature": 41.2,
        "pwm_percentage": 30.0,
    }


def test_samples_drops_sentinel_temperatures():
    assert (
        telemetry_samples({"_frame": "TEMP", "temperatures": {"inlet": -127.0}}) == {}
    )
    pid = telemetry_samples(
        {"_frame": "PID_TEC1", "pid_temperature": -127.0, "pwm_percentage": 0}
    )
    assert pid == {"heater": "tec1", "pwm_percentage": 0.0}  # temp omitted


def test_samples_ignores_non_plottable_frames():
    assert telemetry_samples({"_frame": "WHOAMI", "device_id": "x"}) == {}
    assert telemetry_samples({"_frame": "ERR", "kind": "overtemp"}) == {}


# --- HeaterPlotModel --------------------------------------------------------


def test_sample_is_noop_before_any_data():
    m = HeaterPlotModel()
    m.sample(now=1.0)
    times, sensors, pids, pwms = m.snapshot()
    assert times == [] and sensors == {} and pids == {} and pwms == {}


def test_sample_and_hold_aligns_series_to_timeline():
    m = HeaterPlotModel()
    m.apply({"temperatures": {"inlet": 25.0}})
    m.sample(now=0.0)  # t=0
    m.apply({"heater": "tec1", "pid_temperature": 40.0, "pwm_percentage": 50.0})
    m.sample(now=1.0)  # t=1
    times, sensors, pids, pwms = m.snapshot()
    assert times == [0.0, 1.0]
    assert sensors["inlet"] == [25.0, 25.0]  # held across the 2nd tick
    assert pids["tec1"] == [None, 40.0]  # back-filled before it appeared
    assert pwms["tec1"] == [None, 50.0]


def test_clear_resets_everything():
    m = HeaterPlotModel()
    m.apply({"temperatures": {"inlet": 25.0}})
    m.sample(now=0.0)
    m.clear()
    assert m.snapshot() == ([], {}, {}, {})


def test_disabled_model_ignores_telemetry_and_clears_history():
    m = HeaterPlotModel()
    m.apply({"temperatures": {"inlet": 25.0}})
    m.sample(now=0.0)
    m.enabled = False  # full stop
    assert m.snapshot() == ([], {}, {}, {})  # history dropped
    m.apply({"temperatures": {"inlet": 26.0}})  # ignored while stopped
    m.sample(now=1.0)
    assert m.snapshot() == ([], {}, {}, {})
    m.enabled = True  # fresh start
    m.apply({"temperatures": {"inlet": 27.0}})
    m.sample(now=2.0)
    _times, sensors, _pids, _pwms = m.snapshot()
    assert sensors["inlet"] == [27.0]


def test_revision_moves_only_when_buffers_change():
    m = HeaterPlotModel()
    before = m.revision
    m.sample(now=0.0)  # no data yet: no-op
    assert m.revision == before
    m.apply({"temperatures": {"inlet": 25.0}})  # latest only: no bump
    assert m.revision == before
    m.sample(now=1.0)  # appended a point
    assert m.revision == before + 1
    m.clear()  # blanking needs a redraw
    assert m.revision == before + 2


def test_sample_without_new_telemetry_holds_but_does_not_bump_revision():
    """The canvas ticks faster than telemetry arrives: a tick that only
    repeats the held values still appends its point (the timeline stays
    regular) but must not move the revision, or every tick redraws."""
    m = HeaterPlotModel()
    m.apply({"temperatures": {"inlet": 25.0}})
    m.sample(now=0.0)
    after_first_sample = m.revision

    m.sample(now=0.5)  # no telemetry since the last tick

    assert m.revision == after_first_sample
    times, sensors, _pids, _pwms, _setpoints = m.snapshot()
    assert times == [0.0, 0.5]
    assert sensors["inlet"] == [25.0, 25.0]

    m.apply({"temperatures": {"inlet": 25.0}})  # a frame, even if unchanged
    m.sample(now=1.0)

    assert m.revision == after_first_sample + 1


def test_new_setpoint_and_pid_stop_count_as_new_data():
    m = HeaterPlotModel()
    m.apply({"heater": "tec1", "pid_temperature": 40.0, "pwm_percentage": 50.0})
    m.sample(now=0.0)
    before = m.revision

    m.set_setpoint(45.0)
    m.sample(now=0.5)

    assert m.revision == before + 1

    m.set_setpoint(45.0)  # unchanged target: nothing new to draw
    m.sample(now=1.0)

    assert m.revision == before + 1

    m.apply({"temperatures": {"inlet": 25.0}})
    m.sample(now=1.5)
    m.drop_pid_series()  # PID lines gap out on the next sample
    m.sample(now=2.0)

    assert m.revision == before + 3


def test_run_state_defaults():
    m = HeaterPlotModel()
    assert m.paused is False
    assert m.enabled is True
    assert m.hidden_series == set()
    assert m.protocol_running is False


def test_request_clear_bumps_counter_without_touching_buffers():
    """request_clear() only flags the request (a monotonic counter the
    canvas drains on its next tick) — it must not itself clear buffers,
    otherwise a paused canvas (which never ticks) could never see the
    pre-clear data it's still displaying."""
    m = HeaterPlotModel()
    m.apply({"temperatures": {"inlet": 25.0}})
    m.sample(now=0.0)
    before = m.clear_requested
    m.request_clear()
    assert m.clear_requested == before + 1
    times, sensors, _pids, _pwms = m.snapshot()
    assert times == [0.0]
    assert sensors["inlet"] == [25.0]


def test_request_clear_is_monotonic_across_repeated_requests():
    m = HeaterPlotModel()
    assert m.clear_requested == 0
    m.request_clear()
    m.request_clear()
    assert m.clear_requested == 2


def test_draining_a_clear_request_recalibrates_to_post_clear_telemetry():
    """Simulates the canvas's tick-time drain: it notices clear_requested
    moved and calls clear() (the same purge Stop uses), but — unlike Stop —
    telemetry keeps arriving afterwards and sampling picks back up, so the
    next snapshot reflects only recent (post-clear) values."""
    m = HeaterPlotModel()
    m.apply({"temperatures": {"inlet": 99.0}})  # an old extreme value
    m.sample(now=0.0)
    revision_before_request = m.revision
    m.request_clear()
    assert m.revision == revision_before_request  # request alone: no redraw yet

    # What the canvas does once it observes clear_requested has moved.
    m.clear()
    assert m.revision > revision_before_request  # drain: revision advances,
    # ties clear_requested to
    # the redraw signal

    assert m.snapshot() == ([], {}, {}, {})
    assert m.enabled is True  # plotting stays live

    # Telemetry keeps arriving in the background after the clear.
    m.apply({"temperatures": {"inlet": 40.0}})
    m.sample(now=1.0)
    _times, sensors, _pids, _pwms = m.snapshot()
    assert sensors["inlet"] == [40.0]  # no trace of the old extreme


def test_rolling_window_caps_history():
    m = HeaterPlotModel()
    m.apply({"temperatures": {"inlet": 25.0}})
    for i in range(MAX_PLOT_POINTS + 50):
        m.sample(now=float(i))
    times, sensors, _pids, _pwms = m.snapshot()
    assert len(times) == MAX_PLOT_POINTS
    assert len(sensors["inlet"]) == MAX_PLOT_POINTS
    assert times[-1] == float(MAX_PLOT_POINTS + 49)  # newest retained


def test_window_overflow_keeps_every_store_aligned():
    """Regression: the setpoint store was missing from _trim, so once the
    rolling window overflowed its column outgrew _times and crashed
    matplotlib's relim with a shape mismatch. Every store must stay exactly
    len(_times) after overflow."""
    from heater_controls_ui.plots.consts import MAX_PLOT_POINTS

    m = HeaterPlotModel()
    m.set_setpoint(40.0)
    m.apply(
        {
            "heater": "tec1",
            "pid_temperature": 39.0,
            "pwm_percentage": 50.0,
            "temperatures": {"t1": 38.5},
        }
    )
    for i in range(MAX_PLOT_POINTS + 300):
        m.sample(float(i))

    times, sensors, pids, pwms, setpoints = m.snapshot()
    assert len(times) == MAX_PLOT_POINTS
    for store in (sensors, pids, pwms, setpoints):
        for column in store.values():
            assert len(column) == len(times)


# --- HeaterPlotMessageHandler: commanded values ------------------------------

#: (handler, payload fields) of each request that commands a duty.
DUTY_REQUESTS = [
    ("_on_set_pwm_triggered", {"pwm": 25}),
    ("_on_start_stream_triggered", {"pid": False, "pwm": 25}),
]


@pytest.fixture
def listener(monkeypatch):
    """A plot listener without its dramatiq actor."""
    monkeypatch.setattr(
        base_handler_mod,
        "generate_class_method_dramatiq_listener_actor",
        lambda listener_name, class_method: None,
    )
    m = HeaterPlotModel()
    m.apply({"temperatures": {"inlet": 25.0}})  # so the tick always samples

    return HeaterPlotMessageHandler(model=m, name="test_heater_plot_listener")


@pytest.mark.parametrize("handler,fields", DUTY_REQUESTS)
@pytest.mark.parametrize(
    "named,expected",
    [({"heater": "heater1"}, {"heater1": [25.0]}), ({}, {})],
    ids=["named", "unnamed"],
)
def test_duty_needs_a_heater_name_until_heaters_are_reported(
    listener, handler, fields, named, expected
):
    getattr(listener, handler)(json.dumps({**named, **fields}))
    listener.model.sample(now=0.0)

    _times, _sensors, _pids, pwms, _setpoints = listener.model.snapshot()
    assert pwms == expected


@pytest.mark.parametrize("handler,fields", DUTY_REQUESTS)
def test_unnamed_duty_goes_to_the_first_reported_heater(listener, handler, fields):
    listener._on_heaters_available_triggered('["heater1", "tec1"]')
    listener._on_set_pwm_triggered('{"heater": "heater1", "pwm": 60}')
    listener.model.sample(now=0.0)

    getattr(listener, handler)(json.dumps(fields))
    listener.model.sample(now=1.0)

    _times, _sensors, _pids, pwms, _setpoints = listener.model.snapshot()
    assert pwms == {"heater1": [60.0, 25.0]}


@pytest.mark.parametrize(
    "handler,fields",
    [
        *DUTY_REQUESTS,
        ("_on_set_temperature_triggered", {"temperature": 70}),
        ("_on_start_stream_triggered", {"pid": True, "temperature": 70}),
    ],
)
def test_command_for_an_unreported_heater_is_not_plotted(listener, handler, fields):
    listener._on_heaters_available_triggered('["heater1"]')
    listener._on_set_temperature_triggered('{"temperature": 40}')

    getattr(listener, handler)(json.dumps({"heater": "tec1", **fields}))
    listener.model.sample(now=0.0)

    _times, _sensors, _pids, pwms, setpoints = listener.model.snapshot()
    assert pwms == {}
    assert setpoints == {"setpoint": [40.0]}
