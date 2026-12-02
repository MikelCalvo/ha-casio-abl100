"""Characterize the real HA visibility and targeting contracts of the watch."""

from datetime import timedelta

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.helpers import (
    area_registry as ar,
    category_registry as cr,
    entity_registry as er,
    label_registry as lr,
)
from homeassistant.helpers.entity import Entity
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_recorder_block_till_done

from tests.ha.test_native_alarm_runtime import ADDRESS, native
from tests.ha.test_native_interactive_ui_runtime import entities


WATCH_ROLES = {
    'binary_sensor': {'hourly_signal', 'interactive_connected'},
    'button': {
        'apply_alarm_draft', 'apply_primary_time_draft', 'apply_secondary_offset_draft',
        'close_interactive', 'connect_interactive', 'discard_alarm_draft',
        'discard_clock_draft', 'read_alarms', 'read_all', 'read_clock_configuration',
        'read_interactive', 'read_steps', 'read_time_zones', 'sync_primary_time',
    },
    'datetime': {'primary_time_draft'},
    'number': {'auto_time_adjustment_minute', 'secondary_standard_offset_draft'},
    'select': {
        'auto_time_setting', 'primary_time_zone', 'primary_time_zone_draft',
        'secondary_time_zone', 'time_format_setting',
    },
    'sensor': {
        *(f'alarm_{slot}' for slot in range(1, 6)),
        'automatic_time_adjustment', 'home_standard_utc_offset', 'last_alarm_read',
        'last_sync', 'last_time_zone_read', 'secondary_standard_utc_offset',
        'steps_today', 'time_format', 'timer_encoded_duration',
    },
    'switch': {
        *(f'alarm_{slot}_enabled_draft' for slot in range(1, 6)),
        'hourly_signal_draft', 'watch_connection',
    },
    'time': {f'alarm_{slot}_time_draft' for slot in range(1, 6)},
}

# Approved device-page groups. HA derives Controls/Sensors from the domain when
# entity_category is unset. Keep this oracle independent of the platform code.
DEVICE_PAGE_ROLES = {
    'control': {
        *(f'alarm_{slot}_{field}_draft' for slot in range(1, 6) for field in ('enabled', 'time')),
        'apply_alarm_draft', 'close_interactive', 'connect_interactive', 'discard_alarm_draft',
        'hourly_signal_draft', 'read_all', 'read_interactive', 'watch_connection',
    },
    'sensor': {'last_sync', 'steps_today'},
    'config': {
        'apply_primary_time_draft', 'apply_secondary_offset_draft', 'auto_time_adjustment_minute',
        'auto_time_setting', 'discard_clock_draft', 'primary_time_draft', 'primary_time_zone',
        'primary_time_zone_draft', 'secondary_standard_offset_draft', 'secondary_time_zone',
        'sync_primary_time', 'time_format_setting',
    },
    'diagnostic': {
        *(f'alarm_{slot}' for slot in range(1, 6)),
        'automatic_time_adjustment', 'home_standard_utc_offset', 'hourly_signal',
        'interactive_connected', 'last_alarm_read', 'last_time_zone_read', 'read_alarms',
        'read_clock_configuration', 'read_steps', 'read_time_zones',
        'secondary_standard_utc_offset', 'time_format', 'timer_encoded_duration',
    },
}
EXPECTED_CATEGORIES = {
    role: group if group in ('config', 'diagnostic') else None
    for group, roles in DEVICE_PAGE_ROLES.items() for role in roles
}

HIDDEN_DEFAULT_ROLES = {'last_alarm_read', 'last_time_zone_read', 'primary_time_zone_draft'}


def try_hidden_defaults(monkeypatch):
    """Apply a test-only alternative to the real platform's default getter."""
    original = Entity.entity_registry_visible_default
    hidden_unique_ids = {f'{ADDRESS}_{role}' for role in HIDDEN_DEFAULT_ROLES}
    monkeypatch.setattr(Entity, 'entity_registry_visible_default', property(
        lambda self: self.unique_id not in hidden_unique_ids
        and original.__get__(self, type(self)),
    ))


@pytest.fixture
def proposed_hidden_defaults(monkeypatch):
    try_hidden_defaults(monkeypatch)


@pytest.fixture
async def ui(native, hass_client, hass_ws_client):
    assert await async_setup_component(native.hass, 'api', {})
    assert await async_setup_component(native.hass, 'config', {})
    return await hass_client(), await hass_ws_client()


async def ws_request(ws, command, **payload):
    await ws.send_json_auto_id({'type': command, **payload})
    reply = await ws.receive_json()
    assert reply['success'], reply
    return reply['result']


async def update(ws, entry, **changes):
    return await ws_request(ws, 'config/entity_registry/update', entity_id=entry.entity_id, **changes)


async def state(client, entity_id):
    async with client.get(f'/api/states/{entity_id}') as reply:
        assert reply.status == 200
        return await reply.json()


async def test_native_device_registry_and_rest_keep_all_enabled_states(native, ui):
    """The stock device page registry feed contains every related watch entity."""
    p = native
    client, ws = ui
    by_role = entities(p)
    assert len(by_role) == 50
    assert {key: entry.domain for key, entry in by_role.items()} == {
        key: domain for domain, keys in WATCH_ROLES.items() for key in keys
    }
    assert {e.unique_id for e in by_role.values()} == {f'{ADDRESS}_{key}' for key in by_role}
    device_ids = {e.device_id for e in by_role.values()}
    assert len(device_ids) == 1 and None not in device_ids
    device_id, = device_ids
    assert not p.wire.calls

    devices = await ws_request(ws, 'config/device_registry/list')
    device, = [candidate for candidate in devices if candidate['id'] == device_id]
    assert device['identifiers'] == [['casio_abl100', ADDRESS]]
    assert device['config_entries'] == [p.watch.entry_id]

    rows = await ws_request(ws, 'config/entity_registry/list')
    watch_rows = {row['entity_id']: row for row in rows if row['device_id'] == device_id}
    assert set(watch_rows) == {e.entity_id for e in by_role.values()}
    for e in by_role.values():
        row = watch_rows[e.entity_id]
        assert (row['unique_id'], row['id'], row['platform'], row['config_entry_id']) == (
            e.unique_id, e.id, 'casio_abl100', p.watch.entry_id,
        )
        assert row['disabled_by'] is None
        assert row['hidden_by'] is None
    async with client.get('/api/states') as reply:
        assert reply.status == 200
        assert set(watch_rows) <= {row['entity_id'] for row in await reply.json()}

    groups = {group: set() for group in DEVICE_PAGE_ROLES}
    for role, e in by_role.items():
        group = watch_rows[e.entity_id]['entity_category']
        if group is None:
            group = 'sensor' if e.domain in ('sensor', 'binary_sensor') else 'control'
        groups[group].add(role)
    assert groups == DEVICE_PAGE_ROLES


async def test_existing_persisted_rows_gain_categories_on_reload(native, ui, hass_storage):
    p = native
    client, ws = ui
    registry = er.async_get(p.hass)
    legacy = entities(p)
    assert len(legacy) == 50
    zone = legacy['primary_time_zone_draft']
    area = ar.async_get(p.hass).async_create('Synthetic watch area')
    label = lr.async_get(p.hass).async_create('Synthetic watch label')
    category = cr.async_get(p.hass).async_create(scope='entities', name='Personal group')
    await update(ws, zone, new_entity_id='select.personal_target_zone',
                 name='Personal target zone', icon='mdi:watch', aliases=['Personal zone'],
                 labels=[label.label_id], area_id=area.id,
                 categories={'entities': category.category_id},
                 options_domain='synthetic', options={'preserve': True})
    await update(ws, legacy['last_alarm_read'], hidden_by='user')
    await update(ws, legacy['read_steps'], disabled_by='user')
    external = registry.async_get_or_create('sensor', 'synthetic', 'unrelated',
                                          entity_category=er.EntityCategory.CONFIG)
    # Renaming a loaded entity can re-add it, so seed the old values after all
    # customization events have finished and before saving the legacy rows.
    await p.hass.async_block_till_done()
    for e in entities(p).values():
        registry.async_update_entity(e.entity_id, entity_category=None)

    async def persist_registry():
        # Flush HA's scheduled save through its normal final-write listener. The
        # inherited storage fixture holds the serialized rows instead of using a live store.
        p.hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
        await p.hass.async_block_till_done()
        rows = hass_storage[er.STORAGE_KEY]['data']['entities']
        owned = {e['unique_id'].removeprefix(ADDRESS + '_'): e for e in rows
                 if e['config_entry_id'] == p.watch.entry_id}
        return owned, next(e for e in rows if e['id'] == external.id)

    before, external_before = await persist_registry()
    assert set(before) == EXPECTED_CATEGORIES.keys()
    assert all(e['entity_category'] is None for e in before.values())
    custom = before['primary_time_zone_draft']
    assert custom['entity_id'] == 'select.personal_target_zone'
    assert custom['name'] == 'Personal target zone' and custom['icon'] == 'mdi:watch'
    assert custom['aliases_v2'] == ['Personal zone'] and custom['labels'] == [label.label_id]
    assert custom['area_id'] == area.id and custom['options']['synthetic'] == {'preserve': True}
    assert custom['categories'] == {'entities': category.category_id}
    assert before['last_alarm_read']['hidden_by'] == before['read_steps']['disabled_by'] == 'user'
    watch_settings = (p.watch.data, p.watch.options)
    assert not p.wire.calls and not p.bleak.call_count

    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    await p.hass.async_block_till_done()
    after, external_after = await persist_registry()
    assert external_after == external_before
    assert (p.watch.data, p.watch.options) == watch_settings
    assert (await state(client, custom['entity_id']))['attributes']['friendly_name'] == 'Personal target zone'
    assert p.hass.states.get(after['read_steps']['entity_id']) is None
    assert not p.wire.calls and not p.bleak.call_count
    assert {role: row['entity_category'] for role, row in after.items()} == EXPECTED_CATEGORIES
    # Every stored identity/setting stays byte-for-value equal, except HA's own
    # modified_at bookkeeping on rows whose integration category changed.
    for role, row in after.items():
        expected = {**before[role], 'entity_category': EXPECTED_CATEGORIES[role]}
        if EXPECTED_CATEGORIES[role] is not None:
            expected['modified_at'] = row['modified_at']
        assert row == expected


async def test_explicit_clock_draft_services_still_route_without_wire(native):
    p = native
    rows = entities(p)

    async def call(role, action, **data):
        row = rows[role]
        await p.hass.services.async_call(row.domain, action, {'entity_id': row.entity_id, **data},
                                         blocking=True)

    await call('primary_time_zone_draft', 'select_option', option='Europe/Madrid')
    await call('secondary_standard_offset_draft', 'set_value', value=120)
    assert p.session.clock_draft.primary_time_zone == 'Europe/Madrid'
    assert p.session.clock_draft.secondary_offset == 120
    await call('discard_clock_draft', 'press')
    assert p.session.clock_draft.secondary_offset is None
    assert not p.wire.calls and not p.bleak.call_count


async def test_hidden_creation_defaults_and_explicit_show_survive_reload(
    proposed_hidden_defaults, native, ui,
):
    """Creation-only hidden metadata is distinct from disabling or overriding a user."""
    p = native
    client, ws = ui
    before = entities(p)
    assert {role for role, e in before.items() if e.hidden_by == er.RegistryEntryHider.INTEGRATION} == HIDDEN_DEFAULT_ROLES
    assert all(e.disabled_by is None for e in before.values())
    assert all(p.hass.states.get(e.entity_id) for e in before.values())
    zone = before['primary_time_zone_draft']
    override = await update(ws, zone, hidden_by=None, name='Personal target zone')
    assert override['entity_entry']['hidden_by'] is None
    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    await p.hass.async_block_till_done()
    after = entities(p)
    assert after['primary_time_zone_draft'].hidden_by is None
    assert after['primary_time_zone_draft'].name == 'Personal target zone'
    assert after['primary_time_zone_draft'].capabilities == zone.capabilities
    assert (await state(client, zone.entity_id))['attributes']['friendly_name'] == 'Personal target zone'
    assert after['last_alarm_read'].hidden_by == er.RegistryEntryHider.INTEGRATION
    assert not p.wire.calls


async def test_existing_rows_keep_overrides_when_new_defaults_are_hidden(native, ui, monkeypatch):
    """Existing visible rows and user-hidden rows are distinct from creation defaults."""
    p = native
    client, ws = ui
    registry = er.async_get(p.hass)
    by_role = entities(p)
    alarm, clock, zone = (by_role[key] for key in ('last_alarm_read', 'last_time_zone_read', 'primary_time_zone_draft'))
    area = ar.async_get(p.hass).async_create('Synthetic watch area')
    label = lr.async_get(p.hass).async_create('Synthetic watch label')
    customized = await update(ws, zone, new_entity_id='select.personal_target_zone',
                              name='Personal target zone', icon='mdi:watch',
                              aliases=['Personal zone'], labels=[label.label_id], area_id=area.id,
                              options_domain='synthetic', options={'preserve': True})
    custom = customized['entity_entry']
    assert custom['entity_id'] == 'select.personal_target_zone'
    assert custom['aliases'] == ['Personal zone'] and custom['labels'] == [label.label_id]
    assert custom['area_id'] == area.id and custom['options']['synthetic'] == {'preserve': True}
    hidden = await update(ws, alarm, hidden_by='user')
    assert hidden['entity_entry']['hidden_by'] == 'user'
    external = registry.async_get_or_create('sensor', 'synthetic', 'unrelated',
                                          suggested_object_id='external_visibility_control',
                                          hidden_by=er.RegistryEntryHider.USER)
    await p.hass.async_block_till_done()
    before = entities(p)
    assert before['last_time_zone_read'].hidden_by is clock.hidden_by is None
    assert before['primary_time_zone_draft'].hidden_by is None
    assert len(before) == 50

    try_hidden_defaults(monkeypatch)
    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    await p.hass.async_block_till_done()
    after = entities(p)
    assert after == before  # Includes all stable IDs, capabilities and registry overrides.
    assert registry.async_get(external.entity_id) == external
    restored = await ws_request(ws, 'config/entity_registry/get', entity_id=custom['entity_id'])
    assert restored == custom
    assert (await state(client, custom['entity_id']))['attributes']['friendly_name'] == 'Personal target zone'
    assert not p.wire.calls


@pytest.fixture
async def recorder_ready(async_test_recorder, hass):
    # Install Recorder's registry listener before the watch platforms subscribe.
    async with async_test_recorder(hass):
        assert await async_setup_component(hass, 'history', {})
        await hass.async_start()
        yield


async def test_user_hiding_preserves_explicit_automation_and_recorder_history(
    recorder_ready, native, ui,
):
    p = native
    client, ws = ui
    row = entities(p)['alarm_1_time_draft']
    trigger = 'casio_visibility_fixture'
    values = ['06:10:00', '07:20:00']
    automation = {
        'id': trigger, 'alias': 'Synthetic watch automation',
        'trigger': [{'platform': 'event', 'event_type': trigger}],
        'action': [{
            'service': 'time.set_value',
            'target': {'entity_id': row.entity_id},
            'data': {'time': '{{ trigger.event.data.value }}'},
        }],
    }
    assert await async_setup_component(p.hass, 'automation', {'automation': [automation]})
    await p.hass.async_block_till_done()
    start = (dt_util.utcnow() - timedelta(seconds=1)).isoformat()
    recorded = []
    for index, value in enumerate(values):
        if index:
            result = await update(ws, row, hidden_by='user')
            assert result['entity_entry']['hidden_by'] == 'user'
            assert await p.hass.config_entries.async_reload(p.watch.entry_id)
            await p.hass.async_block_till_done()
            assert entities(p)['alarm_1_time_draft'].id == row.id
        p.hass.bus.async_fire(trigger, {'value': value})
        await p.hass.async_block_till_done()
        current = await state(client, row.entity_id)
        assert current['state'] == value
        recorded.append((value, dt_util.parse_datetime(current['last_changed'])))
    await async_recorder_block_till_done(p.hass)
    async with client.get(f'/api/history/period/{start}', params={
        'filter_entity_id': row.entity_id, 'significant_changes_only': '0',
    }) as reply:
        assert reply.status == 200
        history = await reply.json()
    assert len(history) == 1
    assert all(item['entity_id'] == row.entity_id for item in history[0])
    # The registry update/reload can emit repeat snapshots of the same draft.
    # Require the original state transition (including timestamp), not a copy.
    samples = [(item['state'], dt_util.parse_datetime(item['last_changed'])) for item in history[0]]
    assert samples.index(recorded[0]) < samples.index(recorded[1])
    assert not p.wire.calls


@pytest.mark.parametrize('target_kind', ['device_id', 'area_id', 'label_id'])
@pytest.mark.parametrize('metadata', ['hidden', 'diagnostic'])
async def test_metadata_can_change_native_indirect_targets(native, ui, target_kind, metadata):
    """The native device/area/label selectors do not treat visibility as UI-only."""
    p = native
    client, ws = ui
    # The time domain contains only local alarm drafts, no live watch setters.
    row = entities(p)['alarm_1_time_draft']
    if target_kind == 'area_id':
        target_id = ar.async_get(p.hass).async_create('Synthetic target area').id
        await update(ws, row, area_id=target_id)
    elif target_kind == 'label_id':
        target_id = lr.async_get(p.hass).async_create('Synthetic target label').label_id
        await update(ws, row, labels=[target_id])
    else:
        target_id = row.device_id

    async def set_draft(value, **target):
        async with client.post('/api/services/time/set_value', json={'time': value, **target}) as reply:
            assert reply.status == 200
        return (await state(client, row.entity_id))['state']

    target = {target_kind: target_id}
    assert await set_draft('06:10:00', **target) == '06:10:00'

    if metadata == 'hidden':
        result = await update(ws, row, hidden_by='user')
        assert result['entity_entry']['hidden_by'] == 'user'
    else:
        # Like the integration description, this is a native registry category,
        # not a user-facing list category. WS has no setter for entity_category.
        er.async_get(p.hass).async_update_entity(row.entity_id, entity_category=er.EntityCategory.DIAGNOSTIC)
    rows = await ws_request(ws, 'config/entity_registry/list')
    entry = next(e for e in rows if e['entity_id'] == row.entity_id)
    assert entry['disabled_by'] is None
    assert entry['hidden_by'] == ('user' if metadata == 'hidden' else None)
    assert entry['entity_category'] == ('diagnostic' if metadata == 'diagnostic' else None)

    expected = '07:20:00' if metadata == 'diagnostic' and target_kind == 'label_id' else '06:10:00'
    assert await set_draft('07:20:00', **target) == expected
    assert await set_draft('08:30:00', entity_id=row.entity_id) == '08:30:00'
    assert not p.wire.calls
