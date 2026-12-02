# Offline stock-card Casio dashboard

[Español](dashboard.es.md)

Generate a complete Lovelace dashboard using only `entities`, `button`,
`markdown` and `history-graph`. No HACS, custom JavaScript, credentials or network
is needed. The generator never contacts or modifies HA, ESPHome or the watch.
Opening the dashboard does not press anything. Installing it is a separate,
manual decision.

## Generate and use

Python 3.10+ with its standard library; no HA installation is needed to generate.
Run from the repository root:

```sh
python3 tools/generate_dashboard.py registry.json \
  --entry-id 'SELECTED_CONFIG_ENTRY_ID' --language en --output dashboard.yaml
# Spanish is the default. Omit --output for stdout.
```

Output is **indented JSON, also valid YAML 1.2**. A `.yaml` suffix does not imply
a PyYAML dependency. You may paste the whole document into the raw configuration
editor of a new Lovelace dashboard you manually create, not into a single-card
editor. Review the references before saving. No dashboard is installed for you.

Existing destinations, including the input, are refused. `--force` explicitly
permits replacement, **even of the input file**; do not use it on your only copy.
Without force, creation is exclusive and also refuses aliases/symlinks. Exit 0
means success; exit 2 is a fixed-message refusal that does not echo private IDs,
paths or registry contents. Input and file output must be ordinary regular files:
FIFOs, directories and symbolic links (including dangling links) are refused,
also with `--force`. The opened descriptor is checked before reading or truncating;
force does not authorize following a symlink. This file-path policy targets Linux.

Runnable example with **two fictional watches and customized entity IDs**:

```sh
python3 tools/generate_dashboard.py examples/dashboard-registry.synthetic.json \
  --entry-id selected-entry --language en --output my-example.yaml
```

[`examples/dashboard.synthetic.es.yaml`](../examples/dashboard.synthetic.es.yaml) is the generated example. Its entity IDs are fictional. Generate a copy from your own registry export.

## Exact input and selection contract

Supply a local copy/export of the **entity registry**, not device registry,
states, diagnostics, `secrets.yaml` or `core.config_entries`. No live export is
performed and no token is needed. If you already have a copy of
`.storage/core.entity_registry`, use that copy without editing the live file.
Treat the export as private and do not commit it.

Supported JSON forms:

1. Row list: `[{...}, {...}]`, such as an exported registry list result.
2. Storage wrapper: `{"data": {"entities": [{...}]}, ...}`.
3. Already-exported successful WebSocket response:
   `{"type": "result", "success": true, "result": [{...}], ...}`.

An unwrapped `{"entities": [...]}`, failed responses and duplicate JSON keys
are not supported. Each required selected row must include `config_entry_id`,
`platform`, `unique_id`, `entity_id`, and `disabled_by` (`null` means enabled).
Other fields are ignored.

Explicitly choose the `config_entry_id` on the intended watch's
`platform: "casio_abl100"` rows, not its MAC address. All **36 original entities**
are required and must be enabled. The tool never enables them: review a disabled
entity intentionally and re-export if appropriate. Registry-enabled is not the
same as available: entities may be `unknown`/`unavailable` until a successful read
or connection.

Resolution uses immutable entry + platform + unique-ID suffix, with one
consistent identity prefix across all required entities. Reconfiguration can
change the transport address while retaining the old identity prefix; the
current address is neither needed nor used. Customized entity IDs are preserved
exactly, never inferred from language or device name. Missing/duplicate mappings,
mixed identities, wrong domains, invalid types and malformed IDs are refused.
Other entries are ignored; unknown future entities are not added to the panel.

Importable pure API:

```python
from tools.generate_dashboard import build_dashboard
panel = build_dashboard(export, entry_id, language="en")
```

Returns a new deterministic dictionary, even when rows are reordered, without
mutating the input. Refusals raise `ValueError` with fixed messages. Output copies
only selected entity IDs, not MAC/unique-ID/registry internals. **It does not
anonymize entity IDs themselves**: private information you put in an ID remains
in its reference. Review both input and output before sharing.

## Daily view

There is one **Watch** page. It shows connection status, today’s steps, and the five alarms. **Beep on the hour** is the watch’s hourly chime. **Send changes** applies the alarms and chime together; **Discard** only clears the local edits. Changing the appearance of the dashboard does not remove entity IDs or Recorder history.

Where supported, the three shortcuts open the stock time zone and 12/24-hour controls. Selecting a primary zone also sets the watch to Home Assistant’s current time. Read the confirmation before making a change.

**Automatic time sync** turns the watch’s own time adjustment on or off. **Minute of the sync** is the minute past the hour (0–59), not an hourly schedule in Home Assistant. Connect manually and make the edit before **Refresh watch data**. The status shows the last observed value, not one guessed from a command. If the setting needs verification, the editors give way to **Verify time sync** on a usable manual connection. See the [clock recovery guide](auto-time-setting.md) before repeating any change.

The native device page keeps **Listen for the watch**, on-demand readings and technical details. Listening collects data in Home Assistant; it is not the watch’s time adjustment. In the single-cycle integration, each admitted automatic link reads once and closes. See [the dashboard guide](public-dashboard.md#english) for the controls at a glance.

## Verification and limits

Keep stub-based and real HA suites in separate processes:

```sh
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 python -B -m pytest \
  -p no:cacheprovider -q tests/dashboard \
  --ignore=tests/dashboard/test_dashboard_runtime.py \
  --ignore=tests/dashboard/test_friendly_templates_runtime.py
# Set CASIO_FRONTEND_SOURCE and TYPESCRIPT_PATH to include the compact frontend gate.
# Development interpreter with HA 2026.9.4 and its pytest plugin:
env -u PYTHONOPTIMIZE -u PYTEST_DISABLE_PLUGIN_AUTOLOAD \
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH='' python -B -m pytest \
  -p no:cacheprovider -o asyncio_mode=auto -q \
  tests/dashboard/test_dashboard_runtime.py tests/dashboard/test_friendly_templates_runtime.py
```

The composition test uses existing native fixtures and HA's actual registry row
formatter, sets up two entries, renames all selected entities, changes
transport without changing identity, reloads and exercises API/CLI. Only the
external exchange is synthetic: no real BLE/ESP or dashboard installation.

The optional `tests/dashboard/check_frontend.cjs` gate executes source-extracted
card/attribute-row `setConfig` methods and the actual button action chain from
**frontend 20260826.7**, commit
`380e9b5a81ada29a1d187b4123c54fb3d6fbcc89` (the version pinned by HA 2026.9.4).
It needs TypeScript and an upstream source copy containing the files listed in
`tests/dashboard/frontend-manifest.json`; it verifies their SHA-256 hashes first:

```sh
node tests/dashboard/check_frontend.cjs /path/to/frontend my-example.yaml
# Set TYPESCRIPT_PATH to the typescript module if Node cannot resolve it.
```

The compact-selector gate is `tests/dashboard/test_compact_frontend.py`, using
that same source directory via `CASIO_FRONTEND_SOURCE` and TypeScript via
`TYPESCRIPT_PATH`. It additionally pins the native select, more-info routing and
information-only row sources. It executes stock button configuration/render,
tap dispatch, confirmation acceptance/cancellation, and native chooser handling:
no render/open writes; unchanged/missing/invalid choices are ignored; one explicit
new choice targets only its selected entity. UI/transport adapters are inert.
The older `check_frontend.cjs` command above is legacy-only, not the compact
selector gate. It currently fails on both baseline and candidate at its stale
conditional-domain assertion (it excludes a valid button availability condition);
this is a harness defect, not a generator/frontend rejection. Use the Python
compact gate for the three selectors; no passing legacy JS gate is claimed.

This gate is **structural/action composition, not visual E2E**. Separately, an
authentic legacy-36 registry preview was inspected in desktop and 390px browser
viewports, without horizontal overflow and with working Information navigation.
That does not validate the new switch in a modern-37 registry, physical watch
writes or hardware acceptance. Future producer changes need new compatibility
checks, not an assumed automatic guarantee.
