# Ficha del Casio: entidades, visibilidad y automatizaciones

**En Home Assistant 2026.10.4, la ficha nativa muestra las 50 entidades del Casio si todas están habilitadas.** La opción **Visible** no quita una fila de la ficha: la deja en su tarjeta con la indicación «oculta». **Configuración** y **Diagnóstico** son tarjetas visibles, no secciones plegadas para guardar controles menos usados. La cuenta de entidades también incluye las filas ocultas.[1][2]

## Instalaciones existentes y nuevas

Con esta versión de la integración, el alta o la recarga de la entrada aplica la agrupación de Home Assistant sin crear entidades nuevas. Si las 50 entidades están habilitadas, el reparto es:[1][4]

| Tarjeta | Entidades | Contenido |
| --- | ---: | --- |
| Controles | 18 | Lectura conjunta y de la conexión activa, conexión manual, escucha y edición de alarmas/SIG. |
| Sensores | 2 | Pasos de hoy y última sincronización. |
| Configuración | 12 | Zonas, formato, ajuste automático y acciones y borradores para ajustar la hora. |
| Diagnóstico | 18 | Observaciones de alarma, señal, conexión y configuración, y lecturas por grupo. |

Home Assistant conserva los IDs, nombres personalizados, etiquetas, categorías de la lista de entidades y preferencias de visibilidad y habilitación. No se toca `.storage` manualmente, ni hay que eliminar y volver a añadir el reloj. Para una vista diaria con menos filas, usa el [panel Casio](dashboard.es.md).

## Visibilidad y destinos de automatizaciones

- Esta versión no cambia los valores de visibilidad ni habilitación. `entity_registry_visible_default=False` solo se aplicaría al crear una fila; no volvería a ocultar una entidad que el usuario haya hecho visible. Una tarjeta Lovelace con un `entity_id` explícito puede seguir mostrando su estado.[3][4]
- **Configuración y Diagnóstico pueden cambiar los destinos indirectos.** Las acciones que solo expanden entidades principales excluyen esas categorías al resolver un dispositivo, área o planta, también si se llega a ellos por una etiqueta. Una etiqueta aplicada directamente a una entidad visible no tiene ese filtro de categoría. Las acciones dirigidas a un `entity_id` explícito siguen funcionando si la entidad está habilitada y disponible. Revisa las automatizaciones que dependan de destinos indirectos para una entidad que cambió de tarjeta; usa su ID si la acción debe seguir llegando a ella.[5]
- **La categoría también puede afectar a la exposición predeterminada a asistentes de voz.** Home Assistant distingue esa decisión automática de la exposición que hayas configurado expresamente por entidad. Si usas un asistente, revisa qué entidades Casio están expuestas después de actualizar.[6]
- Ocultar una entidad también cambia la expansión indirecta, sin quitar la fila de la ficha. Si ya cambiaste **Visible** y quieres deshacer ese cambio, abre **Ajustes → Dispositivos y servicios → Entidades**, selecciona esa entidad por su ID y restaura solo la opción **Visible** a su valor anterior. No toques **Habilitada** ni uses «Restablecer IDs de entidad».

## Verificación

Se usaron Core `2026.10.4` y la lógica de la ficha y las filas Lovelace del frontend que fija su manifiesto, `20260930.5`. Con un registro sintético de 50 entidades, al ejecutar esos métodos de renderizado de origen se obtuvieron 50 filas antes y después de ocultar una; la referencia explícita del panel conservó su estado. Es una reproducción de la lógica de origen, no una prueba visual de un navegador conectado a una instalación.

[`tests/ha/test_device_visibility_runtime.py`](../tests/ha/test_device_visibility_runtime.py) comprueba el reparto exacto para un alta nueva y al recargar 50 filas ya guardadas sin categoría. Verifica los IDs, las personalizaciones y el registro ajeno, y que los servicios explícitos de borrador de reloj siguen funcionando. Las pruebas de visibilidad también ejercitan una automatización de HA sobre borradores de alarma y comprueban que Recorder conserva las transiciones originales bajo el mismo ID. El reloj y el proxy son sintéticos; no se ha cambiado ninguna instalación.

## Sources

[1] https://github.com/home-assistant/frontend/blob/901c0a61ad44c7f52f50a986f6b5a81371f97a0a/src/panels/config/devices/ha-config-device-page.ts — Frontend: agrupación de la ficha del dispositivo
[2] https://github.com/home-assistant/frontend/blob/901c0a61ad44c7f52f50a986f6b5a81371f97a0a/src/panels/config/devices/device-detail/ha-device-entities-card.ts — Frontend: renderizado de entidades habilitadas y ocultas
[3] https://github.com/home-assistant/frontend/blob/901c0a61ad44c7f52f50a986f6b5a81371f97a0a/src/panels/lovelace/components/hui-generic-entity-row.ts — Frontend: resolución explícita de una entidad Lovelace
[4] https://github.com/home-assistant/core/blob/2026.10.4/homeassistant/helpers/entity_registry.py — Core: alta y reutilización de filas del registro
[5] https://github.com/home-assistant/core/blob/2026.10.4/homeassistant/helpers/target.py — Core: resolución de destinos indirectos
[6] https://github.com/home-assistant/core/blob/2026.10.4/homeassistant/components/homeassistant/exposed_entities.py — Core: exposición predeterminada y explícita a asistentes de voz
