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
@pytest.mark.parametrize("preference", ["on", "off", "unknown", "unavailable"])
async def test_automatic_status_is_passive_and_honest(hass, language, link, preference):
    rows = modern_registry()
    heading = generator().build_dashboard(rows, ENTRY, language)["views"][0]["cards"][0]["cards"][0]["content"]
    hass.states.async_set(by_key(rows, "interactive_connected")["entity_id"], link, {"phase": "idle"})
    hass.states.async_set("switch.custom_watch_listening", preference)
    rendered = str(Template(heading, hass).async_render())
    if link == "on":
        expected = "**Conectado**" if language == "es" else "**Connected**"
    elif preference == "on":
        expected = "CNCT"
    elif preference == "off":
        expected = "Conexión automática no activada" if language == "es" else "Automatic connection not enabled"
    else:
        expected = "Configuración automática no disponible" if language == "es" else "Automatic configuration unavailable"
    assert expected in rendered
    assert not any(word in rendered for word in ("Actívala", "Enable it", "Conectar reloj", "Connect watch", "Activar escucha", "Start listening"))
    if link != "on" and preference != "on":
        assert "CNCT" not in rendered


async def test_friendly_heading_renders_read_only_states_and_uncertainty(hass):
    rows = modern_registry()
    panel = generator().build_dashboard(rows, ENTRY)
    heading = panel["views"][0]["cards"][0]["cards"][0]["content"]
    connection = by_key(rows, "interactive_connected")["entity_id"]
    send = by_key(rows, "apply_alarm_draft")["entity_id"]
    control = "switch.custom_watch_listening"
    template = Template(heading, hass)
    hass.states.async_set(connection, "unknown", {"phase": "idle"})
    hass.states.async_set(control, "off")
    hass.states.async_set(send, "unknown", {"draft_pending": False})
    assert "Conexión automática no activada" in template.async_render()
    hass.states.async_set(control, "on")
    assert "Esperando al reloj" in template.async_render()
    hass.states.async_set(connection, "on", {"phase": "reading"})
    assert "Leyendo el reloj" in template.async_render()
    hass.states.async_set(connection, "on", {"phase": "connected"})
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
    assert not any("{{" in str(template.async_render()) for _ in [0])
