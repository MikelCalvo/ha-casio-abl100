"""Default Casio dashboard: one daily view, only contextual help."""
import json

import pytest

from tests.dashboard.test_generator import ENTRY, by_key, generator, references, registry
from tests.dashboard.test_public_panel import public_rows
from tests.dashboard.test_streamlined import walk


@pytest.mark.parametrize('rows', [registry, public_rows])
@pytest.mark.parametrize('language', ['es', 'en'])
def test_daily_has_no_information_page_or_permanent_draft_disclaimer(rows, language):
    panel = generator().build_dashboard(rows(), ENTRY, language)
    assert [v['path'] for v in panel['views']] == ['watch']
    rendered = json.dumps(panel, ensure_ascii=False)
    assert all(x not in rendered for x in ('./information', 'GET11', '## Ajustes del reloj', '## Watch settings',
                                             'son borradores, incluso sin conexión', 'are drafts, even while offline'))
    assert 'native_status' not in rendered


@pytest.mark.parametrize('language, labels', [
    ('es', ('Puesta en hora automática', 'Minuto de sincronización', 'Pitido a cada hora en punto')),
    ('en', ('Automatic time sync', 'Minute of the sync', 'Beep on the hour')),
])
def test_clear_clock_labels_and_one_alarm_send(language, labels):
    data = public_rows()
    panel = generator().build_dashboard(data, ENTRY, language)
    for key, label in zip(('auto_time_setting', 'auto_time_adjustment_minute', 'hourly_signal_draft'), labels):
        entity = by_key(data, key)['entity_id']
        row, = [c for c in walk(panel) if c.get('entity') == entity and c.get('name') == label]
        if key.startswith('auto_time'):
            assert row['type'] == 'button' and 'action_name' in row
            assert row['tap_action']['action'] == 'more-info'
            assert row['hold_action'] == row['double_tap_action'] == {'action': 'none'}
    buttons = [c for c in walk(panel) if c.get('tap_action', {}).get('action') == 'toggle']
    assert {c['entity'] for c in buttons} == {by_key(data, k)['entity_id'] for k in (
        'connect_interactive', 'close_interactive', 'read_clock_configuration', 'read_interactive',
        'apply_alarm_draft', 'discard_alarm_draft')}
    assert sum(c['entity'] == by_key(data, 'apply_alarm_draft')['entity_id'] for c in buttons) == 1
    assert by_key(data, 'watch_connection')['entity_id'] not in {c['entity'] for c in buttons}


def test_clock_recovery_is_a_contextual_read_only_row_and_hides_clock_edit_rows():
    data = public_rows()
    panel = generator().build_dashboard(data, ENTRY)
    nodes = list(walk(panel))
    guarded = [c for c in nodes if c.get('type') == 'conditional' and 'row' in c]
    read, = [c for c in guarded if c['row'].get('entity') == by_key(data, 'read_clock_configuration')['entity_id']]
    assert read['row']['tap_action']['action'] == 'toggle'
    assert {'condition': 'state', 'entity': by_key(data, 'interactive_connected')['entity_id'], 'state': 'on'} in read['conditions']
    pending = read['conditions'][0]
    assert pending['condition'] == 'or'
    assert {c['attribute'] for c in pending['conditions']} == {'needs_reconciliation'}
    assert {c['state'] for c in pending['conditions']} == {'true'}
    for key in ('auto_time_setting','auto_time_adjustment_minute'):
        row, = [c for c in guarded if c['row'].get('entity') == by_key(data, key)['entity_id']]
        assert row['conditions'] == [{'condition': 'not', 'conditions': [pending]}]
    assert by_key(data, 'sync_primary_time')['entity_id'] not in set(references(panel))
    assert 'no sea B' in read['row']['tap_action']['confirmation']['text']
