# Pure clock preparation contract

This module is a **source-only prerequisite**, not installed controls, runtime
wiring, a generic opcode API, or permission to send SET. No transport or clock
read occurs. The caller must supply an aware reference immediately before any
future explicit SET; preparation itself does not establish freshness.

## Configuration group

`ClockConfigurationIntent` allows only primary/secondary standard UTC offsets
and primary DST ON/AUTO. Offsets are exact integers (not bool), −720 through
840 minutes inclusive in 15-minute steps. This is a conservative product/UI
restriction, **not** a proven model-wide accepted zone range. DST intentions
are exact bool or `None`; the intent must have the exact declared type.

`prepare_clock_configuration(dst, primary, secondary, intent)` decodes and
prepares the complete 15-byte `1D`, 7-byte `1E00`, 7-byte `1E01` group, including
empty/no-op intentions. It reuses the existing unchanged `settings_write`
helpers. Upper/unsupported primary DST flags refuse preparation even for a
no-op. Opaque bytes, configured DST increment, and rule are preserved exactly;
there is no raw rule, increment, or secondary active-DST editor.

The frozen `ClockConfigurationPlan` holds validated exact `SettingsPlan`
objects. Buffers are copied into immutable bytes. Direct construction rejects
malformed roles, masks, mutable values, opaque edits, unsupported edit fields,
non-product offset edits, and inconsistent optional frames. `frames` contains
only changed frames in `1D`, `1E00`, `1E01` order; an empty tuple is valid.

`compare_clock_configuration` checks the whole group, even unchanged frames.
It returns `verified`, `mismatch`, or `preservation_mismatch`; any preservation
failure anywhere takes precedence over intended mismatches. Malformed
input/type/index/plan raises `ProtocolError`, never a comparison result.
Structurally valid differing observations remain observable even if their
values are unsupported for preparation. Equality is configuration readback,
not proof of transport acceptance, causality, clock accuracy, or freshness.

## Primary running-time encoding

`build_primary_time_command(reference, time_zone)` requires the **exact**
`datetime` type (subclasses, strings, and date-only objects are rejected), with
an aware timezone. `time_zone` must be an exact nonempty string of at most 255
characters accepted by `ZoneInfo`; no coercion, host-local default, or fallback.
The supplied instant is converted using `astimezone(ZoneInfo(time_zone))`
exactly once. There is no additional DST adjustment and no current-time read.
ZoneInfo may load local timezone-rule data; no device/network IO occurs.

The target **local** calendar must be 2000…2099 inclusive. Python validates
the input calendar/leap day. Conversion, rather than the input UTC year,
determines whether the model calendar bounds are met.

The 11-byte binary (not BCD) command is:

```
09 YYlo YYhi MM DD hh mm ss iso_weekday fraction 01
```

The year is full little-endian year; ISO weekday is Monday=1…Sunday=7.
`fraction = microsecond * 256 // 1_000_000` floors the fractional byte. The final
`01` is copied from executable source, whose comment is `1 // or 0?`; its
semantics remain unresolved. Fraction precision is an encoding property, not
a transport-accuracy claim. Actual UTC instants cover DST spring jumps and
folds; repeated fall-back wall times can intentionally encode identically.

## Provenance and limits

- GShockAPI 1.7.6, commit `5b1043a888ea3d97331c0c701f2da776ff638d8f`,
  retained in the review packet's `clock-control-contract/public-sources/`:
  `io/TimeIO.kt` lines 135–159 define the binary fields and literal terminal
  byte. Lines 229–289 establish configuration-before-time initialization.
  The retained pinned file is the encoding oracle.
  No `calculateDSTDurationMs` code or its unit bug is ported.
- Official Casio module 3565 specifications state **Full Auto Calendar (2000
  to 2099)**: <https://support.casio.com/global/en/wat/manual/3565_en/UQIDSYfwyushue.html>.
  The parent retrieved this source; this slice performs no network retrieval.

The source sequence writes `1D` and two `1E` frames before `09`. This pure
encoder does **not** approve a `09`-only physical sequence. There is no secondary
HH:MM setter, running-clock GET/sensor/drift authority, generic facade, init,
service/entity/dashboard integration, installation, publication, or physical
trial. Lack of clock GET does not categorically forbid a later explicit SET,
but later acceptance must distinguish submission, ATT completion,
configuration readback, and independent visual clock comparison.

## Offline verification

`tests/protocol/test_clock_write_contract.py` uses source-derived vectors, not
device captures: sparse/no-op groups, strict types/ranges, malformed and
privacy-canary data, opaque-byte preservation, immutable buffers/results,
whole-group comparison priority, binary weekdays/fractions, leap day,
UTC/local year rollover, and DST spring/fall instants.

Exact initial tests, absent-module evidence, API-only scaffold, commands,
minimal environment, direct output, actual child exits, and SHA-256 manifests
are retained outside Git in the review packet's
`clock-codec-implementation/`. The initial missing-API RED establishes absence
only. The scaffold RED reaches public behavior boundaries and raises
`NotImplementedError`; it does not claim that every subsequent assertion in a
test ran. Final green is separately retained. No live actions are implied.

Final owning suite (including existing settings preparation). Run from the repository root with the test environment active:

```sh
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 \
PYTHONPATH="$PWD" \
python -m pytest -p no:cacheprovider -p pytest_asyncio.plugin \
-o asyncio_mode=auto tests/protocol -q
```

The initially attempted full-suite run omitted asyncio auto mode and failed
six existing unmarked async tests; that invocation failure is retained, not
classified as product RED. The corrected full suite passes 1603 tests; the
existing-only control passes 1506. Both have the same five dependency
deprecation warnings. The new module's owning suite passes 97 tests.
