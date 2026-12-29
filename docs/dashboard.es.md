# Panel Casio con tarjetas estándar (sin conexión)

[English](dashboard.md)

Genera un panel Lovelace completo con `entities`, `button`, `markdown` e
`history-graph`: sin HACS, JavaScript personalizado, credenciales ni red. El
programa no consulta ni modifica Home Assistant, ESPHome ni el reloj. Abrir el
panel no pulsa botones. La instalación del panel es una decisión manual aparte.

## Generar y usar

Python 3.10+ y biblioteca estándar; no hace falta instalar HA para generar.
Desde la raíz del repositorio:

```sh
python3 tools/generate_dashboard.py registry.json \
  --entry-id 'ID_DE_LA_ENTRADA_SELECCIONADA' --output dashboard.yaml
# Español por defecto; inglés con --language en. Sin --output: stdout.
```

La salida es **JSON indentado, que también es YAML 1.2 válido**. La extensión
`.yaml` no implica una dependencia de PyYAML. Se puede pegar el documento completo
en el editor de configuración sin procesar de un panel Lovelace nuevo que usted
cree manualmente. No pegarlo en la configuración de una sola tarjeta. Revise las
referencias antes de guardar. No se instala ningún panel automáticamente.

No sobrescribe archivos existentes, tampoco la entrada. `--force` permite
explícitamente reemplazar el destino, **incluso el archivo de entrada**; evítelo
con la única copia de un registro. El éxito devuelve 0; un rechazo devuelve 2 con
un mensaje fijo que no imprime rutas, identificadores privados ni contenido del
registro. La creación sin `--force` es exclusiva, también ante alias/symlinks.
La entrada y el destino deben ser archivos regulares: se rechazan FIFO, directorios
y enlaces simbólicos, incluidos los rotos, incluso con `--force`. Se comprueba el
descriptor abierto antes de leer o truncar; forzar no autoriza seguir enlaces.
Esta política de rutas está dirigida a Linux.

Ejemplo ejecutable con **dos relojes ficticios y nombres ya personalizados**:

```sh
python3 tools/generate_dashboard.py examples/dashboard-registry.synthetic.json \
  --entry-id selected-entry --output mi-ejemplo.yaml
```

[`examples/dashboard.synthetic.es.yaml`](../examples/dashboard.synthetic.es.yaml) es el ejemplo generado. Sus entidades son ficticias. Genera tu copia a partir de tu propio registro.

## Entrada exacta y selección segura

Use una copia/exportación local del **registro de entidades**, no el registro de
dispositivos, estados, diagnósticos, `secrets.yaml` ni `core.config_entries`.
Este programa no obtiene una exportación en vivo ni necesita tokens. Si ya tiene
una copia de `.storage/core.entity_registry`, trabaje con esa copia, no la edite.
Trátela como privada y no la suba al repositorio.

Formas JSON admitidas:

1. Lista de filas: `[{...}, {...}]` (por ejemplo, resultado de lista del registro).
2. Envoltorio de almacenamiento: `{"data": {"entities": [{...}]}, ...}`.
3. Respuesta WebSocket ya exportada:
   `{"type": "result", "success": true, "result": [{...}], ...}`.

No se admite `{"entities": [...]}` sin `data`, ni respuestas fallidas, ni JSON
con claves duplicadas. Cada entidad requerida de la entrada seleccionada tiene
que incluir `config_entry_id`, `platform`, `unique_id`, `entity_id` y
`disabled_by` (`null` significa habilitada). Otros campos son ignorados.

Elija explícitamente el `config_entry_id` de las filas que correspondan a su
reloj y a `platform: "casio_abl100"`; no use la MAC como sustituto del ID de
entrada. Se requieren las **36 entidades base**, todas habilitadas. El generador reconoce 50 funciones, entre ellas la escucha y los controles opcionales de reloj. Cada grupo opcional de reloj debe estar completo si aparece en la exportación. El
programa no habilita ninguna entidad: si se rechaza una entidad deshabilitada,
revise primero si realmente desea habilitarla y vuelva a exportar. No confunda
habilitada en el registro con disponible: una entidad puede estar
`unknown`/`unavailable` hasta una lectura o una conexión válida.

Se empareja entrada inmutable + plataforma + sufijo del `unique_id`. Se exige
el mismo prefijo de identidad en todas las entidades requeridas. Tras una
reconfiguración la dirección de transporte puede cambiar y el prefijo antiguo
permanecer: no se necesita la dirección actual. Se conservan exactamente los
`entity_id` personalizados; no se deducen del idioma ni del nombre del reloj.
Faltantes, duplicados, identidad mezclada, dominios incorrectos, tipos inválidos
e identificadores malformados se rechazan. Las demás entradas se ignoran. Las
entidades futuras no reconocidas no se añaden al panel.

La API pura importable es:

```python
from tools.generate_dashboard import build_dashboard
panel = build_dashboard(exportacion, entry_id, language="es")
```

Devuelve un diccionario nuevo, determinista incluso si se reordenan las filas;
no modifica la entrada. Los rechazos lanzan `ValueError` con mensajes fijos.
La salida copia solo los IDs seleccionados, no MAC/unique-ID/metadatos internos.
**No anonimiza los propios entity IDs**: si usted puso información privada en
ellos, seguirá en las referencias. Ni la salida ni la exportación se deben
publicar sin revisión.

## Vista diaria

Solo hay una vista: **Reloj**. Muestra la conexión, los pasos de hoy y las cinco alarmas. **Pitido a cada hora en punto** es el aviso sonoro del reloj. **Enviar cambios** aplica las alarmas y el pitido a la vez; **Descartar** solo borra la edición local. El panel no elimina entidades ni historial de Recorder.

Si la instalación los tiene, los tres accesos abren los controles de zona horaria y formato 12/24 h. Elegir la zona principal también pone el reloj a la hora actual de Home Assistant. Lee la confirmación antes de cambiarla.

**Puesta en hora automática** activa o desactiva el ajuste horario del Casio. **Minuto de sincronización** es el minuto dentro de la hora (0–59), no una tarea de Home Assistant que se ejecute cada hora. Conecta manualmente y edita antes de **Actualizar datos del reloj**. El estado muestra lo que se leyó del reloj, no lo que se intentó escribir. Si queda pendiente, los editores dan paso a **Verificar puesta en hora** al conectar manualmente. Consulta la [guía de recuperación](auto-time-setting.md#en-español) antes de repetir un cambio.

Al pulsar **Conectar reloj**, el encabezado pide abrir CNCT cuando Home Assistant
está listo para recibirlo. Muestra **Conectando…** mientras prepara el enlace y
solo indica que el reloj está listo cuando puede usar la conexión.

En reposo, el encabezado distingue la escucha activa, la captura pasiva, la falta de proxy
y la conexión automática desactivada. **Escuchando** significa que hay un
observador activo, no que el reloj esté cerca o conectado. El último intento
automático muestra su hora y resultado. Se registra cuando la propia escucha
inicia la lectura, incluso si el anuncio lo provocó CNCT; una lectura iniciada
desde un botón de Home Assistant no lo sustituye. **Última lectura correcta de
pasos** es la fecha del último dato de pasos obtenido, manual o automático, aunque
el intento más reciente haya fallado. Si el contador muestra el último dato
conocido (por ejemplo, tras reiniciar), el panel lo indica sin ocultar el valor.
El aviso desaparece al leer los pasos de nuevo, aunque el número no cambie.

Los diagnósticos incluyen hasta ocho intentos terminados, también los fallidos.
Se guardan localmente para cada reloj y se conservan al recargar o reiniciar Home
Assistant, incluso con la escucha desactivada. No se recuperan intentos previos a
esta actualización. La captura pasiva no cuenta como intento. Si ya tienes un
panel, vuelve a generar su YAML y actualízalo manualmente.

La ficha nativa conserva **Escuchar reloj**, las lecturas puntuales y los detalles técnicos. La escucha recoge datos en Home Assistant; no pone el reloj en hora. En la integración de un solo ciclo, cada conexión automática admitida lee una vez y se cierra. La [guía del panel](public-dashboard.md#español) resume los controles.

## Verificación y límites

En [Cómo contribuir](../CONTRIBUTING.md#tests) están los comandos de las suites del panel y de Home Assistant real. Las pruebas de composición usan el formateador real del registro, dos entradas, IDs personalizados y un cambio de dirección Bluetooth. El reloj y el proxy son sintéticos.

Las pruebas [`test_compact_frontend.py`](../tests/dashboard/test_compact_frontend.py) y [`test_compact_published_chooser_runtime.py`](../tests/ha/test_compact_published_chooser_runtime.py) usan el [código fuente del frontend de Home Assistant en `380e9b5`](https://github.com/home-assistant/frontend/tree/380e9b5a81ada29a1d187b4123c54fb3d6fbcc89) (`20260826.7`). Pon la raíz de esa copia en `CASIO_FRONTEND_SOURCE`. Si Node no encuentra TypeScript, indica la ruta al módulo con `TYPESCRIPT_PATH`. Las pruebas verifican los hashes del [manifiesto](../tests/dashboard/frontend-manifest.json) y del propio test. Esta referencia es para las pruebas, no una versión de frontend obligatoria para usar el panel.

Las pruebas ejercitan tarjetas estándar, confirmaciones y el selector nativo. Abrir un control no escribe; elegir un valor nuevo válido puede llamar al servicio de la entidad. Son comprobaciones de estructura y acciones con adaptadores inertes, no pruebas visuales ni de hardware. El antiguo `check_frontend.cjs` contiene una aserción de dominios que ya no refleja el panel; no es la comprobación actual.
