# (C) Copyright 2024-2026 Blue Ocean Technologies, Inc., Toronto, ON
# All rights reserved.
#
# This software is provided without warranty under the terms of the AGPL-3.0
# license included in LICENSE and may be redistributed only under the
# conditions described in the aforementioned license. The license is also
# available online at https://www.gnu.org/licenses/agpl-3.0.txt
#
# Thanks for using Microdrop open source!

"""Dramatiq listener that feeds the heater plot model.

Runs as its own listener (see ``plot_listener_name``), so the plot pane is
independent of the status pane. It taps telemetry for the measured series and
the heater REQUEST topics for the commanded ones — the green setpoint line
(the PID target) and the open-loop duty echo, neither of which the board
reports in telemetry (the plain stream carries no duty at all, so without the
echo the PWM line froze at its last closed-loop value while in PWM mode).
"""

# Standard library imports.
import json

# Enthought library imports.
from traits.api import Instance, List, Str

# Microdrop package imports.
from heater_controls_ui.telemetry import telemetry_samples
from template_status_and_controls.base_message_handler import BaseMessageHandler

# Local imports.
from .log_model import HeaterLogViewerModel
from .model import HeaterPlotModel

# Logger import.
from logger.logger_service import get_logger

logger = get_logger(__name__)


class HeaterPlotMessageHandler(BaseMessageHandler):
    """Feeds the plot model: telemetry samples, PID-target changes, and the
    commanded open-loop duty. Of the inherited handlers only
    protocol_running fires here (it sets the model's ``protocol_running``);
    connected / disconnected / realtime are not among this listener's
    topics."""

    model = Instance(HeaterPlotModel)

    #: Set by the dock pane once the Log Viewer tab exists; DATA_LOG_SAVED
    #: then auto-shows freshly saved logs there.
    log_viewer_model = Instance(HeaterLogViewerModel)

    #: Heaters the board reported, in its order; empty until it does.
    available_heaters = List(Str)

    def _on_data_log_saved_triggered(self, body):
        """A telemetry log finished writing (body = its path): show it in
        the Log Viewer tab. Not marshalled: this fires the Event on the
        dramatiq worker thread, and the Log Viewer controller's observer
        (folder scan + selection) runs there too."""
        if self.log_viewer_model is None or not body:
            return
        self.log_viewer_model.saved_log_path = str(body)

    def _on_heaters_available_triggered(self, body):
        """Remember the heaters the board reported (JSON list), which decide
        the heater a command targets."""
        try:
            heaters = json.loads(body)
        except Exception:
            logger.error("Plot: failed to parse heaters_available", exc_info=True)

            return

        if isinstance(heaters, list):
            self.available_heaters = heaters

    def _on_telemetry_triggered(self, body):
        data = self._payload(body)
        if data is None:
            return
        if data.get("_frame") == "INFO":
            # The board is the source of truth for the PID run state: when
            # its PID task ends, gap the closed-loop lines and the target
            # line instead of flatlining them at stale values.
            if data.get("event") == "pid_stopped":
                self.model.drop_pid_series()
                self.model.set_setpoint(None)
            return
        self.model.apply(telemetry_samples(data))

    # --- commanded values (request topics, published by the controller) ----
    # Until the board reports its heaters, a command that names none keeps
    # heater None, and the model skips its duty.

    def _accepted_payload(self, body):
        """Return a command's payload with its heater resolved as the backend
        does: the first reported heater when omitted. None when the payload is
        unparseable or names a heater the board does not report."""
        data = self._payload(body)

        if data is None or not self.available_heaters:
            return data

        if data.get("heater") is None:
            data["heater"] = self.available_heaters[0]

        if data["heater"] not in self.available_heaters:
            return None

        return data

    def _on_set_temperature_triggered(self, body):
        data = self._accepted_payload(body)
        temperature = (data or {}).get("temperature")
        if isinstance(temperature, (int, float)):
            self.model.set_setpoint(float(temperature))

    def _on_set_pwm_triggered(self, body):
        data = self._accepted_payload(body)
        pwm = (data or {}).get("pwm")
        if isinstance(pwm, (int, float)):
            self.model.apply(
                {
                    "heater": data.get("heater"),
                    "pwm_percentage": float(pwm),
                }
            )

    def _on_start_stream_triggered(self, body):
        data = self._accepted_payload(body)
        if data is None:
            return
        if data.get("pid"):
            temperature = data.get("temperature")
            if isinstance(temperature, (int, float)):
                self.model.set_setpoint(float(temperature))
        else:
            self.model.set_setpoint(None)
            pwm = data.get("pwm")
            if isinstance(pwm, (int, float)):
                self.model.apply(
                    {
                        "heater": data.get("heater"),
                        "pwm_percentage": float(pwm),
                    }
                )

    def _on_stop_stream_triggered(self, body):
        self.model.set_setpoint(None)

    @staticmethod
    def _payload(body):
        try:
            data = json.loads(body)
        except Exception:
            logger.debug("Plot: failed to parse message payload", exc_info=True)
            return None
        return data if isinstance(data, dict) else None
