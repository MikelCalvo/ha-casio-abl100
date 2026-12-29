# Install and configure / Instalar y configurar

[English](#english) · [Español](#español)

## English

### Install or update

You need the ABL-100WE, Home Assistant with Bluetooth enabled, and a connectable ESPHome Bluetooth proxy. Advertisement forwarding alone isn't enough. No phone app or Casio account is required. This is an experimental integration; the current source was tested with Core 2026.10.4.

1. Open the repository in [HACS or Home Assistant Marketplace](https://my.home-assistant.io/redirect/hacs_repository/?owner=MikelCalvo&repository=ha-casio-abl100&category=integration). If asked, add it as a custom repository, then download it. It isn't in the default catalog. On a Home Assistant version without Marketplace, you need to have [HACS installed](https://hacs.xyz/docs/use/download/download/) to use this option.
2. Restart Home Assistant. For a new installation, [add Casio ABL-100WE](https://my.home-assistant.io/redirect/config_flow_start/?domain=casio_abl100), then select the watch or enter its exact Bluetooth address. If you're updating, keep the existing entry; don't remove or re-add the watch.

**Manual alternative:** back up your Home Assistant configuration, then copy `custom_components/casio_abl100` into your configuration's `custom_components/` folder and continue at step 2. On updates, keep a copy of the previous component folder. See the [device page guide](device-visibility.es.md) if you use device- or area-targeted automations.

To roll back, select the previous version in HACS if one is available, or
restore the previous component folder from your backup. Restart Home Assistant
without deleting the integration entry. Keep your Home Assistant backup and
existing dashboard; a component download does not replace a saved Lovelace view.

### First read

1. Keep the watch near the proxy. If the phone is taking the Bluetooth connection, close its watch app or temporarily disable the phone's Bluetooth. Don't unpair or reset the watch.
2. Press **Read watch data** on the Casio device page. Wait for `phase: waiting` in the button's attributes.
3. Hold **C/MODE** (lower left) for at least three seconds to open `CNCT`. Let the read finish and check **Last synchronization** and **Steps today**. If a group didn't update, check its result; a prior value can stay visible without becoming fresh.

[Automatic listening](automatic-retained-session.es.md) is optional and off by default. To edit settings, use the separate [alarm](native-alarm-editing.md) and [time](clock-controls.md) guides. A clock setting may write on selection; it isn't part of the alarm draft. If automatic time adjustment needs verification, follow its [read-only recovery procedure](auto-time-setting.md) instead of sending it again.

## Español

### Instalar o actualizar

Necesitas el ABL-100WE, Home Assistant con Bluetooth habilitado y un proxy Bluetooth ESPHome con conexiones activas. Recibir anuncios no basta. No necesitas la aplicación del móvil ni una cuenta Casio. La integración es experimental y el código actual se ha probado con Core 2026.10.4.

1. Abre el repositorio en [HACS o Marketplace de Home Assistant](https://my.home-assistant.io/redirect/hacs_repository/?owner=MikelCalvo&repository=ha-casio-abl100&category=integration). Si te lo pide, añádelo como repositorio personalizado y descárgalo. No está en el catálogo predeterminado. Si tu versión de Home Assistant no trae Marketplace, necesitas tener [HACS instalado](https://hacs.xyz/docs/use/download/download/).
2. Reinicia Home Assistant. Si es una instalación nueva, [añade Casio ABL-100WE](https://my.home-assistant.io/redirect/config_flow_start/?domain=casio_abl100) y elige el reloj o escribe su dirección Bluetooth exacta. Si solo actualizas, conserva la entrada existente; no borres ni vuelvas a añadir el reloj.

**Instalación manual:** haz copia de la configuración de Home Assistant, copia `custom_components/casio_abl100` dentro de `custom_components/` en tu configuración y sigue desde el paso 2. Si actualizas, guarda la carpeta anterior. Consulta la [guía de la ficha](device-visibility.es.md) si tienes automatizaciones que apuntan a un dispositivo o un área.

Para volver atrás, selecciona la versión anterior en HACS si está disponible,
o restaura la carpeta anterior desde tu copia. Reinicia Home Assistant sin borrar
la entrada de la integración. Conserva la copia de Home Assistant y tu panel:
descargar el componente no sustituye un panel Lovelace guardado.

### Primera lectura

1. Deja el reloj cerca del proxy. Si el móvil toma la conexión Bluetooth, cierra su aplicación del reloj o desactiva temporalmente el Bluetooth del móvil. No desemparejes ni restablezcas el reloj.
2. Pulsa **Leer datos del reloj** en la ficha Casio. Espera a que aparezca `phase: waiting` en los atributos del botón.
3. Mantén pulsado **C/MODE** (abajo a la izquierda) al menos tres segundos para abrir `CNCT`. Deja terminar la lectura y comprueba **Última sincronización** y **Pasos de hoy**. Si un grupo no se actualizó, mira su resultado; el último valor válido puede seguir a la vista sin estar actualizado.

La [escucha automática](automatic-retained-session.es.md) es opcional y viene desactivada. Para editar ajustes, consulta las guías de [alarmas](alarm-editing.es.md) y [hora](clock-controls.md). Los controles de hora son independientes del borrador de alarmas y pueden escribir al elegir un valor. Si falta confirmar un cambio de ajuste automático, sigue el [procedimiento de lectura](auto-time-setting.md#en-español) en vez de reenviarlo.

[Back to documentation / Volver a documentación](README.md)
