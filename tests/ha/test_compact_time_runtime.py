"""Real HA select services through retained native API; external wire only fake."""
import asyncio
from datetime import datetime, time, timezone
from unittest.mock import patch
import pytest
from aioesphomeapi.api_pb2 import BluetoothGATTWriteRequest
from homeassistant.exceptions import HomeAssistantError
from tests.ha.test_native_alarm_runtime import native, TARGET
from tests.ha.test_native_alarm_editing_runtime import spin_until
from tests.ha.test_native_interactive_ui_runtime import entities, press, connect_ui
from tests.ha.test_clock_control_support import ClockWire, QUERIES, DST, HOME, set_native

COMPACT_KEYS = {'primary_time_zone', 'secondary_time_zone', 'time_format_setting'}
AUTO_TIME_KEYS = {'auto_time_setting', 'auto_time_adjustment_minute'}
BASIC = bytes.fromhex('13 a2 80 43 54 65 76 87 98 a9 ba cb')
SECONDARY = bytes.fromhex('1e 01 c5 d6 24 00 00')


class CompactWire(ClockWire):
    def __init__(self):
        super().__init__()
        self.basic = BASIC
        self.basic_gets = []
        self.basic_mutate = None
        self.bad_basic = False

    def clock_memory(self, address):
        return self.clock_memories.setdefault(address, dict(zip(QUERIES, (DST, HOME, SECONDARY))))

    def send_message(self, request):
        if isinstance(request, BluetoothGATTWriteRequest):
            raw = bytes(request.data)
            if raw == b'\x13' and request.handle != 61:
                self.calls.append(request)
                self.basic_gets.append(request)
                value = self.basic
                if self.bad_basic:
                    value = value[:-1]
                elif self.basic_mutate and len(self.basic_gets) > 1:
                    value = self.basic_mutate(value)
                self.notify(request.address, 61, value)
                return
            if raw[0] == 0x13 and request.handle == 61:
                self.calls.append(request)
                stage = 'clockset13'
                if self.before:
                    self.before(stage, request)
                if self.failure_stage == stage:
                    raise self.failure
                self.clock_sets.append(request)
                self.basic = raw
                if self.clock_noise:
                    self.notify(request.address, 61, self.clock_noise)
                if self.hold_clock == stage:
                    self.entered.set()
                    self.clock_pending.append(request)
                else:
                    for response in self.responses(request):
                        self.emit(response)
                if self.after:
                    self.after(stage, request)
                return
        super().send_message(request)


@pytest.fixture
async def compact(native):
    native.wire = native.api.wire = CompactWire()
    yield native


def state(p, key):
    return p.hass.states.get(entities(p)[key].entity_id)


async def choose(p, key, option):
    assert key in entities(p), 'Missing compact native selector'
    await set_native(p, key, 'select_option', 'option', option)


@pytest.mark.parametrize('option,count', [('24h', 1), ('12h', 0)])
async def test_format_service_preserves12_bytes_actual_readback_and_alarm_draft(compact, option, count):
    p = compact
    assert 'time_format_setting' in entities(p), 'Missing compact native selector'
    assert state(p, 'time_format_setting').state == 'unknown'
    p.session.stage_alarm_time(2, time(9, 27))
    await p.session.save_alarm_draft()
    alarm = p.session.alarm_draft.revision, p.session.draft_storage.path.read_bytes()
    assert not p.wire.calls
    await connect_ui(p)
    await choose(p, 'time_format_setting', option)
    expected = BASIC[:1] + bytes(((BASIC[1] & 0xfe) | (option == '24h'),)) + BASIC[2:]
    assert [bytes(x.data) for x in p.wire.clock_sets] == ([expected] if count else [])
    assert len(p.wire.basic_gets) == 2 and not p.wire.clock_gets
    assert state(p, 'time_format_setting').state == option
    assert state(p, 'time_format_setting').attributes['fresh'] is True
    assert state(p, 'time_format_setting').attributes['target_only'] is False
    assert p.session.clock_draft.submitted_count == p.session.clock_draft.att_completed_count == count
    assert not p.session.clock_safety.blocked
    assert alarm == (p.session.alarm_draft.revision, p.session.draft_storage.path.read_bytes())
    await p.session.close_interactive()


async def test_reconcile_requires_complete_basic_as_well_as_zones(compact):
    p = compact
    await connect_ui(p)
    await p.session.clock_safety.pending(lambda: None)
    p.wire.bad_basic = True
    with pytest.raises(HomeAssistantError):
        await press(p, 'read_clock_configuration')
    assert p.session.clock_safety.blocked, 'Zones alone must not clear uncertain format'
    assert len(p.wire.basic_gets) == 1
    assert not p.wire.clock_sets


@pytest.mark.parametrize('fault', ['ff', 'partial', 'mismatch', 'opaque'])
async def test_format_refusal_barrier_and_truthful_readback(compact, fault):
    p = compact
    await connect_ui(p)
    if fault == 'ff':
        p.wire.clock_noise = b'\xff'
    elif fault == 'partial':
        p.wire.failure_stage = 'clockset13'
    elif fault == 'mismatch':
        p.wire.basic_mutate = lambda value: BASIC
    else:
        p.wire.basic_mutate = lambda value: value[:-1] + b'\x00'
    with pytest.raises(HomeAssistantError):
        await choose(p, 'time_format_setting', '24h')
    assert p.session.clock_safety.blocked
    assert p.session.clock_draft.submitted_count == 1
    if fault == 'mismatch':
        assert state(p, 'time_format_setting').state == '12h'
    if fault in ('ff', 'partial'):
        assert state(p, 'time_format_setting').attributes['fresh'] is False
    if p.session.interactive_session.active:
        await p.session.close_interactive()


async def test_format_cancel_reload_no_replay_and_explicit_complete_reconciliation(compact):
    p = compact
    assert 'time_format_setting' in entities(p), 'Missing compact native selector'
    await connect_ui(p)
    p.wire.hold_clock = 'clockset13'
    task = asyncio.create_task(choose(p, 'time_format_setting', '24h'))
    await spin_until(lambda: p.wire.entered.is_set() or task.done())
    assert p.wire.entered.is_set()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    p.wire.release_clock()
    assert p.session.clock_safety.blocked
    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    p.session = p.watch.runtime_data
    assert len(p.wire.clock_sets) == 1 and p.session.clock_safety.blocked
    assert state(p, 'time_format_setting').attributes['fresh'] is False
    await connect_ui(p)
    with pytest.raises(HomeAssistantError):
        await choose(p, 'time_format_setting', '12h')
    await press(p, 'read_clock_configuration')
    assert not p.session.clock_safety.blocked and len(p.wire.clock_sets) == 1
    assert state(p, 'time_format_setting').state == '24h'
    await p.session.close_interactive()


async def test_disconnected_invalid_busy_never_connect_or_set(compact):
    p = compact
    assert 'time_format_setting' in entities(p), 'Missing compact native selector'
    for option in ('bad', '24h'):
        with pytest.raises((HomeAssistantError, ValueError)):
            await choose(p, 'time_format_setting', option)
    assert not p.wire.calls
    await connect_ui(p)
    controller = p.session.interactive_session
    controller.operation_caller = asyncio.current_task()
    try:
        with pytest.raises(HomeAssistantError):
            await choose(p, 'time_format_setting', '24h')
        assert not p.wire.clock_sets and not p.wire.basic_gets
    finally:
        controller.operation_caller = None
        await p.session.close_interactive()


@pytest.mark.parametrize('profile,offset,dr,flags,hour', [
    ('UTC', 0, b'\x00\x00', 0, 12),
    ('Europe/Madrid', 4, b'\x04\x02', 3, 14),
])
async def test_primary_named_service_full_configuration_then_one_fresh09(compact, profile, offset, dr, flags, hour):
    p = compact
    assert COMPACT_KEYS <= entities(p).keys(), 'Missing compact native selectors'
    assert len(entities(p)) == 48 + len(AUTO_TIME_KEYS)
    p.session.stage_alarm_time(2, time(9, 27))
    await p.session.save_alarm_draft()
    alarm = p.session.alarm_draft.revision, p.session.draft_storage.path.read_bytes()
    if profile == 'UTC':
        p.wire.clock_memory(TARGET)[QUERIES[1]] = HOME[:4] + b'\x00\x00\x00'
    await connect_ui(p)
    first = datetime(2026, 7, 15, 12, 34, 56, tzinfo=timezone.utc)
    with patch('custom_components.casio_abl100.native_clock_edit.utcnow',
               side_effect=[first, first.replace(second=59)]):
        await choose(p, 'primary_time_zone', profile)
    expected_dst = DST[:3] + bytes((flags,)) + DST[4:]
    expected_primary = HOME[:4] + bytes((offset,)) + dr
    frames = [bytes(x.data) for x in p.wire.clock_sets]
    assert frames[:3] == [expected_dst, expected_primary, SECONDARY]
    assert len(frames) == 4 and frames[3][0] == 9 and frames[3][5] == hour and frames[3][7] == 59
    assert [bytes(x.data) for x in p.wire.clock_gets] == list(QUERIES) * 2
    assert state(p, 'primary_time_zone').state == profile
    assert state(p, 'primary_time_zone').attributes['value_semantics'] == 'compatible_named_configuration_not_city_identity'
    assert p.session.clock_safety.time_effect == 'att_completed'
    assert alarm == (p.session.alarm_draft.revision, p.session.draft_storage.path.read_bytes())
    await p.session.close_interactive()


@pytest.mark.parametrize('profile,offset,count', [('UTC', 0, 1), ('Asia/Tokyo', 36, 0)])
async def test_secondary_named_service_changes_only_offset_same_family(compact, profile, offset, count):
    p = compact
    assert 'secondary_time_zone' in entities(p), 'Missing compact native selector'
    await connect_ui(p)
    await choose(p, 'secondary_time_zone', profile)
    assert [bytes(x.data) for x in p.wire.clock_sets] == ([SECONDARY[:4] + bytes((offset,)) + SECONDARY[5:]] if count else [])
    assert [bytes(x.data) for x in p.wire.clock_gets] == list(QUERIES) * 2
    assert p.wire.clock_memory(TARGET)[QUERIES[0]] == DST
    assert p.wire.clock_memory(TARGET)[QUERIES[1]] == HOME
    assert state(p, 'secondary_time_zone').state == profile
    assert p.session.clock_safety.time_effect == 'not_submitted'
    await p.session.close_interactive()


async def test_secondary_named_rejects_fresh_incompatible_family_and_never_stamps_target(compact):
    p = compact
    assert 'secondary_time_zone' in entities(p), 'Missing compact native selector'
    await connect_ui(p)
    p.wire.clock_memory(TARGET)[QUERIES[2]] = SECONDARY[:5] + b'\x04\x02'
    with pytest.raises(HomeAssistantError):
        await choose(p, 'secondary_time_zone', 'UTC')
    assert not p.wire.clock_sets and not p.session.clock_safety.blocked
    assert state(p, 'secondary_time_zone').state == 'unknown'
    assert state(p, 'secondary_time_zone').attributes['fresh'] is True


async def test_readonly_observed_profiles_not_ha_default_and_stale_reload_zero_set(compact):
    p = compact
    assert COMPACT_KEYS <= entities(p).keys(), 'Missing compact native selectors'
    assert all(state(p, key).state == 'unknown' for key in COMPACT_KEYS)
    assert not p.wire.calls
    await connect_ui(p)
    await press(p, 'read_clock_configuration')
    assert state(p, 'primary_time_zone').state == 'Europe/Paris'
    assert state(p, 'secondary_time_zone').state == 'Asia/Tokyo'
    assert state(p, 'time_format_setting').state == '12h'
    assert all(state(p, key).state in state(p, key).attributes['options'] for key in COMPACT_KEYS)
    assert not getattr(p.session, '_zone_intents', {})
    assert state(p, 'primary_time_zone').attributes['profile_source'] == 'observed_compatible_configuration'
    stamps = {key: state(p, key).attributes['last_read'] for key in COMPACT_KEYS}
    assert not p.wire.clock_sets
    await p.session.close_interactive()
    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    p.session = p.watch.runtime_data
    assert not p.wire.clock_sets
    assert stamps == {key: state(p, key).attributes['last_read'] for key in COMPACT_KEYS}
    assert all(state(p, key).attributes['fresh'] is False for key in COMPACT_KEYS)
    assert state(p, 'primary_time_zone').state == 'Europe/Paris'
    assert state(p, 'secondary_time_zone').state == 'Asia/Tokyo'
    assert not hasattr(p.session.zone_snapshot, 'primary_dst_flags')
    assert not getattr(p.session, '_zone_intents', {})


async def test_authentic_projected_last_good_semantics_restored_without_io(compact):
    # Typed public projection pinned externally as f10937cb...87fd; no authority binding.
    from custom_components.casio_abl100.observations import _Zones
    from custom_components.casio_abl100.settings import ZoneConfiguration
    p = compact
    observed_at = datetime.fromisoformat('2026-10-23T18:47:06.978691+00:00')
    value = _Zones(True, True, ZoneConfiguration(0, 60, 60, 2),
                   ZoneConfiguration(1, 540, 0, 0))
    p.session.zone_snapshot = value
    p.session.zone_last_sync = observed_at
    p.session._queue_observation_save('zones')
    await p.hass.async_block_till_done()
    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    p.session = p.watch.runtime_data
    assert p.session.zone_snapshot == value
    assert p.session.zone_last_sync == observed_at
    assert not hasattr(p.session.zone_snapshot, 'primary_dst_flags')
    for key, expected in [('primary_time_zone', 'Europe/Paris'), ('secondary_time_zone', 'Asia/Tokyo')]:
        assert state(p, key).state == expected
        assert state(p, key).attributes['fresh'] is False
        assert state(p, key).attributes['last_read'] == observed_at.isoformat()
        assert state(p, key).attributes['profile_source'] == 'observed_compatible_configuration'
    assert not p.wire.calls and not getattr(p.session, '_zone_intents', {})


async def test_fresh_read_while_blocked_displays_without_reconciling_or_settings(compact):
    from tests.ha.test_unified_sync_runtime import drive
    p = compact
    await p.session.clock_safety.pending(lambda: None)
    before = p.session.clock_safety.path.read_bytes()
    await drive(asyncio.create_task(press(p, 'read_time_zones')), p)
    assert state(p, 'primary_time_zone').state == 'Europe/Paris'
    assert state(p, 'secondary_time_zone').state == 'Asia/Tokyo'
    assert state(p, 'primary_time_zone').attributes['fresh'] is True
    assert p.session.clock_safety.blocked
    assert p.session.clock_safety.path.read_bytes() == before
    assert not p.wire.clock_sets and not p.wire.sets
    await p.session.close_interactive()


@pytest.mark.parametrize('key,option', [('primary_time_zone', 'UTC'), ('secondary_time_zone', 'UTC')])
async def test_new_source_contract_refuses_cross_family_or_unknown_source_offset(compact, key, option):
    p = compact
    await connect_ui(p)
    if key == 'secondary_time_zone':
        p.wire.clock_memory(TARGET)[QUERIES[2]] = SECONDARY[:4] + b'\x08' + SECONDARY[5:]
    with pytest.raises(HomeAssistantError):
        await choose(p, key, option)
    assert not p.wire.clock_sets
    assert state(p, key).state == ('Europe/Paris' if key == 'primary_time_zone' else 'unknown')


async def test_intent_association_exact_alias_and_external_drift_invalidates(compact):
    p = compact
    await connect_ui(p)
    await choose(p, 'primary_time_zone', 'Europe/Madrid')
    await choose(p, 'secondary_time_zone', 'UTC')
    assert state(p, 'primary_time_zone').state == 'Europe/Madrid'
    assert state(p, 'secondary_time_zone').state == 'UTC'
    p.wire.clock_memory(TARGET)[QUERIES[2]] = SECONDARY
    await press(p, 'read_clock_configuration')
    assert state(p, 'secondary_time_zone').state == 'Asia/Tokyo'
    assert False not in p.session._zone_intents
    # Returning registers must not resurrect a previously invalidated intent.
    p.wire.clock_memory(TARGET)[QUERIES[2]] = SECONDARY[:4] + b'\x00' + SECONDARY[5:]
    await press(p, 'read_clock_configuration')
    assert state(p, 'secondary_time_zone').state == 'UTC'
    assert state(p, 'secondary_time_zone').attributes['profile_source'] == 'observed_compatible_configuration'
    assert False not in p.session._zone_intents
    await p.session.close_interactive()


async def test_three_selects_preserve_saved_revision6_and_unrelated_observations(compact):
    p = compact
    for n in range(6):
        p.session.stage_alarm_time(2, time(9, 20+n))
    await p.session.save_alarm_draft()
    assert p.session.alarm_draft.revision == 6
    saved = p.session.draft_storage.path.read_bytes()
    from custom_components.casio_abl100.alarms import parse_alarms
    from tests.ha.test_native_alarm_editing_runtime import FIRST, REST
    p.session.alarm_snapshot = parse_alarms(FIRST, REST)
    p.session.alarm_last_sync = datetime(2026, 1, 15, 12, tzinfo=timezone.utc)
    p.session.alarms_fresh = False
    await connect_ui(p)
    fields = ('alarm_snapshot', 'alarm_last_sync', 'alarms_fresh', 'snapshot', 'last_sync',
              'basic_settings_snapshot', 'auto_time_snapshot', 'auto_time_last_sync',
              'timer_snapshot', 'timer_last_sync')
    # Clock settings may alter basic only; all original unrelated data is exact.
    fields = tuple(key for key in fields if hasattr(p.session, key) and key != 'basic_settings_snapshot')
    before = {key: getattr(p.session, key) for key in fields}
    await choose(p, 'primary_time_zone', 'Europe/Madrid')
    await choose(p, 'secondary_time_zone', 'UTC')
    await choose(p, 'time_format_setting', '24h')
    assert before == {key: getattr(p.session, key) for key in fields}
    assert p.session.alarm_draft.revision == 6
    assert saved == p.session.draft_storage.path.read_bytes()
    assert not p.wire.sets
    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    p.session = p.watch.runtime_data
    assert p.session.alarm_draft.revision == 6 and saved == p.session.draft_storage.path.read_bytes()
    assert state(p, 'primary_time_zone').state == 'Europe/Paris'
    assert state(p, 'secondary_time_zone').state == 'UTC'
    assert state(p, 'time_format_setting').state == '24h'
    assert state(p, 'time_format_setting').attributes['fresh'] is False


async def test_compact_two_entries_select_target_and_wrong_owner_refusal(compact):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.casio_abl100 import DOMAIN
    from tests.ha.test_native_alarm_runtime import SOURCE
    from types import SimpleNamespace
    p = compact
    other = MockConfigEntry(domain=DOMAIN, title='Other', unique_id='AA:BB:CC:DD:EE:01',
                            data={'address': 'AA:BB:CC:DD:EE:01'})
    other.add_to_hass(p.hass)
    with patch('custom_components.casio_abl100.bluetooth.async_ble_device_from_address',
            side_effect=lambda h, address, **kw: SimpleNamespace(address=address, name='ABL-100WE', details={'source': SOURCE})):
        assert await p.hass.config_entries.async_setup(other.entry_id)
        await p.hass.async_block_till_done()
        assert len(entities(p, other)) == len(entities(p)) == 48 + len(AUTO_TIME_KEYS)
        await connect_ui(p)
        controller = p.session.interactive_session
        other.runtime_data.interactive_session = controller
        entity = entities(p, other)['secondary_time_zone']
        try:
            with pytest.raises(HomeAssistantError):
                await p.hass.services.async_call('select', 'select_option',
                    {'entity_id': entity.entity_id, 'option': 'UTC'}, blocking=True)
            assert not p.wire.clock_sets
        finally:
            other.runtime_data.interactive_session = None
        await choose(p, 'secondary_time_zone', 'UTC')
        await p.session.close_interactive()
        task = asyncio.create_task(press(p, 'connect_interactive', other))
        for _ in range(1000):
            if task.done():
                break
            p.wire.raw(int(other.data['address'].replace(':', ''), 16))
            await asyncio.sleep(0)
        await task
        await p.hass.services.async_call('select', 'select_option',
            {'entity_id': entity.entity_id, 'option': 'UTC'}, blocking=True)
        assert [x.address for x in p.wire.clock_sets] == [TARGET, int(other.data['address'].replace(':', ''), 16)]
        assert state(p, 'secondary_time_zone').state == 'UTC'
        assert p.hass.states.get(entity.entity_id).state == 'UTC'
        await other.runtime_data.close_interactive()
        assert await p.hass.config_entries.async_unload(other.entry_id)
