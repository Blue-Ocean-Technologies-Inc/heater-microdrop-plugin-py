# (C) Copyright 2024-2026 Blue Ocean Technologies, Inc., Toronto, ON
# All rights reserved.
#
# This software is provided without warranty under the terms of the AGPL-3.0
# license included in LICENSE and may be redistributed only under the
# conditions described in the aforementioned license. The license is also
# available online at https://www.gnu.org/licenses/agpl-3.0.txt
#
# Thanks for using Microdrop open source!

# Standard library imports.
import time

# Enthought library imports.
from traits.api import Bool, HasTraits, Instance, observe, provides

# Microdrop utils imports.
from microdrop_utils.dramatiq_pub_sub_helpers import publish_message

# Local imports.
from ..consts import COMMAND_DELAY_SHORT, DEFAULT_HEATER, STREAM_STATE
from ..data_logger import current_heater_logs_directory, heater_data_logger
from ..datamodels import (
    EnsureStreamData,
    ProtocolSetTemperatureData,
    SetFanData,
    SetPidModeData,
    SetPwmData,
    SetStreamData,
    SetTemperatureData,
    StartStreamData,
    StopStreamData,
    StreamStateData,
)
from ..heater_serial_proxy import HeaterSerialProxy
from ..interfaces.i_heater_control_mixin_service import IHeaterControlMixinService

# Logger import.
from logger.logger_service import get_logger

logger = get_logger(__name__)


@provides(IHeaterControlMixinService)
class HeaterCommandSetterService(HasTraits):
    """Sends commands to the heater.

    ``on_send_command_request`` is the generic raw-command escape hatch (forwards
    the message content verbatim). The typed handlers validate a small JSON
    payload and format the matching plain-text command, so callers/protocols/UI
    don't have to know the wire syntax:

        set_temperature -> pid_<heater>_<temp>[_<group>]
        set_pwm         -> pwm_<heater>_<pwm>
        set_pid_mode    -> pid_<heater>_<enable|disable|stop>
        set_stream      -> stream_all | stream_<group> | stream_stop
        set_fan         -> fan_on | fan_off
        all_off         -> all_off
    """

    proxy = Instance(HeaterSerialProxy)

    #: True while the board runs the PID-coupled stream task — mirrors the
    #: legacy standalone UI's ``pid_active``, so the stop half of a transition
    #: knows whether to send ``pid_stop`` or ``stream_stop``.
    _pid_active = Bool(False)

    #: True while the board streams telemetry (plain or PID-coupled), so the
    #: protocol-start ensure leaves a running stream alone. Tracked here
    #: because ``heater_data_logger.armed`` stays False for a stream running
    #: unlogged (no experiment directory). Every change is published on
    #: STREAM_STATE (``_publish_stream_state``).
    _stream_active = Bool(False)

    # ------------------------------------------------------------------
    # Generic raw command
    # ------------------------------------------------------------------
    def on_send_command_request(self, message):
        command = message.content
        if not command:
            logger.warning("Heater send_command request with empty content; ignoring")
            return
        self._send(command)

    # ------------------------------------------------------------------
    # Typed commands
    # ------------------------------------------------------------------
    def on_set_temperature_request(self, message):
        data = self._parse(SetTemperatureData, message)

        if data is None:
            return

        heater = self._resolve_heater(data.heater)

        if heater is None:
            return

        if data.sensor_group:
            cmd = f"pid_{heater}_{data.temperature}_{data.sensor_group}"
        else:
            cmd = f"pid_{heater}_{data.temperature}"

        self._send(cmd)

    def on_set_pwm_request(self, message):
        data = self._parse(SetPwmData, message)

        if data is None:
            return

        heater = self._resolve_heater(data.heater)

        if heater is None:
            return

        self._send(f"pwm_{heater}_{data.pwm}")

    def on_set_pid_mode_request(self, message):
        data = self._parse(SetPidModeData, message)

        if data is None:
            return

        heater = self._resolve_heater(data.heater)

        if heater is None:
            return

        self._send(f"pid_{heater}_{data.mode}")

    def on_set_stream_request(self, message):
        data = self._parse(SetStreamData, message)
        if data is None:
            return
        if data.group == "stop":
            cmd = "stream_stop"
        elif data.group == "all":
            cmd = "stream_all"
        else:
            cmd = f"stream_{data.group}"
        self._send(cmd)
        self._stream_active = data.group != "stop"

    def on_set_fan_request(self, message):
        data = self._parse(SetFanData, message)
        if data is None:
            return
        self._send("fan_on" if data.on else "fan_off")

    def on_all_off_request(self, message):
        self._send("all_off")
        self._stream_active = False
        heater_data_logger.stop()

    # ------------------------------------------------------------------
    # Run-mode transitions — ports of the legacy standalone UI's
    # start_stream() / stop_stream(). The whole stop-current -> delay ->
    # start-new sequence runs inside ONE handler invocation: separate
    # pub/sub messages are consumed by a multi-threaded worker pool with
    # NO ordering guarantee, which is exactly how interleaved stream/pid
    # commands corrupted the board's run mode.
    # ------------------------------------------------------------------
    def on_start_stream_request(self, message):
        data = self._parse(StartStreamData, message)

        if data is None:
            return

        heater = self._resolve_heater(data.heater)

        if heater is None:
            return

        # Stop any existing run mode first (legacy UI: pid_stop vs
        # stream_stop), then give the firmware task time to wind down.
        self._send("pid_stop" if self._pid_active else "stream_stop")
        time.sleep(COMMAND_DELAY_SHORT)
        if data.pid:
            # The setpoint command itself starts PID + its coupled stream —
            # there is no separate live "enable" in this flow.
            if data.sensor_group:
                self._send(f"pid_{heater}_{data.temperature}_{data.sensor_group}")
            else:
                self._send(f"pid_{heater}_{data.temperature}")
            self._pid_active = True
        else:
            self._send(
                f"stream_{data.sensor_group}" if data.sensor_group else "stream_all"
            )
            self._pid_active = False
            if data.pwm is not None:
                # Re-assert the staged open-loop duty on the fresh stream.
                self._send(f"pwm_{heater}_{data.pwm}")

        self._stream_active = True
        self._start_data_log()

    def on_ensure_stream_request(self, message):
        """Protocol start: start plain telemetry streaming unless the board
        already streams. No stop/delay transition and no PID change — an
        operator's running stream (and its PID mode) keeps going untouched."""
        data = self._parse(EnsureStreamData, message)

        if data is None or self._resolve_heater(data.heater) is None:
            return

        if self._stream_active:
            logger.info("Heater already streaming; protocol start leaves it running")

            return

        self._send(f"stream_{data.sensor_group}" if data.sensor_group else "stream_all")
        self._stream_active = True
        self._start_data_log()

    def on_stop_stream_request(self, message):
        data = self._parse(StopStreamData, message)
        if data is None:
            return
        self._send("pid_stop" if self._pid_active else "stream_stop")
        self._pid_active = False
        self._stream_active = False
        if data.all_off:
            self._send("all_off")
        # stop() (not suspend) ends the run: it disarms under the logger's
        # lock, so a late telemetry frame still in flight after stream_stop
        # finds the logger disarmed and cannot reopen a file.
        heater_data_logger.stop()

    # ------------------------------------------------------------------
    # Protocol step: set target + arm the "reached within tolerance" ack
    # ------------------------------------------------------------------
    def on_protocol_set_temperature_request(self, message):
        data = self._parse(ProtocolSetTemperatureData, message)

        if data is None:
            return

        heater = self._resolve_heater(data.heater)

        if heater is None:
            return

        # Closed-loop toward the target and make sure telemetry is streaming so
        # the proxy can watch the PID temperature, then arm the ack watcher.
        self._send(f"pid_{heater}_enable")
        self._send(f"pid_{heater}_{data.temperature}")
        self._send("stream_all")
        self._pid_active = True
        self._stream_active = True
        self.proxy.set_temperature_target(heater, data.temperature, data.tolerance)
        self._start_data_log()

    # ------------------------------------------------------------------
    # Stream state mirror
    # ------------------------------------------------------------------
    @observe("_stream_active")
    def _publish_stream_state(self, event):
        """Announce every stream on/off change on STREAM_STATE, so the
        controls pane's stream toggle follows streams it did not start
        (protocol ensure / steps) and stops (protocol end). Accepted
        trade-off: while a protocol run streams, the pane treats the stream
        as live, so the operator's setpoint edits go straight to the board."""
        publish_message(
            topic=STREAM_STATE,
            message=StreamStateData(active=event.new).model_dump_json(),
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _resolve_heater(self, heater):
        """Return the board channel a request targets, or None to refuse it.

        An omitted heater (None) is the board's default: the FIRST heater it
        reports, so the order of the board's reported heaters is significant.
        A name the board does not report is refused, never redirected. A board
        that reported no heaters (older firmware, or a config that could not
        be parsed) leaves nothing to check against, so the given name, or
        DEFAULT_HEATER when omitted, is used as is. With no heater board
        connected (proxy is None) such requests are left to that other backend.
        """

        # The base only lets a request through with no proxy when another plugin's
        # board announced itself as the heater, and that plugin serves the request.
        if self.proxy is None:
            target = "" if heater is None else f" for heater '{heater}'"
            logger.debug(f"No heater board connected; request{target} ignored")

            return None

        available = self.proxy.available_heaters

        if not available:
            fallback = DEFAULT_HEATER if heater is None else heater
            logger.warning(f"The board reported no heaters; using '{fallback}'")

            return fallback

        if heater is None:
            return available[0]

        if heater not in available:
            logger.error(
                f"Heater '{heater}' is not on the board (available: "
                f"{', '.join(available)}); request ignored"
            )

            return None

        return heater

    def _start_data_log(self):
        """Start a telemetry log for the stream just started, under the
        current experiment's heater_logs folder. Only a real stream
        OFF -> ON transition starts a file: an armed logger means the
        stream was already running (run-mode changes mid-stream — PID
        on/off flips, sensor-group restarts — also arrive as start_stream)
        and keeps collecting into the same file, or — when a USB drop
        suspended it — resumes in a fresh one on the next packet; only
        stop/all_off disarming the logger marks the stream as off. Never
        blocks the stream itself — with no reachable experiment directory
        (e.g. no-Redis test runs) the stream simply runs unlogged. An
        experiment change mid-stream is followed by the logger itself
        (``HeaterDataLogger.follow_experiment``)."""

        if heater_data_logger.armed:
            return

        try:
            log_dir = current_heater_logs_directory()
        except Exception as e:
            logger.warning(
                f"No experiment directory for heater logs; telemetry not logged: {e}"
            )

            return

        heater_data_logger.start_new_log(log_dir)

    @staticmethod
    def _parse(model, message):
        """Validate the message JSON payload against ``model``; log and return
        None on failure so a bad payload never crashes the listener."""
        try:
            return model.model_validate_json(message.content)
        except Exception as e:
            logger.error(f"Invalid {model.__name__} payload {message.content!r}: {e}")
            return None

    def _send(self, command):

        if self.proxy is None:
            logger.debug(f"No heater board connected; '{command}' not sent")

            return

        with self.proxy.transaction_lock:
            self.proxy.send_command(command)
