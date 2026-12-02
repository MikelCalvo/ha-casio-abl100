# Contributing

[Project overview](README.md) · [Documentation](docs/README.md) · [Issues](https://github.com/MikelCalvo/ha-casio-abl100/issues)

## Reporting a problem

Include the integration commit, Home Assistant and ESPHome versions, the proxy type and connection mode, what you did, and what Home Assistant and the watch each reported. For a failed read, the per-group result and cleanup result are more useful than just `ERR`. Share only redacted diagnostics. Keep Bluetooth addresses, tokens, raw captures and entity-registry exports out of issues and patches. The default local dashboard filenames are ignored by Git; still check every staged file before committing.

## Submitting a change

Fork the repository and create a branch from `main`. Keep the change focused, run the relevant tests below, and open a pull request against `main`. Describe what changed and which checks you ran. If you also tested with a watch, include the model and proxy setup without sharing device identifiers.

## Tests

Use an isolated Python 3.14 environment. The reference setup is Home Assistant `2026.10.4`, `pytest-homeassistant-custom-component==0.13.375`, pytest `9.0.3` and aioesphomeapi `46.6.0`. Install the dependencies in the virtual environment, not on a running Home Assistant host:

```sh
python3.14 -m venv .venv
. .venv/bin/activate
python -m pip install 'homeassistant==2026.10.4' \
  'pytest-homeassistant-custom-component==0.13.375' 'pytest==9.0.3' \
  'aioesphomeapi==46.6.0' 'pytest-asyncio==1.4.0'
```

Some Home Assistant integrations install their own pinned dependencies when first loaded. Let this happen only in the isolated test environment. Run from the repository root. Keep the stub and real Home Assistant suites in separate Python processes, with assertions enabled:

```sh
# Protocol and HA boundary stubs, with synthetic inputs.
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" \
  python -B -m pytest -p pytest_asyncio.plugin -p no:cacheprovider \
  -o asyncio_mode=auto -q tests/protocol tests/ha \
  --ignore-glob='tests/ha/*runtime*.py' --ignore=tests/ha/test_spec_diagnostic_boundary.py

# Real HA registries, services and lifecycle, with synthetic watch/proxy I/O.
env -u PYTEST_DISABLE_PLUGIN_AUTOLOAD -u PYTHONOPTIMIZE \
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" \
  python -B -m pytest -p no:cacheprovider -o asyncio_mode=auto \
  -q tests/ha/*runtime*.py tests/ha/test_spec_diagnostic_boundary.py

# Dashboard generator and frontend gate.
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" \
  python -B -m pytest -p no:cacheprovider -q tests/dashboard \
  --ignore-glob='tests/dashboard/*runtime*.py'

# Real HA registry-to-dashboard and template composition.
env -u PYTEST_DISABLE_PLUGIN_AUTOLOAD -u PYTHONOPTIMIZE \
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" \
  python -B -m pytest -p no:cacheprovider -o asyncio_mode=auto \
  -q tests/dashboard/*runtime*.py
```

For the full commands above, set `CASIO_FRONTEND_SOURCE` to the upstream source checkout pinned in the [dashboard guide](docs/dashboard.md#verification-and-limits) and `TYPESCRIPT_PATH` to an installed TypeScript module (unless Node resolves `typescript` itself). The source pin is independent of the Core version used for runtime tests. Without that checkout, omit `tests/ha/test_compact_published_chooser_runtime.py` from the real HA selection; the dashboard-only frontend cases skip when `CASIO_FRONTEND_SOURCE` is unset.

Use synthetic inputs for fixtures. A passing test run with simulated Bluetooth does not validate the physical watch, firmware, display or radio link. Keep hardware observations tied to the revision actually tested. See [validation](docs/validation.md) for the distinction.

## Changes to readings or settings

Preserve existing entity IDs, the date and timestamp of retained observations, and any pending write recovery. Do not turn a restored value into a fresh baseline or retry an uncertain settings write. Include a focused regression if you change watch I/O, configuration entry behavior or the dashboard's action routing. When changing user guidance, update the English and Spanish guides that describe the same flow.

## HACS and Marketplace

The README links open this project as a custom repository, not a catalog listing. [Catalog inclusion](https://contributors.home-assistant.io/marketplace/guides/catalog/) requires passing HACS and Hassfest checks, a published GitHub release, and a pull request to `hacs/default`. The validation workflow does not publish releases.

## Protocol references

Protocol facts were cross-checked against [izivkov/gshock_api](https://github.com/izivkov/gshock_api/tree/ae817310dd9551d5e6e53ee61d89af4e8d954767), [GShockAPI 1.7.6](https://github.com/izivkov/GShockAPI/tree/5b1043a888ea3d97331c0c701f2da776ff638d8f), [CasioGShockSmartSync](https://github.com/izivkov/CasioGShockSmartSync) and [casiosync](https://github.com/taviso/casiosync). The [Casio module 3565 manual](https://support.casio.com/global/en/wat/manual/3565_en/UQIDSYhietkkjq.html) documents five alarms and a separate hourly signal. These are references, not runtime dependencies. The repository does not redistribute casiosync code or third-party raw captures.
