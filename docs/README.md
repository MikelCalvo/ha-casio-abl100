# Documentation / Documentación

[Setup in English](install.md#english) · [Instalación en español](install.md#español) · [Project home](../README.md)

## Everyday use / Uso diario

| Topic | Guide |
| --- | --- |
| Dashboard | [English setup](dashboard.md) · [Instalación en español](dashboard.es.md) · [What the compact panel shows](public-dashboard.md) |
| Device page | [Agrupación, visibilidad y automatizaciones](device-visibility.es.md) |
| Connection and listening | [Conexión y borradores](streamlined-connection.es.md) · [Escucha automática](automatic-retained-session.es.md) · [Observación pasiva](passive-windows.es.md) |
| Alarms and hourly chime | [Editar alarmas](alarm-editing.es.md) · [Leer alarmas](native-alarms.es.md) · [Draft and readback contract](native-alarm-editing.md) |
| Time settings | [Clock controls](clock-controls.md) · [Automatic adjustment and recovery / Ajuste automático y recuperación](auto-time-setting.md) |
| Step history | [Dates, missing values and archive](step-history.md) |
| Bluetooth address | [Reconfigurar el mismo reloj](reconfigure.es.md) |

## Troubleshooting / Solución de problemas

| Symptom | What to check |
| --- | --- |
| No connection / No conecta | Confirm that the proxy supports active connections and is near the watch. Make sure a phone isn't taking the link. For a manual read, wait for the HA button to report `waiting` before opening `CNCT`. |
| Steps didn't update / No se actualizan los pasos | Check **Last synchronization / Última sincronización** and the step group's result. An advertisement, link or cleanup can succeed without new step data. Restored data is marked stale. |
| `ERR` on the watch / `ERR` en el reloj | Check the data result and cleanup independently. `ERR` occurred in some useful physical reads and writes. Its cause is still unknown. |
| An edit needs verification / Cambio sin verificar | Don't send it again. Use the read-only recovery steps for [automatic time adjustment](auto-time-setting.md) or [alarm drafts](native-alarm-editing.md). |

For debugging, see [initial connection results](initial-connect-observation.md) and [retained-link diagnostics](retained-failure-diagnostics.md). Review diagnostics before sharing them; don't upload registry exports, private Bluetooth addresses, raw BLE traffic or tokens.

## Protocol and development

- [Manual combined read](native-unified-sync.md), [interactive session](native-interactive-session.md) and [zone reads](native-zones.md)
- [Settings decoders](settings-read-contract.md), [write boundaries](settings-write-boundaries.md) ([español](settings-write-boundaries.es.md)), [format planner](format-write-boundary.md) and [clock encoding](clock-write-contract.md)
- [Why configuration is not a running-clock reading](clock-reading-limits.md)
- [Test setup and contributions](../CONTRIBUTING.md)

## Validation and historical notes / Validación y notas históricas

[Validation summary](validation.md) separates offline tests, installed revisions and physical observations. See the [Spanish validation checklist](usability-validation.es.md) for a new trial, or the original [alarm](native-alarm-validation.md) and [step](native-step-validation.md) reports. Their older entity counts and pending gates describe those checkpoints, not the current source.
