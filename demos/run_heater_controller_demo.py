# (C) Copyright 2024-2026 Blue Ocean Technologies, Inc., Toronto, ON
# All rights reserved.
#
# This software is provided without warranty under the terms of the AGPL-3.0
# license included in LICENSE and may be redistributed only under the
# conditions described in the aforementioned license. The license is also
# available online at https://www.gnu.org/licenses/agpl-3.0.txt
#
# Thanks for using Microdrop open source!

"""Heater controller backend demo.

Starts the heater backend, kicks off connection monitoring, and lets the
serial reader thread print everything the heater sends (plain-text lines and
§<FRAME>{json} telemetry). A few seconds after start it sends a ``whoami``
command to demonstrate the request -> serial write path.

Run (heater plugged in over USB):
    python examples/demos/run_heater_controller_demo.py

Requires Redis (started here via redis_server_context) and a heater on
VID:PID=2E8A:0005. Without the heater, the monitor just keeps polling.
"""

# sys imports

# Standard library imports.
import os
import sys
import threading
import time

# Enthought library imports.
from envisage.api import CorePlugin
from envisage.application import Application

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# plugin imports
import json

from heater_controller.consts import (
    SEND_COMMAND,
    SET_PWM,
    SET_TEMPERATURE,
    START_DEVICE_MONITORING,
)
from heater_controller.plugin import HeaterControllerPlugin
from message_router.plugin import MessageRouterPlugin

# local helpers imports
from microdrop_utils.broker_server_helpers import (
    dramatiq_workers_context,
    redis_server_context,
)
from microdrop_utils.dramatiq_pub_sub_helpers import publish_message

from logger.logger_service import get_logger

logger = get_logger(__name__)

DEMO_COMMAND_DELAY_S = 8.0


def _demo_traffic():
    """Kick off monitoring, then send a sample command once the heater has had a
    chance to connect."""
    logger.info("Demo: requesting heater connection monitoring")
    publish_message(message="", topic=START_DEVICE_MONITORING)

    time.sleep(DEMO_COMMAND_DELAY_S)
    logger.info("Demo: sending 'whoami' (generic raw command) to the heater")
    publish_message(message="whoami", topic=SEND_COMMAND)

    # Typed commands. Omitting "heater" targets the board's default (its first
    # reported) heater; to target another, name one of the channels published on
    # Heater/signals/heaters_available at connect.
    logger.info("Demo: setting PWM on the default heater to 25%")
    publish_message(message=json.dumps({"pwm": 25}), topic=SET_PWM)

    time.sleep(2)
    logger.info("Demo: setting the default heater's PID setpoint to 40C")
    publish_message(message=json.dumps({"temperature": 40}), topic=SET_TEMPERATURE)


def main(args):
    """Run the heater backend demo."""
    plugins = [CorePlugin(), MessageRouterPlugin(), HeaterControllerPlugin()]
    app = Application(plugins=plugins)

    from logger.logger_service import init_logger

    init_logger()

    with redis_server_context(), dramatiq_workers_context():
        app.start()

        # Drive monitoring + a sample command off the main thread.
        threading.Thread(target=_demo_traffic, daemon=True).start()

        logger.info(
            "Heater demo running. Watch the logs for HEATER RX / TELEMETRY. "
            "Ctrl+C to quit."
        )
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            logger.info("Heater demo stopping")
        finally:
            app.stop()


if __name__ == "__main__":
    main(sys.argv)
