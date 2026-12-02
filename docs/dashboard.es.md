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
entrada. Se requieren las **36 entidades originales**, todas habilitadas. El
programa no habilita ninguna por usted: si se rechaza una entidad deshabilitada,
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

La ficha nativa conserva **Escuchar reloj**, las lecturas puntuales y los detalles técnicos. La escucha recoge datos en Home Assistant; no pone el reloj en hora. En la integración de un solo ciclo, cada conexión automática admitida lee una vez y se cierra. La [guía del panel](public-dashboard.md#español) resume los controles.

## Verificación y límites

Ejecute las suites en procesos separados para no mezclar stubs con HA real:

```sh
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 python -B -m pytest \
  -p no:cacheprovider -q tests/dashboard \
  --ignore=tests/dashboard/test_dashboard_runtime.py \
  --ignore=tests/dashboard/test_friendly_templates_runtime.py
# CASIO_FRONTEND_SOURCE y TYPESCRIPT_PATH habilitan la puerta frontend compacta.
# Entorno de desarrollo con HA 2026.9.4 y su plugin de pruebas:
env -u PYTHONOPTIMIZE -u PYTEST_DISABLE_PLUGIN_AUTOLOAD \
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH='' python -B -m pytest \
  -p no:cacheprovider -o asyncio_mode=auto -q \
  tests/dashboard/test_dashboard_runtime.py tests/dashboard/test_friendly_templates_runtime.py
```

La composición usa las fixtures nativas existentes y el formateador real del
registro HA, dos entradas, renombra todas las entidades seleccionadas, cambia transporte sin
cambiar identidad, recarga y llama API/CLI. Solo el intercambio externo es
sintético: no hay BLE/ESP real ni instalación de panel.

Se comprobaron los setters `setConfig` de las tarjetas y de filas de atributo
extraídos de **frontend 20260826.7**, commit
`380e9b5a81ada29a1d187b4123c54fb3d6fbcc89` (versión fijada por HA 2026.9.4).
La puerta opcional `tests/dashboard/check_frontend.cjs` usa TypeScript y una
copia de los archivos upstream de `tests/dashboard/frontend-manifest.json`,
verifica sus SHA-256 y ejecuta esos métodos y la cadena real de acción de botón:

```sh
node tests/dashboard/check_frontend.cjs /ruta/a/frontend mi-ejemplo.yaml
# TYPESCRIPT_PATH puede indicar el módulo typescript si no es resoluble por Node.
```

La puerta compacta es `tests/dashboard/test_compact_frontend.py`, con esa misma
copia fuente mediante `CASIO_FRONTEND_SOURCE` y TypeScript mediante
`TYPESCRIPT_PATH`. Fija además los fuentes del selector nativo, ruta more-info y
fila informativa. Ejecuta configuración/render del botón, tap, aceptación y
cancelación de confirmación y elección nativa: mostrar/abrir no escribe; se
ignoran elecciones iguales, ausentes o inválidas; una elección nueva apunta solo
a su entidad. Los adaptadores de UI/transporte son inertes. El comando anterior
`check_frontend.cjs` es antiguo, no es la puerta compacta y falla tanto en baseline
como en candidato: su aserción de dominios condicionales excluye una condición
válida de disponibilidad de botón. Es un defecto de esa herramienta, no un
rechazo del generador/frontend. Use la puerta Python para los tres selectores;
no se declara que la antigua puerta JS pase.

Esta puerta es **validación estructural y composición de acciones, no E2E visual**.
Por separado se ha inspeccionado una vista previa auténtica con el registro
anterior de 36 entidades en escritorio y a 390 px, sin desbordamiento horizontal
y con navegación a Información. No acredita todavía el interruptor nuevo en un
registro de 37 entidades, ni escrituras o aceptación física del reloj. Las
versiones futuras que cambien los productores necesitan nuevas comprobaciones.
