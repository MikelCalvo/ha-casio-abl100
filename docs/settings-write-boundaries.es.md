# Ajustes: qué está preparado y qué sigue bloqueado

El módulo **puro** prepara cambios de configuración conservando todos los bytes ajenos al cambio:

- Configuración de ajuste automático: habilitación y minuto, sin sincronizar la hora actual.
- Offset estándar, incremento DST configurado y código numérico de regla en un slot indexado.
- Bits ON/AUTO del DST principal, sin modificar el estado secundario ni la cola compartida.

Valida el paquete completo, tipos y valores antes de aceptar incluso una operación sin cambios. Rechaza estados desconocidos en lugar de sustituirlos por valores por defecto. Una comparación posterior distingue igualdad completa, diferencia en lo solicitado y alteración de campos que debían preservarse.

El módulo puro no envía BLE ni usa observaciones restauradas. Para el autoajuste los [controles nativos](auto-time-setting.md) añaden una operación explícita sobre la conexión existente, primera lectura del enlace, barrera duradera y reconciliación solo en un enlace sucesor acreditado. Los límites numéricos de zonas son los del byte, no una lista de zonas/reglas admitidas por el reloj.

Los [controles de hora](clock-controls.md) permiten elegir zonas compatibles, poner en hora el reloj principal de forma explícita y cambiar 12/24 h sin tocar otros ajustes básicos. Estos controles no habilitan escrituras periódicas.

Continúan fuera de alcance:

- **Leer la hora en marcha:** no hay una lectura validada de ninguno de los dos relojes. Conectar o consultar no pone el reloj en hora.
- **Cambiar tono de botones, luz o ahorro de energía:** el control de formato no modifica esos campos.
- **Temporizador:** faltan la correspondencia de cero/60 minutos, el estado de cuenta atrás y la conservación de la cola desconocida.

Las fuentes exactas, APIs y pruebas sintéticas se describen en [settings-write-boundaries.md](settings-write-boundaries.md). La [validación](validation.md) distingue lo observado en hardware de las pruebas sintéticas.
