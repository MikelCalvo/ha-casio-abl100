"""A listening preference never becomes a dashboard write or changes manual availability."""
import copy

import pytest

from tests.dashboard.test_clock_controls import rows
from tests.dashboard.test_connection_actions import visible_buttons
from tests.dashboard.test_generator import ENTRY, by_key, generator, references
from tests.dashboard.test_streamlined import walk


@pytest.mark.parametrize("size", [37, 45, 48])
@pytest.mark.parametrize("language", ["es", "en"])
@pytest.mark.parametrize("link", ["on", "off", "unknown", "unavailable"])
@pytest.mark.parametrize("listening", ["on", "off", "unknown", "unavailable"])
def test_daily_manual_actions_are_contextual_and_never_toggle_listening(size, language, link, listening):
    data = rows(legacy_clock=size >= 45, settings=size == 48)
    before = copy.deepcopy(data)
    panel = generator().build_dashboard(data, ENTRY, language)
    main, = panel["views"]
    manual_ids = {by_key(data, key)["entity_id"] for key in (
        "connect_interactive", "close_interactive", "read_interactive")}
    listener = by_key(data, 'watch_connection')['entity_id']
    assert manual_ids <= set(references(main)) and listener not in set(references(main))
    states = {by_key(data, "interactive_connected")["entity_id"]: {'state': link, 'usable': link == 'on'},
              listener: listening,
              by_key(data, 'close_interactive')['entity_id']: 'unknown' if link == 'on' else 'unavailable'}
    buttons = visible_buttons(main["cards"][0], states)
    expected_manual = ('close_interactive', 'read_interactive') if link == 'on' else (
        ('connect_interactive',) if link in ('off', 'unknown') else ())
    assert {b['entity'] for b in buttons} == {by_key(data, key)['entity_id'] for key in (
        "apply_alarm_draft", "discard_alarm_draft", *expected_manual,
        *(("primary_time_zone", "secondary_time_zone", "time_format_setting") if size == 48 else ())) }
    assert data == before
    for node in walk(main):
        assert node.get("tap_action", {}).get("action") not in ("call-service", "perform-action")
        assert node.get("hold_action", {"action": "none"}) == {"action": "none"}
        assert node.get("double_tap_action", {"action": "none"}) == {"action": "none"}
