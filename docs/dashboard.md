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
`platform: "casio_abl100"` rows, not its MAC address. The **36 base entities** are required and must be enabled. The generator recognizes 50 roles in total, including optional listening and clock controls. Optional clock groups can be absent, but a group that is present must be complete. The tool never enables them: review a disabled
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

After you press **Connect watch**, the header asks you to open CNCT when Home
Assistant is ready for it. It shows **Connecting…** while preparing the link and
only says the watch is ready once the connection is usable.

At rest, the header distinguishes active listening, passive capture, an unavailable
proxy and disabled automation. Listening means an observer is registered, not
that the watch is in range or connected. The last automatic attempt shows its
time and outcome. It records reads started by the listener, even if CNCT
triggered the advertisement; a read started from a Home Assistant button does
not replace it. **Last successful step read** shows when steps last came in,
manually or automatically, even if the latest attempt failed. If the count is
still showing the last known value (for example, after a restart), the panel
labels it without hiding the number. The note disappears once a new step read
succeeds, even if the count stays the same.

Diagnostics show up to eight finished attempts, including failures. Home
Assistant keeps them locally for each watch across reloads and restarts, even
when listening is disabled. The update does not backfill earlier attempts.
Passive capture does not count as an attempt. For an existing dashboard,
regenerate the YAML and update it manually.

The native device page keeps **Listen for watch**, on-demand readings and technical details. Listening collects data in Home Assistant; it is not the watch’s time adjustment. In the single-cycle integration, each admitted automatic link reads once and closes. See [the dashboard guide](public-dashboard.md#english) for the controls at a glance.

## Verification and limits

See [Contributing](../CONTRIBUTING.md#tests) for the separate dashboard and real HA suites. The composition tests use HA's actual registry row formatter, two entries, custom entity IDs and a transport-address change. The external watch and proxy are synthetic.

The frontend cases in [`test_compact_frontend.py`](../tests/dashboard/test_compact_frontend.py) and [`test_compact_published_chooser_runtime.py`](../tests/ha/test_compact_published_chooser_runtime.py) use a [Home Assistant frontend source checkout at `380e9b5`](https://github.com/home-assistant/frontend/tree/380e9b5a81ada29a1d187b4123c54fb3d6fbcc89) (`20260826.7`). Set `CASIO_FRONTEND_SOURCE` to the checkout root and `TYPESCRIPT_PATH` to an installed TypeScript module if Node cannot resolve it. The tests verify upstream file hashes against the [manifest](../tests/dashboard/frontend-manifest.json) and additional pins in the test. This is the source pin for these tests, not a required frontend version for dashboard users.

The tests exercise stock card configuration, confirmation and the native chooser. Opening a control does not write; a valid new selection can call the entity service. These are structural and action checks with inert adapters, not a visual browser test or a hardware test. The older `check_frontend.cjs` uses a stale conditional-domain assertion and is not the current gate.
