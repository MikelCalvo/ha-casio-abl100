# Initial native connect observation

This correction retains the **first unconfirmed native connection callback** in
one in-memory interactive controller. It adds no connection, query, write, retry,
wait, delay, publication, timeout or authority. The existing connection rejection,
cleanup and established-link-loss behavior remain unchanged.

The existing binary-sensor attributes report `failure_kind:
native_connect_unconfirmed`, `failure_stage: connect_callback`, and `native_status`.
Status is an exact signed 32-bit integer, including zero, or null for defensive
non-producer values. Zero with `connected: false` is still unconfirmed.

Integration diagnostics retain their seven-key `interactive_failure` envelope.
This event reports state `native_connect_unconfirmed`, source
`native_interactive.native_fault`, failure phase `connecting`, stage
`connect_callback`, and the sanitized status. Retained exception class and stable
code remain separate observations. Old native faults keep `native_link_loss` and
an unknown initiating phase; no exception text, addresses, payloads or tracebacks
are added.

The event does **not** prove that no RF link ever opened, that a particular request
was submitted successfully, or what caused an unsuccessful operation. It grants
no operational authority. A later positive callback can still permit the original
successful connect/read path, without erasing this first observation. Read the
operation result and cleanup result independently; this field is not a final
success/failure verdict or a demonstrated BLE repair.

Expected cleanup replies, repeated callbacks, prior close/cancellation and stale
post-close callbacks cannot replace the first observation. A fresh controller or
integration reload starts with no observation. Nothing is persisted or restored
as connection authority. Offline tests use actual HA button services and installed
native callback/protobuf filtering, with only the external wire synthetic; they do
not establish physical connectivity or recover earlier lost telemetry.
