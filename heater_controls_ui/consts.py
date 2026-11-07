# (C) Copyright 2024-2026 Blue Ocean Technologies, Inc., Toronto, ON
# All rights reserved.
#
# This software is provided without warranty under the terms of the AGPL-3.0
# license included in LICENSE and may be redistributed only under the
# conditions described in the aforementioned license. The license is also
# available online at https://www.gnu.org/licenses/agpl-3.0.txt
#
# Thanks for using Microdrop open source!

# Microdrop package imports.
from device_viewer.consts import PROTOCOL_RUNNING
from heater_controller.consts import (  # noqa: F401 (re-export)
    DATA_LOG_SAVED,
    DEVICE_NAME,
    DUMP_CONFIG,
    SET_PWM,
    SET_TEMPERATURE,
    START_DEVICE_MONITORING,
    START_STREAM,
    STOP_STREAM,
    TELEMETRY,
    TEMPERATURE_MAX,
    TEMPERATURE_MIN,
)
from microdrop_application.consts import ADVANCED_MODE_CHANGE
from pluggable_protocol_tree.consts import PROTOCOL_TREE_ROW_SELECTED

# Microdrop style imports.
from microdrop_style.colors import ERROR_COLOR, GREY, SUCCESS_COLOR

# This module's package.
PKG = ".".join(__name__.split(".")[:-1])
PKG_name = PKG.title().replace("_", " ").replace("Ui", "UI")
listener_name = f"{PKG}_listener"
# The plots dock pane taps telemetry through its own listener.
plot_listener_name = f"{PKG}_plot_listener"

# Main listener subscribes to all heater signals (connected/disconnected,
# heaters_available, telemetry) plus the Advanced Mode toggle (compensation is
# advanced-only: the message handler force-clears the use-compensation
# preference when Advanced Mode turns off), the protocol tree's row selection
# (the pane follows the selected step's target temperature) and the protocol
# run state (following stops while the executor owns the steps); the plot
# listener taps telemetry
# plus the COMMANDED values (requests published by the controls pane) — the
# PID target for the green setpoint line and the open-loop duty echo, neither
# of which appears in telemetry — plus the saved-log signal that auto-updates
# the Log Viewer tab, and the protocol run state that throttles live redraws.
ACTOR_TOPIC_DICT = {
    listener_name: [
        f"{DEVICE_NAME}/signals/#",
        ADVANCED_MODE_CHANGE,
        PROTOCOL_TREE_ROW_SELECTED,
        PROTOCOL_RUNNING,
    ],
    plot_listener_name: [
        TELEMETRY,
        DATA_LOG_SAVED,
        SET_TEMPERATURE,
        SET_PWM,
        START_STREAM,
        STOP_STREAM,
        PROTOCOL_RUNNING,
    ],
}

# Setpoint ranges (units shown in the spinbox suffix). The temperature range
# lives in heater_controller.consts, where compensation clamps to it.
TEMPERATURE_DEFAULT = 40
PWM_MIN, PWM_MAX, PWM_DEFAULT = 0, 100, 0

# Status colors. The heater has no chip/"no device" sub-state, so connected maps
# straight to the green "connected" color (no yellow intermediate).
disconnected_color = GREY["lighter"]
connected_color = SUCCESS_COLOR
halted_color = ERROR_COLOR
