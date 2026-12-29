"""Real HA template rendering, with synthetic states and no device client."""

from homeassistant.helpers.template import Template
import pytest
from tests.dashboard.test_public_panel import public_rows
from tests.dashboard.test_streamlined import generator, modern_registry, ENTRY, by_key, walk


def markdown_with(view, title):
    return next((card['content'] for card in walk(view)
                 if card.get('type') == 'markdown' and title in card['content']), '')


@pytest.mark.parametrize('language, labels', [
    ('es', ('Puesta en hora: Activada', 'Puesta en hora: Desactivada', 'Desconocida', 'sin confirmar')),
    ('en', ('Time sync: On', 'Time sync: Off', 'Unknown', 'unconfirmed')),
])
async def test_auto_time_status_tracks_readback_staleness_and_unknown(hass, language, labels):
    data = public_rows()
    observed = by_key(data, 'automatic_time_adjustment')['entity_id']
    content = markdown_with(generator().build_dashboard(data, ENTRY, language)['views'][0], observed)
    template = Template(content, hass)
    on, off, unknown, stale = labels
    idle_header = template.async_render()
    control = by_key(data, 'auto_time_setting')['entity_id']
    read = by_key(data, 'read_clock_configuration')['entity_id']
    assert all(label not in template.async_render() for label in labels)
    hass.states.async_set(observed, 'disabled', {'fresh': False, 'adjustment_minute': 30})
    rendered = template.async_render()
    assert off in rendered and stale in rendered and ':30' in rendered
    hass.states.async_set(control, 'disabled', {'needs_reconciliation': True})
    rendered = template.async_render()
    assert rendered == idle_header, "No persistent warning or stale value while verification is pending"
    # The read-only entity can carry the durable guard when the selector is unavailable.
    hass.states.async_set(control, 'unavailable')
    hass.states.async_set(read, 'unknown', {'needs_reconciliation': True})
    assert template.async_render() == idle_header
    hass.states.async_set(read, 'unknown', {'needs_reconciliation': False})
    hass.states.async_set(control, 'enabled', {'needs_reconciliation': False})
    hass.states.async_set(observed, 'enabled', {'fresh': True, 'adjustment_minute': 0})
    rendered = template.async_render()
    assert on in rendered and stale not in rendered
    assert ':00' in rendered, 'A verified zero minute is not unknown'
    hass.states.async_set(observed, 'unavailable', {'fresh': True, 'adjustment_minute': 30})
    rendered = template.async_render()
    assert on not in rendered and ':30' not in rendered
    hass.states.async_set(observed, 'unknown', {'fresh': True, 'adjustment_minute': 42})
    rendered = template.async_render()
    assert unknown in rendered and ':42' in rendered


@pytest.mark.parametrize("language", ["es", "en"])
@pytest.mark.parametrize("link", ["on", "off", "unknown", "unavailable"])
@pytest.mark.parametrize("status", ["listening", "disabled", "proxy_unavailable", None])
async def test_automatic_status_is_passive_and_honest(hass, language, link, status):
    rows = modern_registry()
    heading = generator().build_dashboard(rows, ENTRY, language)["views"][0]["cards"][0]["cards"][0]["content"]
    # HA omits attributes of unavailable entities. The switch is not authority.
    attrs = {"phase": "connected" if link == "on" else "idle", "usable": link == "on",
             "automatic_mode": "retained", "automatic_status": status}
    hass.states.async_set(by_key(rows, "interactive_connected")["entity_id"], link,
                          {} if link == "unavailable" else attrs)
    hass.states.async_set("switch.custom_watch_listening", "on")
    if link == "unavailable":
        status = None
    rendered = str(Template(heading, hass).async_render())
    if link == "on":
        expected = "**Conectado**" if language == "es" else "**Connected**"
    elif status == "listening":
        expected = "CNCT"
    elif status == "disabled":
        expected = "Conexión automática desactivada" if language == "es" else "Automatic connection disabled"
    elif status == "proxy_unavailable":
        expected = "Proxy Bluetooth no disponible" if language == "es" else "Bluetooth proxy unavailable"
    else:
        expected = "Configuración automática no disponible" if language == "es" else "Automatic configuration unavailable"
    assert expected in rendered
    assert not any(word in rendered for word in ("Actívala", "Enable it", "Conectar reloj", "Connect watch", "Activar escucha", "Start listening"))
    if link != "on" and status != "listening":
        assert "CNCT" not in rendered


@pytest.mark.parametrize("language", ["es", "en"])
@pytest.mark.parametrize("phase, link_state, es, en", [
    ("starting", "unknown", "**Conectando…**", "**Connecting…**"),
    ("waiting", "unknown", "**Esperando al reloj** · Abre CNCT en el reloj.",
     "**Waiting for your watch** · Open CNCT on the watch."),
    ("connecting", "unknown", "**Conectando…**", "**Connecting…**"),
    ("connecting", "on", "**Conectando…**", "**Connecting…**"),
    ("connected", "on", "**El reloj aún no está listo**", "**Your watch is not ready yet**"),
    ("closing", "on", "**Cerrando conexión…**", "**Closing the connection…**"),
    ("closing", "unknown", "**Cerrando conexión…**", "**Closing the connection…**"),
    ("closed", "off", "**Conexión automática desactivada**", "**Automatic connection disabled**"),
])
async def test_manual_connection_heading_follows_phase(hass, language, phase, link_state, es, en):
    rows = modern_registry()
    heading = markdown_with(generator().build_dashboard(rows, ENTRY, language)["views"][0], "# Casio")
    connection = by_key(rows, "interactive_connected")["entity_id"]
    hass.states.async_set(connection, link_state, {
        "phase": phase, "usable": False, "automatic_status": "disabled",
    })
    rendered = Template(heading, hass).async_render()
    assert rendered.splitlines()[2] == (es if language == "es" else en)
    assert ("CNCT" in rendered) == (phase == "waiting")


async def test_friendly_heading_renders_read_only_states_and_uncertainty(hass):
    rows = modern_registry()
    panel = generator().build_dashboard(rows, ENTRY)
    heading = panel["views"][0]["cards"][0]["cards"][0]["content"]
    connection = by_key(rows, "interactive_connected")["entity_id"]
    send = by_key(rows, "apply_alarm_draft")["entity_id"]
    template = Template(heading, hass)
    hass.states.async_set(connection, "unknown", {"phase": "idle", "automatic_status": "disabled"})
    hass.states.async_set(send, "unknown", {"draft_pending": False})
    assert "Conexión automática desactivada" in template.async_render()
    hass.states.async_set(connection, "unknown", {"phase": "idle", "automatic_status": "listening"})
    assert "Escuchando al reloj" in template.async_render()
    hass.states.async_set(connection, "on", {"phase": "reading"})
    assert "Leyendo el reloj" in template.async_render()
    hass.states.async_set(connection, "on", {"phase": "connected", "usable": True})
    assert "**Conectado**" in template.async_render()
    hass.states.async_set(send, "unknown", {"draft_pending": True, "draft_saved": True})
    assert "Guardado en Home Assistant" in template.async_render()
    hass.states.async_set(
        send, "unknown", {"draft_pending": True, "draft_conflicted": True}
    )
    assert "El reloj cambió" in template.async_render()
    hass.states.async_set(
        send, "unknown", {"draft_pending": True, "needs_reconciliation": True}
    )
    assert "envío sin confirmar" in template.async_render()
    assert "{{" not in str(template.async_render())


@pytest.mark.parametrize('language, label', [('es', 'Última lectura correcta de pasos'),
                                             ('en', 'Last successful step read')])
async def test_daily_panel_names_the_step_timestamp_separately_from_attempt(hass, language, label):
    rows = modern_registry()
    view = generator().build_dashboard(rows, ENTRY, language)['views'][0]
    sync = by_key(rows, 'last_sync')['entity_id']
    row = next(r for card in walk(view) if card.get('type') == 'entities'
               for r in card['entities'] if isinstance(r, dict) and r.get('entity') == sync)
    assert row['name'] == label
    link = by_key(rows, 'interactive_connected')['entity_id']
    heading = markdown_with(view, '# Casio')
    hass.states.async_set(link, 'unknown', {
        'automatic_status': 'disabled',
        'last_automatic_attempt': {'at': '2026-10-18T12:15:00+00:00', 'result': 'failed'},
    })
    rendered = Template(heading, hass).async_render()
    assert ('Último intento automático: Fallido' if language == 'es' else
            'Last automatic attempt: Failed') in rendered
    assert label not in rendered


@pytest.mark.parametrize('language, label', [
    ('es', 'Pasos: último dato conocido · pendiente de actualizar.'),
    ('en', 'Steps: last known value · waiting for a new read.'),
])
@pytest.mark.parametrize('state, attrs, visible', [
    ('120', {'fresh': False}, True),
    ('0', {'fresh': False}, True),
    ('0', {'fresh': True}, False),
    ('120', {}, False),
    ('unavailable', {'fresh': False}, False),
    ('unknown', {'fresh': False}, False),
    ('not-a-count', {'fresh': False}, False),
])
async def test_daily_panel_qualifies_only_known_stale_steps(hass, language, label, state, attrs, visible):
    rows = modern_registry()
    panel = generator().build_dashboard(rows, ENTRY, language)
    heading = markdown_with(panel['views'][0], '# Casio')
    steps = by_key(rows, 'steps_today')['entity_id']
    hass.states.async_set(steps, state, attrs)
    rendered = Template(heading, hass).async_render()
    assert (label in rendered) == visible
    row = next(r for r in walk(panel) if r.get('entity') == steps and 'name' in r)
    assert row['name'] == ('Pasos de hoy' if language == 'es' else 'Steps today')
    assert hass.states.get(steps).state == state


@pytest.mark.parametrize("language", ["es", "en"])
async def test_old_switch_does_not_prove_listening_and_connected_text_keeps_last_result(hass, language):
    rows = modern_registry()
    heading = markdown_with(generator().build_dashboard(rows, ENTRY, language)["views"][0], "# Casio")
    link = by_key(rows, "interactive_connected")["entity_id"]
    template = Template(heading, hass)
    hass.states.async_set("switch.custom_watch_listening", "on")
    hass.states.async_set(link, "off", {"phase": "idle"})
    rendered = template.async_render()
    assert "CNCT" not in rendered
    assert ("Configuración automática no disponible" if language == "es" else
            "Automatic configuration unavailable") in rendered
    hass.states.async_set(link, "on", {
        "phase": "reading", "automatic_mode": "retained", "automatic_status": "listening",
        "last_automatic_attempt": {"at": "2026-10-18T12:15:00+00:00", "result": "failed",
                                   "stage": "connect", "native_status": 133},
    })
    rendered = template.async_render()
    assert ("Leyendo el reloj" if language == "es" else "Reading your watch") in rendered
    assert ("Último intento automático: Fallido" if language == "es" else
            "Last automatic attempt: Failed") in rendered
    assert "133" not in rendered
