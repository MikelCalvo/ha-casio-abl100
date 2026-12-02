import copy

import pytest

from tests.dashboard.test_generator import ENTRY, IDENTITY, generator, registry


ROWS = [dict(config_entry_id=ENTRY, platform='casio_abl100', disabled_by=None,
             unique_id=IDENTITY + '_' + key, entity_id=entity) for key, entity in (
    ('auto_time_setting', 'select.renamed_casio_auto_setting'),
    ('auto_time_adjustment_minute', 'number.renamed_casio_auto_minute'),
)]


def objects(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


@pytest.mark.parametrize('language', ['es', 'en'])
def test_auto_time_uses_explicit_confirmed_stock_controls(language):
    source = registry() + copy.deepcopy(ROWS)
    baseline = copy.deepcopy(source)
    dashboard = generator().build_dashboard(source, ENTRY, language=language)
    assert source == baseline
    for row in ROWS:
        cards = [x for x in objects(dashboard) if x.get('entity') == row['entity_id'] and 'tap_action' in x]
        assert len(cards) == 1
        card, = cards
        assert card['type'] == 'button'
        # Raw HA entity state may be cached; Watch renders qualified readback separately.
        assert 'show_state' not in card and card.get('action_name')
        assert card['tap_action']['action'] == 'more-info'
        assert card['tap_action']['confirmation']['text']
        assert card['hold_action'] == card['double_tap_action'] == {'action': 'none'}


@pytest.mark.parametrize('rows', [ROWS[:1], ROWS[1:], ROWS + ROWS[:1]])
def test_incomplete_or_ambiguous_auto_time_controls_fail_closed(rows):
    with pytest.raises(ValueError):
        generator().build_dashboard(registry() + rows, ENTRY)
