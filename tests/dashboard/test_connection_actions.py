"""State-evaluated daily controls, without HA services or device IO."""

import copy

import pytest

from tests.dashboard.test_generator import ENTRY, by_key, generator, references, registry
from tests.dashboard.test_streamlined import modern_registry


def visible_buttons(card, states):
    """Evaluate the selected stock condition tree; browser tests use the real renderer."""
    def meets(cond):
        kind = cond['condition']
        if kind == 'not':
            return not all(meets(k) for k in cond['conditions'])
        if kind == 'or':
            return any(meets(k) for k in cond['conditions'])
        assert kind == 'state'
        actual = states.get(cond['entity'], 'unknown')
        if 'attribute' in cond:
            value = actual.get(cond['attribute']) if isinstance(actual, dict) else None
            actual = ('true' if value else 'false') if type(value) is bool else (value or 'unknown')
        elif isinstance(actual, dict):
            actual = actual['state']
        key = 'state' if 'state' in cond else 'state_not'
        choices = cond[key] if isinstance(cond[key], list) else [cond[key]]
        return (actual in choices) == (key == 'state')

    if card['type'] == 'conditional':
        if not all(meets(c) for c in card['conditions']):
            return []
        return visible_buttons(card.get('card') or card['row'], states)
    children = card.get('cards', []) + card.get('entities', [])
    if children:
        return [b for c in children if isinstance(c, dict) and 'type' in c for b in visible_buttons(c, states)]
    return [card] if card['type'] == 'button' else []


def actions(rows, link_state, listening="off", *, language="es", connect_state="unknown"):
    panel = generator().build_dashboard(rows, ENTRY, language=language)
    states = {
        by_key(rows, "interactive_connected")["entity_id"]: {'state': link_state, 'usable': link_state == 'on'},
        by_key(rows, "connect_interactive")["entity_id"]: connect_state,
        by_key(rows, "close_interactive")["entity_id"]: 'unknown' if link_state == 'on' else 'unavailable',
        by_key(rows, "read_interactive")["entity_id"]: 'unknown' if link_state == 'on' else 'unavailable',
    }
    controls = [row for row in rows if row["config_entry_id"] == ENTRY
                and row["unique_id"].endswith("_watch_connection")]
    if controls:
        states[controls[0]["entity_id"]] = listening
    connection_ids = {by_key(rows, key)["entity_id"] for key in (
        "connect_interactive", "close_interactive", "read_interactive")}
    connection_ids.update(row["entity_id"] for row in controls)
    return [button for button in visible_buttons(panel["views"][0]["cards"][0], states)
            if button["entity"] in connection_ids]


@pytest.mark.parametrize("modern", [False, True], ids=["legacy", "modern"])
@pytest.mark.parametrize("link", ["on", "off", "unknown", "unavailable"])
@pytest.mark.parametrize("listening", ["on", "off", "unknown", "unavailable"])
def test_native_connection_actions_follow_link_not_listening(modern, link, listening):
    rows = modern_registry() if modern else registry()
    buttons = actions(rows, link, listening)
    expected = []
    if link == "on":
        expected = [("Cerrar conexión" if modern else "Desconectar reloj", by_key(rows, "close_interactive")["entity_id"]),
                    ("Actualizar datos del reloj", by_key(rows, "read_interactive")["entity_id"])]
    elif link in ("off", "unknown"):
        expected = [("Conectar reloj", by_key(rows, "connect_interactive")["entity_id"])]
    assert [(button["name"], button["entity"]) for button in buttons] == expected
    for button in buttons:
        assert button["tap_action"] == {"action": "toggle"}
        assert button["hold_action"] == button["double_tap_action"] == {"action": "none"}


@pytest.mark.parametrize("modern", [False, True])
@pytest.mark.parametrize("link", ["off", "unknown"])
def test_unavailable_native_connect_is_not_offered(modern, link):
    rows = modern_registry() if modern else registry()
    assert actions(rows, link, "on", connect_state="unavailable") == []


def test_custom_native_ids_and_foreign_listener_cannot_change_selected_actions():
    rows = modern_registry()
    for key, entity in (("interactive_connected", "binary_sensor.my_link"),
                        ("connect_interactive", "button.my_connect"),
                        ("close_interactive", "button.my_disconnect"),
                        ("watch_connection", "switch.my_listener")):
        by_key(rows, key)["entity_id"] = entity
    before = copy.deepcopy(rows)
    expected = generator().build_dashboard(rows, ENTRY)
    rows.append(dict(rows[-1], config_entry_id="foreign-entry",
                     unique_id="foreign_watch_connection", entity_id="switch.foreign_listener"))
    assert generator().build_dashboard(rows, ENTRY) == expected
    assert rows[:-1] == before
    assert "switch.foreign_listener" not in set(references(expected))
    assert [b['entity'] for b in actions(rows, 'on', 'off')][0] == 'button.my_disconnect'
    assert [b['entity'] for b in actions(rows, 'off', 'on')] == ['button.my_connect']
    assert {"button.my_connect", "button.my_disconnect"} <= set(references(expected))


def test_english_native_action_labels():
    assert [b["name"] for b in actions(registry(), "on", language="en")] == ["Disconnect watch", "Refresh watch data"]
    assert [b["name"] for b in actions(modern_registry(), "on", language="en")] == ["Close connection", "Refresh watch data"]
    for rows in (registry(), modern_registry()):
        assert [b["name"] for b in actions(rows, "off", language="en")] == ["Connect watch"]
