# Public Casio dashboard / Panel público Casio

## Español

**Reloj** reúne los pasos, las alarmas y los controles de hora. **Pitido a cada hora en punto** se envía al reloj junto con las alarmas al pulsar **Enviar cambios**.

**Puesta en hora automática** activa o desactiva el ajuste propio del Casio. **Minuto de sincronización** fija el minuto dentro de la hora: 30 significa `:30`. No programa una tarea en Home Assistant. Conecta y edita antes de **Actualizar datos del reloj**. Si aún no se ha verificado el último cambio, conecta y usa **Verificar puesta en hora** siguiendo la [guía de recuperación](auto-time-setting.md#en-español). No lo reenvíes.

No hay página de Información en Lovelace. La [ficha del dispositivo](device-visibility.es.md) conserva **Escuchar reloj**, las lecturas y los sensores de diagnóstico. Generar el panel no cambia el registro de entidades.

## English

**Watch** holds today’s steps, alarms, and time controls. **Beep on the hour** is sent alongside alarms when you press **Send changes**.

**Automatic time sync** turns the watch’s own adjustment on or off. **Minute of the sync** sets the minute past the hour: 30 means `:30`. It does not schedule an action in Home Assistant. Connect and edit before using **Refresh watch data**. If the last change still needs verification, connect and use **Verify time sync** following the [recovery guide](auto-time-setting.md). Do not resend it.

There is no Information page in Lovelace. The [native device page](device-visibility.es.md) retains **Listen for the watch**, on-demand reads, and diagnostics. Generating the dashboard does not change the entity registry.

## Generation / Generación

Use [the English instructions](dashboard.md) or [las instrucciones en español](dashboard.es.md). The generator uses only stock Lovelace cards and the IDs of the selected watch. It does not contact Home Assistant or replace a stored panel. Keep registry exports and generated real IDs private.
