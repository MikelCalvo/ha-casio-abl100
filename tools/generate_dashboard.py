#!/usr/bin/env python3
"""Generate stock Lovelace JSON (also valid YAML) from an offline registry export.

No Home Assistant imports, credentials, network or registry writes. Public API:
    build_dashboard(registry, entry_id, language="es") -> dict
Invalid input raises ValueError with a fixed, private-safe message.
"""

import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys


_REQUIRED = {
    **dict.fromkeys(
        (
            "steps_today",
            "last_sync",
            "last_alarm_read",
            "home_standard_utc_offset",
            "secondary_standard_utc_offset",
            "last_time_zone_read",
            "time_format",
            "automatic_time_adjustment",
            "timer_encoded_duration",
            *(f"alarm_{i}" for i in range(1, 6)),
        ),
        "sensor",
    ),
    **dict.fromkeys(("hourly_signal", "interactive_connected"), "binary_sensor"),
    **dict.fromkeys(
        (
            "read_steps",
            "read_alarms",
            "read_time_zones",
            "read_all",
            "connect_interactive",
            "read_interactive",
            "close_interactive",
            "apply_alarm_draft",
            "discard_alarm_draft",
        ),
        "button",
    ),
    **dict.fromkeys((f"alarm_{i}_time_draft" for i in range(1, 6)), "time"),
    **dict.fromkeys(
        ("hourly_signal_draft", *(f"alarm_{i}_enabled_draft" for i in range(1, 6))),
        "switch",
    ),
}
_OPTIONAL = {"watch_connection": "switch"}
_CLOCK = {"primary_time_draft": "datetime", "primary_time_zone_draft": "select",
          "secondary_standard_offset_draft": "number", **dict.fromkeys((
          "sync_primary_time", "apply_primary_time_draft", "apply_secondary_offset_draft",
          "discard_clock_draft", "read_clock_configuration"), "button")}
_TIME_SETTINGS = dict.fromkeys(
    ("primary_time_zone", "secondary_time_zone", "time_format_setting"), "select"
)
_AUTO_TIME = {"auto_time_setting": "select", "auto_time_adjustment_minute": "number"}
_ENTITY_ID = re.compile(
    r"(?!.*__)[a-z0-9_]+\.[a-z0-9](?:[a-z0-9_]*[a-z0-9])?", re.ASCII
)
ERROR_MESSAGES = (
    "Invalid registry export; use a row list, data.entities storage export or successful WebSocket result.",
    "Select a nonempty config entry ID explicitly.",
    "Unsupported language; choose es or en.",
    "Invalid selected registry row; export complete entity registry rows.",
    "Missing required entities for the selected entry; check the installed integration and export.",
    "Duplicate or ambiguous required mapping; resolve the registry export before generating.",
    "Required entities have inconsistent identity prefixes; check the selected entry export.",
    "Invalid entity identifier or wrong domain for a required entity.",
    "A required entity is disabled; review and enable it intentionally before exporting again.",
)


def _rows(registry):
    if type(registry) is dict:
        if type(registry.get("data")) is dict and "entities" in registry["data"]:
            registry = registry["data"]["entities"]
        elif (
            registry.get("type") == "result"
            and registry.get("success") is True
            and "result" in registry
        ):
            registry = registry["result"]
        else:
            raise ValueError(ERROR_MESSAGES[0])
    if type(registry) is not list or any(type(row) is not dict for row in registry):
        raise ValueError(ERROR_MESSAGES[0])
    return registry


def _resolve(registry, entry_id):
    """Match immutable entry + platform + unique-ID prefix/suffix, never names."""
    mapping = {}
    identities = set()
    for row in _rows(registry):
        if (
            row.get("config_entry_id") != entry_id
            or row.get("platform") != "casio_abl100"
        ):
            continue
        unique_id = row.get("unique_id")
        if type(unique_id) is not str or not unique_id:
            raise ValueError(ERROR_MESSAGES[3])
        for key, domain in sorted(
            (_REQUIRED | _OPTIONAL | _CLOCK | _TIME_SETTINGS | _AUTO_TIME).items(),
            key=lambda item: -len(item[0]),
        ):
            suffix = "_" + key
            if not unique_id.endswith(suffix):
                continue
            prefix = unique_id[: -len(suffix)]
            if not prefix:
                raise ValueError(ERROR_MESSAGES[3])
            if key in mapping:
                raise ValueError(ERROR_MESSAGES[5])
            entity_id = row.get("entity_id")
            if (
                type(entity_id) is not str
                or not _ENTITY_ID.fullmatch(entity_id)
                or entity_id.split(".", 1)[0] != domain
            ):
                raise ValueError(ERROR_MESSAGES[7])
            if "disabled_by" not in row or (
                row["disabled_by"] is not None and type(row["disabled_by"]) is not str
            ):
                raise ValueError(ERROR_MESSAGES[3])
            if row["disabled_by"] is not None:
                raise ValueError(ERROR_MESSAGES[8])
            if entity_id in mapping.values():
                raise ValueError(ERROR_MESSAGES[5])
            identities.add(prefix)
            mapping[key] = entity_id
            break
    if not set(_REQUIRED) <= set(mapping):
        raise ValueError(ERROR_MESSAGES[4])
    for optional_group in (_CLOCK, _TIME_SETTINGS, _AUTO_TIME):
        present = set(mapping) & set(optional_group)
        if present and present != set(optional_group):
            raise ValueError(ERROR_MESSAGES[4])
    if len(identities) != 1:
        raise ValueError(ERROR_MESSAGES[6])
    return mapping


def _automatic_connection_status(link, text):
    """Use live observation, not the retained-mode configuration switch."""
    return [
        f"{{% elif state_attr('{link}', 'automatic_status') == 'proxy_unavailable' %}}",
        text("**Proxy Bluetooth no disponible**", "**Bluetooth proxy unavailable**"),
        f"{{% elif state_attr('{link}', 'automatic_status') == 'observer_unavailable' %}}",
        text("**Escucha automática no disponible**", "**Automatic listening unavailable**"),
        f"{{% elif state_attr('{link}', 'automatic_status') == 'passive' %}}",
        text("**Captura pasiva** · Solo observa anuncios, no conecta al reloj.",
             "**Passive capture** · Observes advertisements without connecting to the watch."),
        f"{{% elif state_attr('{link}', 'automatic_status') == 'disabled' %}}",
        text("**Conexión automática desactivada**", "**Automatic connection disabled**"),
        f"{{% elif state_attr('{link}', 'automatic_status') == 'listening' %}}",
        text("**Escuchando al reloj**", "**Listening for your watch**")
        + f"{{% set mode = state_attr('{link}', 'automatic_mode') %}}"
        + "{% if mode == 'steps' %}" + text(" · Solo pasos", " · Steps only")
        + "{% elif mode == 'all' %}" + text(" · Todos los datos", " · All data")
        + "{% elif mode == 'retained' %}" + text(" · Abre CNCT en el reloj para conectar.",
                                                " · Open CNCT on the watch to connect.")
        + "{% endif %}",
    ]


def _last_automatic_attempt(link, text):
    return [
        f"{{% set attempt = state_attr('{link}', 'last_automatic_attempt') %}}",
        "{% if attempt is mapping %}",
        text("{% set labels = {'success': 'Completado', 'partial': 'Parcial', 'failed': 'Fallido', 'cancelled': 'Cancelado'} %}",
             "{% set labels = {'success': 'Completed', 'partial': 'Partial', 'failed': 'Failed', 'cancelled': 'Cancelled'} %}"),
        "{% set at = as_timestamp(attempt.get('at'), none) %}",
        "{% if at is not none and attempt.get('result') in labels %}",
        text("\nÚltimo intento automático: ", "\nLast automatic attempt: ")
        + "{{ labels[attempt.result] }} · {{ at | timestamp_custom('"
        + text("%d/%m %H:%M", "%Y-%m-%d %H:%M") + "') }}",
        "{% endif %}",
        "{% endif %}",
    ]


def _automatic_adjustment_status(entities, text):
    """One qualified status line; no protocol terminology or instructions at rest."""
    observed = entities["automatic_time_adjustment"]
    guard_keys = _reconciliation_keys(entities)
    blocked = " or ".join(f"state_attr('{entities[k]}', 'needs_reconciliation') is true"
                          for k in guard_keys)
    return "\n".join([
        f"{{% set enabled = states('{observed}') %}}",
        f"{{% set minute = state_attr('{observed}', 'adjustment_minute') %}}",
        "{% if not (" + blocked + ") and (enabled in ['enabled', 'disabled'] or "
        "(enabled != 'unavailable' and minute is integer and 0 <= minute <= 59)) %}",
        text("\nPuesta en hora: {{ {'enabled': 'Activada', 'disabled': 'Desactivada'}.get(enabled, 'Desconocida') }}",
             "\nTime sync: {{ {'enabled': 'On', 'disabled': 'Off'}.get(enabled, 'Unknown') }}")
        + "{% if enabled != 'unavailable' and minute is integer and 0 <= minute <= 59 %} ({{ ':%02d' | format(minute) }}){% endif %}"
        + f"{{% if state_attr('{observed}', 'fresh') is not true %}}"
        + text(" · sin confirmar", " · unconfirmed") + "{% endif %}",
        "{% endif %}",
    ])


def _reconciliation_keys(entities):
    return [k for k in ("auto_time_setting", "read_clock_configuration") if k in entities]


def build_dashboard(registry, entry_id, language="es"):
    """Build the single stock daily view. The native device retains diagnostics."""
    if type(entry_id) is not str or not entry_id.strip():
        raise ValueError(ERROR_MESSAGES[1])
    if type(language) is not str or language not in ("es", "en"):
        raise ValueError(ERROR_MESSAGES[2])
    entities = _resolve(registry, entry_id)
    modern = "watch_connection" in entities
    has_auto_time = "auto_time_setting" in entities

    def text(es, en):
        return es if language == "es" else en

    def button(key, name, *, confirm=False, icon=None):
        action: dict = {"action": "toggle"}
        if confirm:
            action["confirmation"] = {
                "text": text(
                    "¿Enviar las alarmas y el pitido horario al reloj?",
                    "Send the alarms and hourly beep to the watch?",
                )
            }
        result = {
            "type": "button",
            "entity": entities[key],
            "name": name,
            "show_icon": False,
            "show_name": True,
            "tap_action": action,
            "hold_action": {"action": "none"},
            "double_tap_action": {"action": "none"},
        }
        if icon:
            result["icon"] = icon
        return result

    def conditional(entity, expected, card):
        return {
            "type": "conditional",
            "conditions": [{"condition": "state", "entity": entity, "state": expected}],
            "card": card,
        }

    link, apply = entities["interactive_connected"], entities["apply_alarm_draft"]
    steps_id = entities["steps_today"]
    heading = "\n".join(
        [
            "# Casio ABL-100",
            f"{{% set phase = state_attr('{link}', 'phase') %}}"
            "{% if phase == 'waiting' %}",
            text("**Esperando al reloj** · Abre CNCT en el reloj.",
                 "**Waiting for your watch** · Open CNCT on the watch."),
            "{% elif phase in ['starting', 'connecting'] %}",
            text("**Conectando…**", "**Connecting…**"),
            "{% elif phase == 'closing' %}",
            text("**Cerrando conexión…**", "**Closing the connection…**"),
            f"{{% elif is_state('{link}', 'on') and phase in ['reading', 'applying'] %}}",
            text(
                "**Leyendo el reloj o enviando cambios…**",
                "**Reading your watch or sending changes…**",
            ),
            f"{{% elif is_state('{link}', 'on') %}}",
            f"{{% if phase == 'connected' and state_attr('{link}', 'usable') is true %}}"
            + text("**Conectado** · El reloj está listo.", "**Connected** · Your watch is ready.")
            + "{% else %}"
            + text("**El reloj aún no está listo**", "**Your watch is not ready yet**")
            + "{% endif %}",
            *_automatic_connection_status(link, text),
            "{% else %}",
            text(
                "**Configuración automática no disponible**"
                if modern else "**Sin conexión** · Conecta el reloj desde CNCT.",
                "**Automatic configuration unavailable**"
                if modern else "**Disconnected** · Connect your watch using CNCT.",
            ),
            "{% endif %}",
            "{% if state_attr('" + apply + "', 'needs_reconciliation') %}",
            text(
                "\nHay un envío sin confirmar. Actualiza los datos antes de volver a enviar.",
                "\nA previous send is unconfirmed. Refresh the data before sending again.",
            ),
            "{% elif state_attr('" + apply + "', 'draft_conflicted') %}",
            text(
                "\n⚠️ El reloj cambió desde que editaste. Revisa el borrador antes de enviar.",
                "\n⚠️ The watch changed since your edit. Review your draft before sending.",
            ),
            "{% elif state_attr('"
            + apply
            + "', 'draft_pending') and state_attr('"
            + apply
            + "', 'draft_saved') %}",
            text(
                "\n**Cambios pendientes** · Guardado en Home Assistant, sin enviar.",
                "\n**Pending changes** · Saved in Home Assistant, not sent.",
            ),
            "{% elif state_attr('" + apply + "', 'draft_pending') %}",
            text(
                "\n**Cambios pendientes** · Todavía no se han enviado al reloj.",
                "\n**Pending changes** · Not sent to the watch yet.",
            ),
            "{% elif state_attr('" + apply + "', 'apply_result') == 'verified' %}",
            text(
                "\n✓ Último envío comprobado en el reloj.",
                "\n✓ Last send checked against the watch.",
            ),
            "{% endif %}",
            *_last_automatic_attempt(link, text),
            f"{{% if state_attr('{steps_id}', 'fresh') is false and is_number(states('{steps_id}')) %}}",
            text("\nPasos: último dato conocido · pendiente de actualizar.",
                 "\nSteps: last known value · waiting for a new read."),
            "{% endif %}",
            *([_automatic_adjustment_status(entities, text)] if has_auto_time else []),
        ]
    )
    connection_actions = None
    if not modern and not has_auto_time:
        # The legacy panel retains its standalone Connect/Close buttons.
        connect = conditional(
            link,
            ["off", "unknown"],
            button("connect_interactive", text("Conectar reloj", "Connect watch")),
        )
        connect["conditions"].append(
            {
                "condition": "state",
                "entity": entities["connect_interactive"],
                "state_not": "unavailable",
            }
        )
        connection_actions = {
            "type": "vertical-stack",
            "cards": [
                connect,
                conditional(
                    link,
                    "on",
                    button(
                        "close_interactive", text("Desconectar reloj", "Disconnect watch")
                    ),
                ),
            ],
        }
    steps = {
        "type": "entities",
        "title": text("Tu actividad", "Your activity"),
        "show_header_toggle": False,
        "entities": [
            {
                "entity": entities["steps_today"],
                "name": text("Pasos de hoy", "Steps today"),
                "icon": "mdi:walk",
            },
            {
                "entity": entities["last_sync"],
                "name": text("Última lectura correcta de pasos", "Last successful step read"),
            },
        ],
    }
    alarm_rows = []
    for slot in range(1, 6):
        alarm_rows.extend(
            [
                {
                    "entity": entities[f"alarm_{slot}_time_draft"],
                    "name": text(f"Alarma {slot}", f"Alarm {slot}"),
                    "icon": "mdi:alarm",
                },
                {
                    "entity": entities[f"alarm_{slot}_enabled_draft"],
                    "name": text(f"Activar alarma {slot}", f"Enable alarm {slot}"),
                    "icon": "mdi:alarm-check",
                },
            ]
        )
    alarm_rows.append(
        {
            "entity": entities["hourly_signal_draft"],
            "name": text("Pitido a cada hora en punto", "Beep on the hour"),
            "icon": "mdi:clock-outline",
        }
    )
    alarms = {
        "type": "entities",
        "title": text("Tus alarmas", "Your alarms"),
        "show_header_toggle": False,
        "entities": alarm_rows,
    }
    actions = {
        "type": "horizontal-stack",
        "cards": [
            button(
                "apply_alarm_draft",
                text("Enviar cambios", "Send changes"),
                confirm=True,
                icon="mdi:send-check",
            ),
            button(
                "discard_alarm_draft", text("Descartar", "Discard"), icon="mdi:undo"
            ),
        ],
    }
    clock_cards = []
    if "primary_time_zone" in entities:
        setting_buttons = []
        for key, es, en, warning_es, warning_en in (
            (
                "primary_time_zone", "Hora principal", "Primary time",
                "Al elegir una zona, se envía ese ajuste y se sincroniza la hora actual de Home Assistant "
                "en el reloj conectado. Abrir el selector no envía cambios. ¿Continuar?",
                "Choosing a zone sends that setting and synchronizes the current Home Assistant time "
                "on the connected watch. Opening the chooser sends nothing. Continue?",
            ),
            (
                "secondary_time_zone", "Hora secundaria", "Secondary time",
                "Al elegir una zona, se envía ese ajuste de zona secundaria al reloj conectado; "
                "no se cambia la hora principal. Abrir el selector no envía cambios. ¿Continuar?",
                "Choosing a zone sends that secondary-zone setting to the connected watch; "
                "it does not change primary time. Opening the chooser sends nothing. Continue?",
            ),
            (
                "time_format_setting", "Formato 12/24 h", "12/24h format",
                "Al elegir 12h o 24h, se envía ese ajuste de formato al reloj conectado. "
                "Abrir el selector no envía cambios. ¿Continuar?",
                "Choosing 12h or 24h sends that format setting to the connected watch. "
                "Opening the chooser sends nothing. Continue?",
            ),
        ):
            setting = button(key, text(es, en))
            setting["show_state"] = True
            setting["tap_action"] = {
                "action": "more-info",
                "confirmation": {"text": text(warning_es, warning_en)},
            }
            setting_buttons.append(setting)
        clock_cards = [{"type": "horizontal-stack", "cards": setting_buttons}]
    def action_row(key, label, action_name, *, icon, action="toggle", confirmation=None):
        row = button(key, label, icon=icon)
        del row["show_icon"], row["show_name"]
        row["action_name"] = action_name
        tap: dict = {"action": action}
        if confirmation:
            tap["confirmation"] = {"text": confirmation}
        row["tap_action"] = tap
        return row

    def state_condition(entity, **state):
        return {"condition": "state", "entity": entity, **state}

    def conditional_row(row, *conditions):
        return {"type": "conditional", "conditions": list(conditions), "row": row}

    def available(key):
        return state_condition(entities[key], state_not="unavailable")

    compact_rows = []
    connected = state_condition(link, state="on")
    usable = state_condition(link, attribute="usable", state="true")
    pending = {"condition": "or", "conditions": [
        state_condition(entities[key], attribute="needs_reconciliation", state="true")
        for key in _reconciliation_keys(entities)
    ]}
    can_edit = {"condition": "not", "conditions": [pending]}
    if modern or has_auto_time:
        compact_rows.extend([
            conditional_row(action_row("connect_interactive", text("Conectar reloj", "Connect watch"),
                                       text("Conectar", "Connect"), icon="mdi:bluetooth-connect"),
                            state_condition(link, state=["off", "unknown"]), available("connect_interactive")),
            conditional_row(action_row("close_interactive", text("Cerrar conexión", "Close connection"),
                                       text("Cerrar", "Close"), icon="mdi:bluetooth-off"),
                            available("close_interactive")),
        ])
    if "read_clock_configuration" in entities:
        compact_rows.append(conditional_row(action_row(
            "read_clock_configuration", text("Verificar puesta en hora", "Verify time sync"),
            text("Verificar", "Verify"), icon="mdi:clock-check-outline", confirmation=text(
                "Si el cierre anterior no se confirmó, cancela y pulsa brevemente un botón del reloj que no sea B, "
                "espera al cierre y vuelve a conectar. Verifica antes de actualizar los datos. No reenvíes el ajuste.",
                "If the last close was not confirmed, cancel and briefly press a watch button other than B, wait for the connection to close, "
                "then reconnect. Verify before refreshing the data. Do not resend the setting.",
            )), pending, connected, usable, available("read_clock_configuration")))
    compact_rows.append(conditional_row(action_row(
        "read_interactive", text("Actualizar datos del reloj", "Refresh watch data"),
        text("Actualizar", "Refresh"), icon="mdi:sync", confirmation=text(
            "Si quieres cambiar la puesta en hora automática o su minuto, hazlo antes de actualizar los datos.",
            "If you want to change automatic time sync or its minute, do that before refreshing the data.",
        ) if has_auto_time else None), connected, usable, available("read_interactive"),
        *([can_edit] if "read_clock_configuration" in entities else [])))
    if has_auto_time:
        flow = text("Después de conectar, cambia el valor antes de actualizar los datos.",
                    "After connecting, change the value before refreshing the data.")
        for key, label, icon, context in (
            ("auto_time_setting", text("Puesta en hora automática", "Automatic time sync"),
             "mdi:clock-sync-outline", text("Activa o desactiva la puesta en hora automática del reloj.",
                                            "Turn the watch’s own automatic time sync on or off.")),
            ("auto_time_adjustment_minute", text("Minuto de sincronización", "Minute of the sync"),
             "mdi:clock-outline", text("Elige el minuto dentro de la hora, de 0 a 59. Por ejemplo, 30 es :30.",
                                       "Choose the minute past the hour, from 0 to 59. For example, 30 means :30.")),
        ):
            compact_rows.append(conditional_row(action_row(
                key, label, text("Editar", "Edit"), icon=icon, action="more-info",
                confirmation=f"{context} {flow}",
            ), can_edit))
    panel = {
        "title": text("Reloj", "Watch"),
        "path": "watch",
        "type": "masonry",
        "cards": [
            {
                "type": "vertical-stack",
                "cards": [
                    {"type": "markdown", "content": heading},
                    *([connection_actions] if connection_actions else []),
                    *clock_cards,
                    steps,
                    {"type": "entities", "show_header_toggle": False, "entities": compact_rows},
                    alarms,
                    actions,
                ],
            }
        ],
    }
    return {"title": "Casio ABL-100WE", "views": [panel]}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally echoes attacker-controlled argv values.
        self.exit(2, "Invalid command line; use --help.\n")


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Invalid registry JSON.")
        result[key] = value
    return result


def _open_regular_file(path, *, writing=False, force=False):
    """Admit the opened descriptor before reading or truncating it.

    Nonblocking open avoids waiting for a FIFO partner. Symlinks are refused,
    including with force; force permits only an ordinary file destination.
    """
    flags = os.O_NONBLOCK | os.O_NOFOLLOW
    flags |= os.O_WRONLY | os.O_CREAT if writing else os.O_RDONLY
    if writing and not force:
        flags |= os.O_EXCL
    descriptor = os.open(path, flags, 0o666)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("Not a regular file.")
        if writing:
            os.ftruncate(descriptor, 0)
        return os.fdopen(descriptor, "w" if writing else "r", encoding="utf-8")
    except BaseException:
        os.close(descriptor)
        raise


def main(argv=None):
    """CLI exit: 0 success, 2 safe refusal; output is JSON and valid YAML 1.2."""
    parser = _Parser(description=__doc__)
    parser.add_argument("input", type=Path, help="Offline entity registry JSON export")
    parser.add_argument(
        "--entry-id", required=True, help="Explicit selected config_entry_id"
    )
    parser.add_argument("--language", default="es", choices=("es", "en"))
    parser.add_argument(
        "-o", "--output", type=Path, help="Output JSON/YAML path (default: stdout)"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Explicitly permit replacing existing output, including input",
    )
    args = parser.parse_args(argv)
    try:
        with _open_regular_file(args.input) as input_file:
            source = input_file.read()
        registry = json.loads(source, object_pairs_hook=_json_object)
    except (OSError, UnicodeError, ValueError, RecursionError):
        print("Cannot read a valid registry JSON export.", file=sys.stderr)
        return 2
    try:
        dashboard = build_dashboard(registry, args.entry_id, args.language)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    result = json.dumps(dashboard, ensure_ascii=False, indent=2) + "\n"
    try:
        if args.output is None:
            sys.stdout.write(result)
        else:
            # Exclusive create refuses existing aliases too. Input is fully read
            # and validated before force; descriptor type is checked before truncate.
            with _open_regular_file(
                args.output, writing=True, force=args.force
            ) as output:
                output.write(result)
    except (OSError, UnicodeError, ValueError):
        print(
            "Cannot write output; existing files require --force. Check the destination.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
