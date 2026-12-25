# (C) Copyright 2024-2026 Blue Ocean Technologies, Inc., Toronto, ON
# All rights reserved.
#
# This software is provided without warranty under the terms of the AGPL-3.0
# license included in LICENSE and may be redistributed only under the
# conditions described in the aforementioned license. The license is also
# available online at https://www.gnu.org/licenses/agpl-3.0.txt
#
# Thanks for using Microdrop open source!

# Enthought library imports.
from envisage.api import PREFERENCES_CATEGORIES, PREFERENCES_PANES
from traits.api import List, observe

# Microdrop package imports.
from heater_controller.consts import HEATER_HWID, START_DEVICE_MONITORING
from template_status_and_controls.base_plugin import BaseStatusPlugin
from user_help_plugin.consts import TUTORIAL_ORDER_HARDWARE, TUTORIALS, TutorialEntry

# Microdrop utils imports.
from microdrop_utils.dramatiq_pub_sub_helpers import publish_message
from microdrop_utils.hardware_device_monitoring_helpers import (
    check_connected_ports_hwid,
)

# Local imports.
from .consts import ACTOR_TOPIC_DICT, HEATER_TUTORIAL_HTML_PATH, PKG, PKG_name

# Logger import.
from logger.logger_service import get_logger

logger = get_logger(__name__)


class HeaterControlsUiPlugin(BaseStatusPlugin):
    """Envisage plugin for heater status display and controls.

    Contributes a Tools ▸ Heater ▸ Search Connection menu entry (the heater's
    connection scan, also reachable by clicking the status-bar heater icon).
    """

    id = PKG + ".plugin"
    name = f"{PKG_name} Plugin"

    # Heater group on its own Heater Settings preferences tab (previously
    # rendered by the magnet plugin's shared Peripheral Settings pane).
    preferences_panes = List(contributes_to=PREFERENCES_PANES)
    preferences_categories = List(contributes_to=PREFERENCES_CATEGORIES)
    tutorials = List(contributes_to=TUTORIALS)

    def _tutorials_default(self):
        return [
            TutorialEntry(
                title="Heater Tutorial",
                path=HEATER_TUTORIAL_HTML_PATH,
                order=TUTORIAL_ORDER_HARDWARE + 30,
            )
        ]

    def _preferences_panes_default(self):
        from .preferences import HeaterPreferencesPane

        return [HeaterPreferencesPane]

    def _preferences_categories_default(self):
        from .preferences import heater_tab

        return [heater_tab]

    def _get_dock_pane_class(self):
        from .dock_pane import HeaterStatusDockPane

        return HeaterStatusDockPane

    def _get_extra_dock_pane_classes(self) -> list:
        # Second dock pane: live Temperature / PWM plots.
        from .plots.dock_pane import HeaterPlotDockPane

        return [HeaterPlotDockPane]

    def _get_actor_topic_dict(self) -> dict:
        return ACTOR_TOPIC_DICT

    def _get_menu_additions(self) -> list:
        from pyface.action.schema.schema_addition import SchemaAddition

        from .menus import tools_menu_factory

        return [
            SchemaAddition(
                factory=tools_menu_factory,
                path="MenuBar/Tools",
            )
        ]

    @observe("application:extra_plugins_loaded")
    def _on_app_initialized(self, event):

        # check if peripheral board connected
        if check_connected_ports_hwid(HEATER_HWID):
            logger.critical(
                "Heater Board Maybe Connected: Requesting Heater Board Search"
            )
            publish_message(message="", topic=START_DEVICE_MONITORING)
        else:
            logger.info(
                "Heater Board not connected. To start search, goto tools menu:"
                "Tools -> Peripherals -> Heater -> Search Connection or use "
                "Heater UI status bar Button."
            )
