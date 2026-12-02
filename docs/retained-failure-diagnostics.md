# Retained interactive failure diagnostics (offline candidate)

The existing authenticated Home Assistant config-entry diagnostics download gains
one additive `interactive_failure` object. The five steps fields retain their
previous expressions and meanings. This does not create an endpoint or a service.

The projection reads only the selected entry's exact retained
`NativeInteractiveSession` and its stored observations. It never calls authority,
usable, generation validation, device/API methods, starts tasks, or clears state.
An absent or borrowed controller reports `no_controller`; a controller without a
retained exception reports `no_exception`. Exact known exception types report a
fixed class label; all other types report `other` / `unknown_cause`. The source is
a fixed producer label, not a filename from an exception.

An exact `_NativeFault` reports `native_link_loss`, with its allowlisted native
stage and signed 32-bit integer status (not boolean). Its stage describes the
producer's observed link-loss boundary, not the original connection failure.
Status is never parsed from text or arbitrary exception attributes. A retained
exception alone does not prove native link loss or identify a BLE cause.

`exception_code` is always present and nullable. For runtime literals, only an
exact `RuntimeError` with an exact one-element tuple of exact string args can
match these fixed component literals (no formatting or substring matching):

| Retained literal | Fixed code |
| --- | --- |
| Native connection not confirmed | `native_connection_unconfirmed` |
| Native proxy generation changed | `reader_guard_revoked` |
| Native API generation unavailable | `api_generation_unavailable` |
| Native operation no longer active | `api_operation_inactive` |
| Native wait invalidated | `native_wait_invalidated` |
| Native link unavailable | `adapter_link_unavailable` |
| Unified link closing | `unified_link_closing` |

Exact component `ReadError` maps only these exact one-string args to fixed
codes: `Invalid unified response` → `unified_response_rejected`,
`Invalid unified phase` → `unified_phase_invalid`, and
`Invalid unified framing` → `unified_framing_invalid`. `ProtocolError` has no code.
Unknown values, malformed args and subclasses have no code.

An exact `BluetoothGATTAPIError` can report `native_gatt_error` and a signed
32-bit exact integer `native_status` (including zero), only from its exact
`aioesphomeapi.model.BluetoothGATTError.error` record field. Address, handle and
message are not inspected. Without an exact `_NativeFault`, stage remains null
and phase unknown; this does not classify link loss. An exact `_NativeFault`
still overrides status/stage/source/state/phase, even if its status is invalid;
the independent GATT code remains. The seven-key schema is unchanged.

This adds the missing retained clock-rejection / GATT scalar observation, not
new device operations. The earlier live clock rejection variant and later steps
GATT status remain unknown until a separately authorized observation.
A code describes only a matching retained value: it proves neither the raising
site, first fault, initiating phase, nor an RF/phone/physical cause. It does not
change the native-fault fields or repair connection behavior. Retention is in
memory only; restart or controller replacement loses the previous observation.

`failure_phase` remains `unknown` except for the existing exact `_NativeFault`
`connect_callback` observation (`connecting`): final `closed`, `connect_failed`,
or another native stage cannot truthfully identify the initiating phase. No traceback,
frame, filename, exception message, args, notes, chain, locals, address, identity,
configuration, desired value, or credential is exposed. Frame detail is omitted
rather than guessing from an unwinding traceback. The root stores its caught
exception after reader unwinding; this is not a guarantee of the deepest first
fault, particularly for cancellation or an error replaced within a dependency.

Offline tests exercise the actual diagnostics function and unchanged root's
retention with synthetic lookup failure. They establish observation/privacy
behavior only, not a physical failure diagnosis. **No BLE cause/fix established.**
No live access, new CNCT request, GET/SET, install, reload, options/listener change,
or device gesture was performed or authorized by this candidate.
