# ABL-100WE format-only preparation

`format_write.py` is a pure planner and performs no I/O. The native `time_format_setting` selector uses it through the connected owner and journal; see [clock controls](clock-controls.md). A configuration readback is not a physical 12/24-hour display check.

## Proven representation

Public ABL traffic in [gshock_api, pinned commit 87044682](https://github.com/izivkov/gshock_api/tree/87044682e6f23f75c08cd59e7c07e8a88171af45) establishes twelve-byte GET13 and a twelve-byte format-only SET13, acknowledged by ATT Write Response. In `test_data/btsnoop_hci_ABL_2.log`, zero-based physical records 1318 → 1319 → 1321 show 12h → 24h by changing only byte1 mask01 while every non-format field is preserved. The concrete [Python encoder](https://github.com/izivkov/gshock_api/blob/87044682e6f23f75c08cd59e7c07e8a88171af45/src/gshock_api/iolib/settings_io.py) also uses twelve bytes, but reconstructs its buffer and is not used as an opaque-field preservation implementation.

That exact transaction has **no following GET13**. Other twelve-byte settings edits and seventeen-byte format writes have readbacks, but are separate corroboration, not a missing format-only roundtrip or a physical display assertion. Both accepted lengths can exist; that is not a reason to pad a twelve-byte baseline to seventeen. No capture or device identifier is redistributed here.

## API

- `FormatIntent(time_format=None)`: exact frozen intent; accepted targets are exact strings `12h` and `24h`. None means unchanged.
- `prepare_time_format(raw, intent)`: copy a complete twelve-byte `13` baseline, preserve all bytes/bits except requested bit01 in byte1, and return the existing frozen `SettingsPlan`. A no-op has `frame=None`; a requested no-op still records mask01, whereas absent intent records no editable bits. No unrelated baseline field is interpreted or reset.
- `compare_time_format_readback(plan, raw)`: validate the complete immutable plan, allowed masks and frame coherence, then compare all twelve bytes. Results are `verified`, `mismatch` (requested bit only) and `preservation_mismatch` (any other difference, with priority). Malformed input raises a fixed `ProtocolError`.

A plan is neither a fresh-read witness nor write authority. `verified` means complete configuration equality only, not freshness, causal acceptance, persistence across reconnection, or an observed 12/24 display. The native consumer now requires the existing owner, fresh read-modify-write, checked clock barrier, no automatic replay and actual following readback before configuration acceptance.

## Test scope

`tests/protocol/test_format_write_contract.py` uses invented nonzero opaque-byte buffers. It tests both transitions, immutable copies, no-op intent masks, strict envelopes/types, whole-buffer comparison and forged-plan rejection. Initial RED is the explicit absent-API assertion; subsequent semantic tests are coverage, not fifty-seven independently observed physical failures. Runtime and physical acceptance remain separate.

The tests exercise the planner, not the physical display. Device-specific limits are in [validation](validation.md).
