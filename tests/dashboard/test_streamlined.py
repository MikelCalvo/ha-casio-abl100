"""One stock daily view; diagnostics remain in Home Assistant’s device UI."""

import json
from tests.dashboard.test_generator import (
    generator,
    registry,
    ENTRY,
    IDENTITY,
    by_key,
    references,
)


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def modern_registry():
    return registry() + [
        dict(
            config_entry_id=ENTRY,
            platform="casio_abl100",
            unique_id=f"{IDENTITY}_watch_connection",
            entity_id="switch.custom_watch_listening",
            disabled_by=None,
        )
    ]


def test_primary_view_is_small_and_omits_diagnostics():
    panel = generator().build_dashboard(registry(), ENTRY)
    main, = panel["views"]
    assert main["path"] == "watch"
    assert len(main["cards"]) == 1 and main["cards"][0]["type"] == "vertical-stack"
    assert len(main["cards"][0]["cards"]) <= 6
    serialized = json.dumps(main, ensure_ascii=False)
    for raw in ("wait_expires_at", "group_results", "native_status", "Lectura única",
                "Editor por etapas", "Borradores locales", "read_all", "./information"):
        assert raw not in serialized
    assert all(label in serialized for label in ("Conecta el reloj", "Enviar cambios", "Casio"))
    assert set(references(panel)) < {e["entity_id"] for e in registry() if e["config_entry_id"] == ENTRY}
    assert not any("foreign" in r for r in references(panel))
    send, = [c for c in walk(main) if c.get("type") == "button"
             and c.get("entity") == by_key(registry(), "apply_alarm_draft")["entity_id"]]
    assert send["tap_action"]["confirmation"]["text"]
    assert send["tap_action"]["action"] == "toggle"
    assert send["hold_action"] == {"action": "none"}


def test_modern_has_only_contextual_manual_actions_and_read_only_listening_status():
    rows = modern_registry()
    main, = generator().build_dashboard(rows, ENTRY)["views"]
    control_ids = {by_key(rows, key)["entity_id"] for key in (
        "connect_interactive", "close_interactive", "read_interactive")}
    conditional = {n['row']['entity'] for n in walk(main) if n.get('type') == 'conditional'}
    assert control_ids <= conditional
    assert 'switch.custom_watch_listening' not in set(references(main))
    serialized = json.dumps(main, ensure_ascii=False)
    assert "cada 30" not in serialized and 'switch.custom_watch_listening' not in serialized
    assert 'automatic_status' in serialized


def test_legacy_primary_keeps_only_safe_manual_connect_fallback():
    rows = registry()
    main = generator().build_dashboard(rows, ENTRY)["views"][0]
    assert by_key(rows, "connect_interactive")["entity_id"] in set(references(main))
    assert by_key(rows, "close_interactive")["entity_id"] in set(references(main))
    assert "cada 30" not in json.dumps(main, ensure_ascii=False)


def test_optional_listening_entity_uses_same_validation_as_required_controls():
    import pytest

    for patch in (
        {"disabled_by": "user"},
        {"entity_id": "sensor.invalid"},
        {"entity_id": "switch.bad__id"},
        {"unique_id": "foreign_watch_connection"},
    ):
        rows = modern_registry()
        rows[-1].update(patch)
        with pytest.raises(ValueError):
            generator().build_dashboard(rows, ENTRY)
