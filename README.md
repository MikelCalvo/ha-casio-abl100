# Casio ABL-100WE for Home Assistant

[Español](README.es.md) · [Documentation](docs/README.md) · [Contributing](CONTRIBUTING.md)

A custom integration for reading steps from the **Casio ABL-100WE** and managing its alarms and time settings in Home Assistant. It talks to the watch over Bluetooth through an ESPHome proxy. Everything runs locally, with no phone app or Casio account required.

## What you can do

- **Activity:** see today's steps, up to seven previous days stored by the watch, and when they were last read.
- **Alarms:** edit all five alarms and the hourly chime, then send the changes when you're ready.
- **Time:** view and configure time zones, the 12/24-hour format, and the watch's automatic time adjustment.
- **Reads:** start a manual read or enable listening so Home Assistant can respond when the watch advertises a connection.

## Installation

You need a **Casio ABL-100WE**, Home Assistant with Bluetooth enabled, and an **ESPHome Bluetooth proxy that supports active connections**. This integration is experimental and has been tested with Home Assistant Core 2026.10.4.

<!-- ha-marketplace:exclude-start -->
[![Open in HACS or Home Assistant Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=MikelCalvo&repository=ha-casio-abl100&category=integration)
<!-- ha-marketplace:exclude-end -->

Add it as a **custom repository**, download it, and restart Home Assistant. Then use this button to set up the watch:

[![Add the installed integration to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=casio_abl100)

The [installation and first-read guide](docs/install.md#english) also covers manual installation.

## Example dashboard

The [optional Lovelace dashboard](docs/dashboard.md) puts your activity, connection controls, and watch settings in one view using built-in Home Assistant cards.

[![Casio dashboard in dark mode: watch status and activity on the left, alarms on the right](docs/images/dashboard.png)](docs/images/dashboard.png)

*Home Assistant screenshot in Spanish, with the original cards arranged in two columns.*

## Contributing

Found a bug or have an idea? [Open an issue](https://github.com/MikelCalvo/ha-casio-abl100/issues/new). If you'd like to send a patch, the [contributing guide](CONTRIBUTING.md) explains how to run the tests and what to remove from diagnostics before sharing them.

## License

[ISC](LICENSE). You can use, modify, and redistribute the code, including commercially, as long as you keep the copyright and permission notices.
