# Compact time settings (offline source candidate)

Exactly three additive native select identities bring the registry from45 to48:
`primary_time_zone`, `secondary_time_zone`, `time_format_setting`. Every old
identity and compatibility control remains. These selectors never Apply or
Discard alarm drafts. Installation and physical acceptance are separate gates.

## Explicit choice only

The selectors invoke the original retained native clock owner. A current LOADED
entry, matching session/controller, connected usable link, exclusive operation
slot, fresh in-operation baseline and unblocked checked clock journal are
required. No selection connects, retries, changes automatic options or queues a
future write. Setup, restoration, rendering, ordinary Refresh and reload never
submit settings. Failed service calls remain failures, not optimistic targets.

Format state is the actual basic-settings observation. Named-zone state first
retains a valid **explicit memory-only alias** (including Madrid) bound to the
complete supported semantic configuration. Without it, a successful read or a
restored last-good observation displays a **canonical compatible configuration**:
primary UTC for standard0/DST0/rule0 with ON/AUTO both false, or Europe/Paris for
standard60/DST60/rule2 with known boolean ON/AUTO; secondary UTC or Asia/Tokyo for
standard0 or540/DST0/rule0. Paris is the protocol-reference representative shared
by Madrid, **not a city identity read from the watch**. No current DST state is
inferred from a clock, one offset or HA's default time zone. Missing, malformed,
unsupported or unknown-primary-flags configurations remain unknown.

External drift revokes an explicit association even if another supported
canonical configuration can be shown. Reload loses the memory-only alias (Madrid
may become Paris), not the observation. Observations retain original timestamps
with `fresh: false` after restore; no new read is implied. `profile_source` is
`explicit_association`, `observed_compatible_configuration` or `no_supported_match`.
Rendering creates no association or write and cannot clear a clock safety barrier.
Metadata distinguishes configuration from a running clock and includes original
clock operation/journal facts.

## Bounded profiles and wire

- **Primary:** UTC, Europe/Paris, Europe/Madrid. Existing `primary_intent` guards
  are retained: UTC requires fresh D/R00/00; Paris/Madrid require04/02. No family
  normalization or new DST setter. Madrid additionally requires the existing
  exact TZif transition/future-rule equivalence with Paris. A choice synchronizes
  the current HA instant: fresh complete GET1D00→1E00→1E01, three full preserved
  configuration SET frames (including unchanged secondary), exactly one09, then
  complete zone readback. Another aware instant is acquired immediately before09;
  crossing a DST configuration boundary withholds09 and leaves the barrier.
- **Secondary:** UTC and Asia/Tokyo only. Fresh source slot1 must have D/R00/00
  **and O00 or O24** (hex24 =36 quarter-hours =+540 minutes). Only1E01 byte4 may
  change. Entire shared1D (including opaque byte4), entire primary1E00 and every
  other secondary byte remain exact. Zero SET for no-op, otherwise one7B1E01;
  complete group readback, never09. No secondary active/AUTO claim is made.
- **Format:** `12h` / `24h`. Fresh GET13/12B→optional SET13/12B→GET13/12B.
  The accepted pure planner changes only byte1 mask01 and preserves every other
  bit; no17B padding, reconstructed defaults,11 or09 side effect.

GET uses the original metadata-resolved query characteristic, response=False;
SET uses the primary write characteristic, response=True. Existing owner,
notification subscription, deadlines and full-read cursor remain unchanged.

## Outcomes, uncertainty and recovery

`operation_result`, `config_result`, `submitted_count`, `att_completed_count`
are separate. ATT completion is transport evidence, not clock accuracy. Full
actual readback is published even on mismatch; opaque differences take priority
as preservation mismatch. Malformed readback retains the prior valid observation.

The existing journal schema/history is unchanged and contains no replay target.
Possible submissions are durably blocked before SET. Explicit hidden
`read_clock_configuration` now requires **complete supported zones plus12B13**
before clearing configuration-write admission. Zones alone cannot reconcile an
uncertain format write. That GET-only reconciliation does not resolve09 time
uncertainty, erase historical unknown09 or remove visual-check-pending. Existing
09 witnessed-ACK facts survive later operational/publication failures.

## Verification boundary

Real HA registry/service/state and native API tests replace only external device
IO and test-owned storage. Tests include all three selectors, exact48 identity
union, saved alarm draft revision6, unrelated observations, reload/no replay,
format FF/partial/cancel/mismatch/opaque failures, busy/disconnected/wrong-owner
refusals, two-entry target isolation, source-family rejection and09 ACK retention.
The historical preservation guard first removes the exact compact delta to
0ef6e3d before running all previous inverse/hash guards; no whole-function waiver.

No live HA, SSH, BLE, CNCT, firmware, automatic options, installation or physical
SET was used during implementation. In particular, actual secondary display/DST
effect and physical12/24 display remain untested. Source review and a coordinated
operator comparison are still required before declaring installed/physical success.
