# Casio ABL-100WE para Home Assistant

[English](README.md) · [Documentación](docs/README.md) · [Cómo contribuir](CONTRIBUTING.md)

Integración personalizada para consultar los pasos del **Casio ABL-100WE** y gestionar sus alarmas y ajustes de hora desde Home Assistant. Se comunica con el reloj por Bluetooth, a través de un proxy ESPHome. Todo funciona en local, sin la app del móvil ni una cuenta Casio.

[![Panel Casio en modo oscuro con el estado del reloj, los pasos y las alarmas](docs/images/dashboard.png)](docs/images/dashboard.png)

## Qué puedes hacer

- **Actividad:** consulta los pasos de hoy, hasta siete días anteriores guardados por el reloj y cuándo se hizo la última lectura.
- **Alarmas:** prepara las cinco alarmas y el pitido horario, y envía los cambios cuando estén listos.
- **Hora:** consulta y configura las zonas horarias, el formato de 12/24 h y el ajuste automático de hora del reloj.
- **Lecturas:** inicia una lectura manual o activa la escucha para que Home Assistant pueda responder cuando el reloj anuncie una conexión.

## Instalación

Necesitas un **Casio ABL-100WE**, Home Assistant con Bluetooth habilitado y un **proxy Bluetooth ESPHome con conexiones activas**. Es una integración experimental, probada con Home Assistant Core 2026.10.4.

<!-- ha-marketplace:exclude-start -->
[![Abrir en HACS o Marketplace de Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=MikelCalvo&repository=ha-casio-abl100&category=integration)
<!-- ha-marketplace:exclude-end -->

Añádela como **repositorio personalizado**, descarga la [última versión](https://github.com/MikelCalvo/ha-casio-abl100/releases/latest) y reinicia Home Assistant. Si ya tenías la integración, conserva la entrada existente. Si es la primera instalación, usa este botón para configurar el reloj:

[![Añadir la integración instalada a Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=casio_abl100)

La [guía de instalación y primera lectura](docs/install.md#español) incluye también la instalación manual.

Si quieres la vista de la captura, configura el [panel Lovelace opcional](docs/dashboard.es.md) con tarjetas nativas de Home Assistant.

## Contribuir

¿Has encontrado un fallo o tienes una idea? [Abre una incidencia](https://github.com/MikelCalvo/ha-casio-abl100/issues/new/choose). Para enviar un cambio, consulta la [guía de contribución](CONTRIBUTING.md), que explica cómo ejecutar las pruebas y qué datos quitar de los diagnósticos antes de compartirlos.

## Licencia

[ISC](LICENSE). Puedes usar, modificar y redistribuir el código, también con fines comerciales, siempre que conserves los avisos de copyright y licencia.
