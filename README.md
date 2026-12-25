# heater-microdrop-plugin

[![Copier](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/copier-org/copier/master/img/badge/badge-grayscale-inverted-border-orange.json)](https://github.com/copier-org/copier)
[![Template](https://img.shields.io/badge/template-microdrop--plugin--template%40v0.1.0-blue)](https://github.com/Blue-Ocean-Technologies-Inc/microdrop-plugin-template)

MicroDrop heater plugin, packaged as an installable conda package.

## Using the heater in MicroDrop

Open **Help ▸ Tutorials ▸ Heater Tutorial...** for the walkthrough,
interactive examples, and troubleshooting.

- **Connect.** Plug in the heater board over USB. Click the heat icon in
  the status bar or choose **Tools ▸ Peripherals ▸ Heater ▸ Search Connection**.
  **Connection** reads **Active** when the board is connected.
- **Control and record.** Open **View ▸ Heater Controls UI Dock Pane**. The
  pane starts in **Temp** mode with streaming and PID off. Start streaming
  to see readings, and turn on PID to send the selected heater a temperature
  target. For direct duty control, use **PWM** mode with PID off and streaming
  on. Turning streaming off requests that the board turn off its outputs.
- **Review readings.** Open **View ▸ Heater Plots**. **Live** shows recent
  temperatures and PWM duty. **Log Viewer** opens temperature traces saved
  in the current experiment's `heater_logs` folder. Pausing, stopping, or
  clearing the plot leaves board streaming and logging running.
- **Configure hardware.** Under **Tools ▸ Peripherals ▸ Heater**, use
  **Configure Sensors & Heaters** to scan, name, assign, and save sensors.
  **Save & push to board** writes the configuration and reboots the board.
  **Upload Firmware...** opens the firmware uploader.
- **Set a protocol temperature.** Check **Set Temp** in the step and enter
  **Target Temp (°C)** and **Tolerance (°C)**. The step uses the board's default
  heater and waits for one PID reading in range. The default wait is 120 s.
  Change it in **Protocol Settings**. A timeout ends the run with an error.
  A step without **Set Temp** leaves the last target active. When any run
  ends, streaming stops and the board is asked to turn its outputs off.
- **Change preferences.** Open **Edit ▸ Preferences... ▸ Heater Settings**
  for the setpoint warning. With **Edit ▸ Advanced Mode** enabled, this page
  also offers temperature setpoint compensation.

## Packages

- `heater_controller/` contains the board driver.
- `heater_controls_ui/` provides the controls, plots, log viewer, settings,
  sensor configuration, firmware dialog, and tutorial.
- `heater_protocol_controls/` provides the temperature fields in the protocol tree.
- `standalone_heater_app/` contains the original standalone app for reference.
  It is excluded from the package.

`microdrop_plugin.toml` declares the two toggleable plugin groups
(`heater_ui`, `heater_backend`); MicroDrop discovers it through the
`microdrop.plugins` entry point. See `docs/PLUGIN_DEVELOPMENT.md` in the
MicroDrop source tree for the plugin model.

## Build

```bash
pixi build
```

(uses `pixi-build-python`; the wheel force-includes the manifest as package
data of `heater_controller`).
