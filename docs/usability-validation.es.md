# Lista de comprobación para una prueba física

La prueba offline (reloj y proxy sintéticos), la instalación de una revisión y lo que ocurra en el reloj son resultados distintos. Publicar código no lo instala. Consulta [las muestras ya observadas](validation.md) antes de diseñar otra prueba.

## Preparación

- Anota la revisión instalada y el modo de conexión seleccionado. Conserva los IDs, personalizaciones, lecturas previas y barreras de reconciliación.
- Usa un proxy ESPHome con conexiones activas y deja el reloj cerca. Si el móvil compite por el enlace, cierra su aplicación sin desemparejar ni restablecer el reloj.
- Para la primera prueba, deja todas las opciones automáticas desactivadas y sigue la [lectura manual](install.md#primera-lectura). No combines una prueba de lectura con escrituras de ajustes.

## Si quieres probar la escucha automática

1. Activa solo la [escucha retenida](automatic-retained-session.es.md). No la confundas con la [observación pasiva](passive-windows.es.md), que no conecta.
2. Anota al principio el valor y la fecha de la última sincronización. Activar o recargar no debe convertir anuncios antiguos en conexiones ni aplicar borradores.
3. Separa en tu registro una oportunidad manual (`CNCT`) de una observada sin tocar el reloj. Un anuncio cercano a una hora esperada no identifica su causa.
4. Comprueba que se recibe una lectura con fecha nueva o una observación más reciente para la fecha actual. Registra el resultado por grupo, el estado del enlace, el cierre y, si la viste, la pantalla del reloj.
5. Tras la lectura se espera un cierre normal con una sola lectura automática. No se esperan refrescos cada 30 segundos, un enlace permanente ni una reconexión inmediata. Si algo falla, conserva el resultado del primer intento. No repitas hasta obtener un éxito para presentarlo como fiabilidad.

## Panel e historial

- El [panel compacto](public-dashboard.md#español) muestra pasos, alarmas y ajustes horarios en una sola vista. La ficha del dispositivo conserva la escucha y el diagnóstico. Comprueba también el aspecto en móvil.
- **Enviar cambios** y **Descartar** actúan sobre el borrador de alarmas; abrir el panel o editar el borrador no escribe en el reloj. Los ajustes horarios son controles independientes. Un cambio incierto debe seguir su [procedimiento de lectura y recuperación](auto-time-setting.md#en-español), no reenviarse.
- Una recarga no equivale a una lectura nueva: los valores restaurados conservan fecha y timestamp, pero no se marcan como frescos. Un hueco del historial no es cero. El gráfico estándar usa Recorder; no importa retroactivamente los días del reloj.

Las pruebas físicas de escritura se hacen por separado. Sigue la [guía de alarmas](alarm-editing.es.md) o los [límites de ajustes](settings-write-boundaries.es.md) y no uses comandos genéricos ni valores copiados de otro modelo.
