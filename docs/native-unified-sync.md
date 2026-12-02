# Native unified read

**Read watch data** (`read_all`, Spanish **Leer datos del reloj**) starts one explicitly requested native ESPHome transaction. Setup does not contact the watch by itself. For the manual procedure, see [First read](install.md#first-read).

`auto_read_steps` is still steps only. `auto_read_all` is the optional automatic form of this combined transaction. The separate `auto_connect_retained` mode uses the [interactive owner](native-interactive-session.md#automatic-retained-connection-and-daily-use-source) for one read and closes the original link without a scheduled refresh. `observe_windows` is [receive-only](passive-windows.es.md) and never connects. All four options default to off, are mutually exclusive, and must be off to reconfigure the watch's address.

## One owner, fixed order

The entry registers the request before awaiting the existing device mutex. It
selects the existing native ESPHome proxy and waits for a fresh, exact-address
advertisement. Non-native sources are refused, without a Bleak fallback or new
API client. The unchanged `NativeRead` owns one connection/discovery generation
and one outer disconnect. The new subclass borrows this link for exactly:

1. Alarms/SIG: GET `15`, then GET `16`.
2. Steps/history: subscribe DRSP and Convoy, send `0011000000` on DRSP.
3. Zone/DST configuration: `1D00`, `1E00`, `1E01`.
4. Basic settings: GET `13`.
5. Automatic-time configuration: GET `11`.
6. Encoded timer configuration: GET `18`.

ALL_FEATURES notification acquisition and its CCCD enable happen once; steps
reuse this channel. DRSP/Convoy metadata is resolved only after alarms complete,
so missing step metadata cannot block a validated alarm observation. Discovery
supplies every handle. No one-shot reader is called and no inner disconnect is
hidden. No GET22/10, GET23, initialization, END, SET, time synchronization,
pairing, reset, reconnect, retry or firmware change is introduced.

For this unified invocation, the first disconnect or error after an affirmative
BLE connection permanently ends operational authority. A later connected callback
without another CONNECT cannot restore it or its removed notifications. No later
requests or group commits are allowed; earlier committed groups remain intact.
This BLE lifetime is separate from the API generation: bounded cleanup is still
permitted on the original valid generation, never on a replacement. An initial
unconnected callback before establishment is not itself terminal.

## Independent observations, not atomic whole-watch success

Each group validates all its frames with the existing immutable parser, drains
adjacent callbacks, closes its local receiving state, then checks owner,
generation, link and outstanding caller cancellation. Value, aware UTC timestamp
and freshness commit synchronously before the next group. Deferred observers
cannot undo a commit if an observer or its scheduler fails.

A later error stops remaining groups, but keeps earlier committed observations.
Failed/unattempted groups retain last-good values and timestamps with freshness
false. A cleanup-only failure likewise keeps all valid observations but prevents
overall success. Caller cancellation/unload wins over backend and cleanup errors;
owned finite cleanup is joined, including repeated cancellation. Queue waiters
own neither active readiness nor freshness. The current component caches the six
validated semantic groups privately and restores them after reload with original
timestamps and `fresh: false`, retaining entity registry identities. It does not
restore a session, owner, task or automatic activation. See the
[interactive observation limits](native-interactive-session.md#truthful-status).

The button exposes only bounded status attributes:

- `phase`: idle, waiting, reading, closed; `wait_expires_at`: aware timestamp/null.
- `result`: never, success, partial, failed, cancelled.
- `group_results`: exactly alarms, steps, zones, basic_settings, auto_time, timer;
  each not_attempted, reading, success or failed.
- `cleanup_result`: not_attempted, success or failed. No disconnect submission
  after invalidated generation is represented as a successful cleanup.

A partial/failed read raises the fixed translated `sync_read_failed` error while
completed groups remain visible. Backend text is not copied into public status,
exception arguments, translation placeholders or component logs. Exception
causal chains remain useful internally. The wire has no transaction IDs: phase
checks reject matching unsolicited-before-invocation and duplicate/adjacent
frames, but cannot prove peripheral causality of an identical late response.
Unrelated notifications do not refresh another group. Real installed API methods
retain address/handle filtering.

## Read entities and current inventory

The unified read added these four entities. They are part of the current inventory of 50; the original 15-to-19 increase describes the first combined-read revision. Existing identities and individual actions are preserved.

- `read_all`: Read watch data / Leer datos del reloj.
- `time_format`: Time format / Formato horario, `12h` or `24h`;
  `button_tone_enabled`, `light_duration_mode` (short/long), `fresh`, `last_read`.
  No public power-saving capability assertion is made.
- `automatic_time_adjustment`: Automatic time adjustment / Ajuste automático de
  hora, enabled/disabled translated enum; `adjustment_minute`, `fresh`,
  `last_read`. In the current component, a valid observation with unknown enable
  is HA `unknown`, with freshness, its original timestamp and observed adjustment
  minute (possibly null); never-read remains unavailable. Unknown is never disabled
  or an invented minute. Reading this configuration does not set or synchronize
  time. This source behavior does not retroactively validate the historical
  unavailable observation below.
- `timer_encoded_duration`: Timer encoded duration / Duración codificada del
  temporizador, encoded arithmetic seconds (unit `s`); `encoded_hours`,
  `encoded_minutes`, `encoded_seconds`, `fresh`, `last_read`. This is not a running
  countdown. Encoded zero stays zero; no zero-to-60-minute interpretation exists.

Zone configuration and record dates are not current running-clock entities.

## Local observations

Home Assistant restores validated values from an entry- and address-bound local Store with their original timestamps and `fresh: false`. Stored observations are not a fresh baseline for a write. The Store does not retain raw frames or live link state and is not encrypted. It is separate from Recorder and is not a backup. Changing the transport address invalidates the old observations; removing the entry removes its cache.

## Cooperative timing envelope

No timeout was increased. With the existing backend's cooperative bounds, a
conservative serial envelope is 360 s advertisement admission + 30 s connect
(and up to 5 s connect-failure cleanup) + 10 s discovery + six 10 s subscription/
CCCD stages + nine 10 s query-write stages + nine 12 s response waits + 5 s outer
disconnect = **668 s**, plus event-loop scheduling. Query writes without response
usually complete synchronously but are counted conservatively. The step group's
three notifications carry one 400-byte transfer, not three full-record waits.
Each notification acquisition is shielded and joined using the accepted finite
backend helper. This is a cooperative bound, not a hard deadline against an
uncooperative backend, OS pause or host failure; it is not a new watch timeout.
Do not wrap the service in a shorter controller timeout and infer a device fault.

## Validation limits

Tests traverse real HA setup, registry, `button.press`, session, installed
`APIClient` bodies, framing and parsers. Only external native connection messages
are synthetic. The decisive fake feeds request-provided append/completion
predicates, including wrong address/handle and service-DONE replies; two entries
share one wire. Separate offline suites exercise borrowed-group framing.

## Historical physical joint read — 2026-10-18

Component revision `e3690ff299d907b2867d19c65287fc9e19cce392` passed independent
SPEC and QUALITY review, was installed reversibly, and completed one coordinated
joint physical request on 2026-10-18. HA published alarms/SIG, 1,807 current-date
steps with history, zone configuration, basic settings and encoded timer data.
The operator affirmed the read and later reported 1,854 steps; that later count
was not another synchronization. Session and cleanup succeeded; the four manual
owners returned idle, the proxy was free and complete postflight passed.

The external operational result is a **narrow partial acceptance**: five groups
were observable and fresh, while automatic-time adjustment remained unavailable
and **unverifiable** because HA suppressed its extra metadata. Full-data and
full-trial acceptance remained false. This does not prove a new unknown flag,
minute, freshness or persistence for that setting. Group enums alone do not
provide the missing evidence. Newly added settings were not individually
compared on the watch display.

The watch ended in **ERR despite those published observations**. Its cause,
everyday reliability and the earlier connection/CCCD failures remain unresolved;
this transaction is not presented as their fix. The historical failures are not
erased by a later useful sample. See [validation](validation.md) for the exact
installed boundary, values, unknown history and retained historical gates.

## Optional automatic unified consumer

`auto_read_all` is a strict, default-off boolean. Conflicting or malformed stored options fail before platform setup. Invalid option submissions leave the entry unchanged. A valid save reloads only that entry. No entities or identities are added by the automatic read. With all four options off, there is no integration-owned observer.

All mode attaches one local RAW handler to the selected HA-owned native ESPHome
API generation and one passive generation-maintenance timer. It sends no new
advertisement subscription/unsubscription, scanner request or API-client request.
Only a live exact-target packet carrying a recognized normalized model name and
actual address type 0/1 qualifies; a cached name/type cannot replace those fields.
The existing advertisement-data parser decodes the live payload. This conservative
heuristic does not recognize CNCT or guarantee a request for every physical gesture.

The first qualifying packet **delivered while bound/armed** creates a private,
single-use admission tied to the session, proxy entry and runtime/client/API
connection/proxy/disconnect-callback collection. Under the existing mutex and again
at consumption it checks owner, LOADED state, exact generation, cancellation and
finite nonfuture age at most five seconds. It uses that packet's address type,
without a second RAW wait. Invalid/reused tickets reject, never fall back to manual
waiting. Zero-argument manual calls still wait for a subsequent RAW packet.

A qualifying burst is consumed before busy, suspension, task occupancy or scheduling
checks. No automatic lock queue or retry follows success, partial data, failure or
busy refusal. A host-ingress timestamp gap of at least 30 seconds permits a later
burst even for identical payloads suppressed by ordinary HA callbacks. This time
is local host receive time, not an RF timestamp. Public metadata only suppresses
setup/resume windows; neither metadata nor the maintenance timer authorizes a read.

Maintenance detaches the old handler before reattaching on the same selected proxy
source's new usable generation, preserves the burst claim, and revokes old queued
tickets. It never migrates sources or reads. No guarantee covers packets before
setup or during unavailability/rebinding. Stop/unload removes only owned original
handles and joins cooperative cleanup under repeated cancellation; refused unload
retains observed claims. Native transport, query order, group commits, link latch,
timeouts and cleanup remain unchanged.

The October manual sample above belongs to `e3690ff`. It does not validate `auto_read_all`. A later [automatic physical sample](validation.md#observed-single-cycle-read) used the separate retained reader on another revision, not this automatic unified mode. General reliability and the cause of the historical watch `ERR` remain open.
