"""Native clock services, retained owner and real checked disk boundary."""
import asyncio
from datetime import datetime, time, timezone
from unittest.mock import patch
import pytest
from homeassistant.exceptions import HomeAssistantError
from tests.ha.test_native_alarm_runtime import native, TARGET
from tests.ha.test_native_alarm_editing_runtime import spin_until
from tests.ha.test_native_interactive_ui_runtime import entities, press, connect_ui
from tests.ha.test_unified_sync_runtime import assert_clean
from tests.ha.test_clock_control_support import (ClockWire, CLOCK_KEYS, QUERIES, DST, HOME,
    SECONDARY, set_native, attrs)

MANUAL = datetime(2026, 1, 15, 12, 34, 56, 500000, tzinfo=timezone.utc)


@pytest.fixture
async def clock(native):
    native.wire = native.api.wire = ClockWire()
    yield native


async def stage(p, secondary=False):
    assert CLOCK_KEYS <= entities(p).keys(), 'Missing native clock controls'
    await set_native(p, 'primary_time_zone_draft', 'select_option', 'option', 'Europe/Madrid')
    if secondary:
        await set_native(p, 'secondary_standard_offset_draft', 'set_value', 'value', 120.0)
    else:
        await set_native(p, 'primary_time_draft', 'set_value', 'datetime', MANUAL.isoformat())


async def test_native45_manual_preservation_alarm_draft_and_getonly(clock):
    p = clock
    assert len(entities(p)) == 37 + len(CLOCK_KEYS), 'Expected old45 union exact compact3'
    await stage(p)
    p.session.stage_alarm_time(2, time(9, 27))
    await p.session.save_alarm_draft()
    alarm = p.session.alarm_draft.revision, p.session.draft_storage.path.read_bytes()
    assert not p.wire.calls
    await connect_ui(p)
    await press(p, 'apply_primary_time_draft')
    assert [bytes(x.data) for x in p.wire.clock_sets] == [DST, HOME, SECONDARY,
        bytes.fromhex('09 ea 07 01 0f 0d 22 38 04 80 01')]
    assert [bytes(x.data) for x in p.wire.clock_gets] == list(QUERIES) * 2
    assert all(x.response and x.handle == 61 for x in p.wire.clock_sets)
    assert all(not x.response and x.handle != 61 for x in p.wire.clock_gets)
    assert attrs(p)['config_result'] == 'configuration_verified'
    assert attrs(p)['operation_result'] == 'att_completed'
    assert attrs(p)['submitted_count'] == attrs(p)['att_completed_count'] == 4
    assert attrs(p)['visual_check_pending'] and attrs(p)['time_effect'] == 'att_completed'
    assert p.session.clock_draft.primary_time is None
    assert alarm == (p.session.alarm_draft.revision, p.session.draft_storage.path.read_bytes())
    before = len(p.wire.clock_sets)
    await press(p, 'read_clock_configuration')
    await press(p, 'discard_clock_draft')
    assert len(p.wire.clock_sets) == before and attrs(p)['visual_check_pending']
    await p.session.close_interactive()
    assert_clean(p)


@pytest.mark.parametrize('value,count', [(-60, 0), (120, 1)])
async def test_secondary_noop_or_one_set_never09(clock, value, count):
    p = clock
    await stage(p, True)
    p.session.stage_secondary_offset(value)
    await connect_ui(p)
    await press(p, 'apply_secondary_offset_draft')
    assert len(p.wire.clock_sets) == count
    if count:
        assert bytes(p.wire.clock_sets[0].data) == SECONDARY[:4] + b'\x08' + SECONDARY[5:]
    assert [bytes(x.data) for x in p.wire.clock_gets] == list(QUERIES) * 2
    assert p.wire.clock_memory(TARGET)[QUERIES[0]] == DST
    assert p.wire.clock_memory(TARGET)[QUERIES[1]] == HOME
    await p.session.close_interactive()


@pytest.mark.parametrize('fault', ['profile', 'flags', 'duplicate', 'ff_set', 'set1d', 'set1e00', 'set09', 'malformed', 'opaque', 'mismatch'])
async def test_refusal_prefix_truthful_observations_and_barrier(clock, fault):
    p = clock
    await stage(p)
    if fault == 'profile':
        p.wire.clock_memory(TARGET)[QUERIES[1]] = HOME[:-1] + b'\x01'
    if fault == 'flags':
        p.wire.clock_memory(TARGET)[QUERIES[0]] = DST[:3] + b'\x82' + DST[4:]
    if fault == 'duplicate':
        p.wire.clock_duplicate = True
    if fault == 'ff_set':
        p.wire.clock_noise = b'\xff'
    if fault in ('set1d', 'set1e00', 'set09'):
        p.wire.failure_stage = 'clock' + fault
    if fault == 'malformed':
        p.wire.clock_mutate = lambda q, raw: raw[:-1]
    if fault == 'opaque':
        p.wire.clock_mutate = lambda q, raw: raw[:2] + b'\x01' + raw[3:] if q == QUERIES[1] else raw
    if fault == 'mismatch':
        p.wire.clock_mutate = lambda q, raw: raw[:3] + b'\x03' + raw[4:] if q == QUERIES[0] else raw
    await connect_ui(p)
    with pytest.raises(HomeAssistantError):
        await press(p, 'apply_primary_time_draft')
    expected = {'profile': 0, 'flags': 0, 'duplicate': 0, 'ff_set': 1, 'set1d': 0, 'set1e00': 1, 'set09': 3}.get(fault, 4)
    assert len(p.wire.clock_sets) == expected
    assert p.session.clock_draft.primary_time == MANUAL
    if fault in ('malformed', 'opaque', 'mismatch'):
        assert attrs(p)['att_completed_count'] == 4
        assert attrs(p)['time_effect'] == 'att_completed'
        assert p.session.zone_snapshot is not None
        assert attrs(p)['config_result'] != 'configuration_verified'
    if fault in ('ff_set', 'set1d', 'set1e00', 'set09', 'malformed', 'opaque', 'mismatch'):
        assert p.session.clock_safety.blocked
    if p.session.interactive_session.active:
        await p.session.close_interactive()


async def test_sync_uses_fresh_t1_and_withholds_at_dst_boundary(clock):
    p = clock
    await stage(p)
    await connect_ui(p)
    with patch('custom_components.casio_abl100.native_clock_edit.utcnow', side_effect=[MANUAL, MANUAL.replace(second=59)]):
        await press(p, 'sync_primary_time')
    assert bytes(p.wire.clock_sets[-1].data)[7] == 59
    assert len(p.wire.clock_sets) == 4
    p.wire.clock_sets.clear()
    before = datetime(2026, 10, 25, 0, 59, tzinfo=timezone.utc)
    after = datetime(2026, 10, 25, 1, 1, tzinfo=timezone.utc)
    with patch('custom_components.casio_abl100.native_clock_edit.utcnow', side_effect=[before, after]):
        with pytest.raises(HomeAssistantError):
            await press(p, 'sync_primary_time')
    assert len(p.wire.clock_sets) == 3
    assert not any(x.data[0] == 9 for x in p.wire.clock_sets)
    assert p.session.clock_safety.blocked


async def test_cancel09_reload_getonly_retains_time_unknown(clock):
    p = clock
    await stage(p)
    await connect_ui(p)
    p.wire.hold_clock = 'clockset09'
    task = asyncio.create_task(press(p, 'apply_primary_time_draft'))
    await spin_until(lambda: p.wire.entered.is_set() or task.done())
    assert p.wire.entered.is_set()
    await asyncio.sleep(0)
    assert attrs(p)['submitted_count'] == 4 and attrs(p)['att_completed_count'] == 3
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    p.wire.release_clock()
    assert attrs(p)['time_effect'] == 'time_effect_unknown'
    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    p.session = p.watch.runtime_data
    assert p.session.clock_safety.blocked
    assert p.session.clock_draft.primary_time is None
    await stage(p)
    await connect_ui(p)
    with pytest.raises(HomeAssistantError):
        await press(p, 'apply_primary_time_draft')
    assert len(p.wire.clock_sets) == 4
    await press(p, 'read_clock_configuration')
    assert not p.session.clock_safety.blocked
    assert attrs(p)['time_effect'] == 'time_effect_unknown' and attrs(p)['visual_check_pending']
    await p.session.close_interactive()


@pytest.mark.parametrize('phase', ['pending', 'clear'])
async def test_checked_atomic_replace_failure_sends_no_further_set(clock, phase):
    import os
    p = clock
    await stage(p)
    await connect_ui(p)
    original = os.replace
    count = 0
    def replace(src, dst):
        nonlocal count
        if 'clock_safety' in str(dst):
            count += 1
            if count == (1 if phase == 'pending' else 4):
                raise OSError('SYNTHETIC_PRIVATE_FAULT')
        return original(src, dst)
    with patch('custom_components.casio_abl100.alarm_write_safety.os.replace', side_effect=replace):
        with pytest.raises(HomeAssistantError):
            await press(p, 'apply_primary_time_draft')
    assert len(p.wire.clock_sets) == (0 if phase == 'pending' else 4)
    assert p.session.clock_safety.blocked
    assert p.session.clock_draft.primary_time == MANUAL
    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    p.session = p.watch.runtime_data
    if phase == 'clear':
        assert p.session.clock_safety.blocked


async def test_core_types_and_disconnected_native_refusals(clock):
    p = clock
    await stage(p)
    for value in (True, 1.5, 900, -721):
        with pytest.raises((ValueError, HomeAssistantError)):
            p.session.stage_secondary_offset(value)
    for value in (datetime(2026, 1, 1), '2026-01-01'):
        with pytest.raises((ValueError, HomeAssistantError)):
            p.session.stage_primary_time(value)
    with pytest.raises(HomeAssistantError):
        await press(p, 'apply_primary_time_draft')
    assert not p.wire.calls


async def test_actual_metadata_contains_historical_unknown(clock):
    p = clock
    await stage(p)
    assert attrs(p)['historical_time_unknown'] is False


@pytest.mark.parametrize('stage_name', ['clockset1d', 'clockset1e00', 'clockset1e01'])
async def test_cancel_each_configuration_boundary_prefix(clock, stage_name):
    p = clock
    await stage(p)
    await connect_ui(p)
    p.wire.hold_clock = stage_name
    task = asyncio.create_task(press(p, 'apply_primary_time_draft'))
    await spin_until(lambda: p.wire.entered.is_set() or task.done())
    assert p.wire.entered.is_set()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    p.wire.release_clock()
    assert len(p.wire.clock_sets) == {'clockset1d': 1, 'clockset1e00': 2, 'clockset1e01': 3}[stage_name]
    assert not any(x.data[0] == 9 for x in p.wire.clock_sets)
    assert p.session.clock_safety.blocked
    assert_clean(p)


async def test_lazy_write_and_malformed_journal_fail_closed(clock):
    import json
    p = clock
    await stage(p)
    p.wire.write_supported = False
    await connect_ui(p)
    with pytest.raises(HomeAssistantError):
        await press(p, 'apply_primary_time_draft')
    assert not p.wire.clock_sets
    path = p.session.clock_safety.path
    await p.hass.async_add_executor_job(path.write_text, json.dumps({'version': 1, 'binding': 'wrong'}))
    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    p.session = p.watch.runtime_data
    assert p.session.clock_safety.blocked
    await stage(p)
    await connect_ui(p)
    with pytest.raises(HomeAssistantError):
        await press(p, 'read_clock_configuration')
    assert p.session.clock_safety.blocked and not p.wire.clock_sets


async def test_two_entries_one_wire_separate_targets_and_lifecycle_zero_set(clock):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.casio_abl100 import DOMAIN
    from tests.ha.test_unified_sync_runtime import drive
    from tests.ha.test_native_alarm_runtime import SOURCE
    from types import SimpleNamespace
    p = clock
    other = MockConfigEntry(domain=DOMAIN, title='Other', unique_id='AA:BB:CC:DD:EE:01',
        data={'address': 'AA:BB:CC:DD:EE:01'})
    other.add_to_hass(p.hass)
    with patch('custom_components.casio_abl100.bluetooth.async_ble_device_from_address',
            side_effect=lambda h, address, **kw: SimpleNamespace(address=address, name='ABL-100WE', details={'source': SOURCE})):
        assert await p.hass.config_entries.async_setup(other.entry_id)
        await p.hass.async_block_till_done()
        other.runtime_data.stage_secondary_offset(120)
        await stage(p)
        assert not p.wire.clock_sets
        await connect_ui(p)
        await press(p, 'apply_primary_time_draft')
        await p.session.close_interactive()
        task = asyncio.create_task(press(p, 'connect_interactive', other))
        for _ in range(1000):
            if task.done():
                break
            p.wire.raw(int(other.data['address'].replace(':',''),16))
            await asyncio.sleep(0)
        await task
        await press(p, 'apply_secondary_offset_draft', other)
        assert all(x.address == TARGET for x in p.wire.clock_sets[:4])
        assert p.wire.clock_sets[-1].address != TARGET
        assert p.wire.clock_memory(TARGET)[QUERIES[2]] == SECONDARY
        assert len(entities(p, other)) == 37 + len(CLOCK_KEYS)
        other_session = other.runtime_data
        assert await p.hass.config_entries.async_unload(other.entry_id)
        assert not other_session.tasks and not other_session.listeners


async def test_cold_setup_from_pending_bytes_has_no_connection_authority(hass, enable_custom_integrations):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.casio_abl100 import DOMAIN
    from custom_components.casio_abl100.clock_write_safety import ClockWriteSafety
    from custom_components.casio_abl100.alarm_write_safety import _atomic_write
    from tests.ha.test_native_alarm_runtime import ADDRESS
    watch = MockConfigEntry(domain=DOMAIN, title='Casio ABL-100WE',
        unique_id=ADDRESS, data={'address': ADDRESS})
    safety = ClockWriteSafety(hass, watch)
    safety.time_effect = 'time_effect_unknown'
    safety.visual_pending = safety.historical_time_unknown = True
    await hass.async_add_executor_job(_atomic_write, safety.path, safety._record(True))
    watch.add_to_hass(hass)
    with patch('custom_components.casio_abl100.establish_connection') as wire:
        assert await hass.config_entries.async_setup(watch.entry_id)
        await hass.async_block_till_done()
        session = watch.runtime_data
        assert session.clock_safety.blocked
        session.stage_secondary_offset(120)
        with pytest.raises(HomeAssistantError):
            await session.apply_secondary_offset_draft()
        session.discard_clock_draft()
        assert session.clock_safety.blocked and session.clock_safety.historical_time_unknown
        assert wire.call_count == 0
        assert await hass.config_entries.async_unload(watch.entry_id)


@pytest.mark.parametrize('kind', ['file', 'directory'])
@pytest.mark.parametrize('phase', ['pending', 'clear'])
async def test_real_fsync_failure_barrier(clock, kind, phase):
    import os
    import stat
    p = clock
    await stage(p)
    await connect_ui(p)
    original = os.fsync
    failed = False
    def fsync(fd):
        nonlocal failed
        eligible = not p.wire.clock_sets if phase == 'pending' else len(p.wire.clock_gets) == 6
        directory = stat.S_ISDIR(os.fstat(fd).st_mode)
        if eligible and not failed and directory == (kind == 'directory'):
            failed = True
            raise OSError('SYNTHETIC_FSYNC_FAILURE')
        return original(fd)
    with patch('custom_components.casio_abl100.alarm_write_safety.os.fsync', side_effect=fsync):
        with pytest.raises(HomeAssistantError):
            await press(p, 'apply_primary_time_draft')
    assert failed and p.session.clock_safety.blocked
    assert len(p.wire.clock_sets) == (0 if phase == 'pending' else 4)
    assert p.session.clock_draft.primary_time == MANUAL
