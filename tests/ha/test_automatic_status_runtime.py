"""Exercise live HA state and generated Lovelace, with Bluetooth simulated."""
import asyncio
from datetime import date, datetime, timedelta
import json
from unittest.mock import patch

import pytest
from aioesphomeapi.api_pb2 import BluetoothDeviceConnectionResponse
from bluetooth_data_tools import monotonic_time_coarse
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template

from tests.dashboard.test_generator import generator
from tests.ha.test_auto_observer_recovery_runtime import tick
from tests.ha.test_auto_retained_runtime import clock, first_connect_replies
from tests.ha.test_auto_unified_admission_runtime import producer  # noqa: F401
from tests.ha.test_auto_unified_runtime import select_mode
from tests.ha.test_native_alarm_runtime import native, spin_until  # noqa: F401
from tests.ha.test_unified_sync_runtime import unified  # noqa: F401

pytestmark = pytest.mark.asyncio


def registry(p):
    return [dict(config_entry_id=e.config_entry_id, platform=e.platform, unique_id=e.unique_id,
                 entity_id=e.entity_id, disabled_by=e.disabled_by)
            for e in er.async_get(p.hass).entities.values() if e.config_entry_id == p.watch.entry_id]


def link(p):
    entity_id = next(e['entity_id'] for e in registry(p)
                     if e['unique_id'].endswith('_interactive_connected'))
    return p.hass.states.get(entity_id)


def header(p, language='es'):
    cards = generator().build_dashboard(registry(p), p.watch.entry_id, language)['views'][0]['cards']
    return Template(cards[0]['cards'][0]['content'], p.hass).async_render()


@pytest.mark.parametrize('option,mode,healthy', [
    (None, 'off', 'disabled'),
    ('auto_read_steps', 'steps', 'listening'),
    ('auto_read_all', 'all', 'listening'),
    ('auto_connect_retained', 'retained', 'listening'),
    ('observe_windows', 'observe', 'passive'),
])
async def test_modes_publish_real_status_and_render(producer, option, mode, healthy):
    p = producer
    p.runtime.available = False
    try:
        p.hass.config_entries.async_update_entry(p.watch, options={option: True} if option else {})
        await p.hass.async_block_till_done()
        p.session = p.watch.runtime_data
        state = link(p)
        assert state.attributes.get('automatic_mode') == mode
        assert state.attributes.get('automatic_status') == (
            'proxy_unavailable' if mode in ('all', 'retained', 'observe') else healthy)
        assert state.attributes['last_automatic_attempt'] is None
        if mode in ('all', 'retained', 'observe'):
            assert 'Proxy Bluetooth no disponible' in header(p)
            assert 'Bluetooth proxy unavailable' in header(p, 'en')
            assert 'CNCT' not in header(p)
        p.runtime.available = True
        await tick(p, 5)
        assert link(p).attributes['automatic_status'] == healthy
        assert not p.wire.calls
        assert {'disabled': 'Conexión automática desactivada', 'listening': 'Escuchando al reloj',
                'passive': 'Captura pasiva'}[healthy] in header(p)
        if mode == 'steps':
            assert '**Escuchando al reloj** · Solo pasos' in header(p)
        if mode == 'all':
            assert '**Escuchando al reloj** · Todos los datos' in header(p)
        if mode == 'observe':
            p.wire.raw()
            await p.hass.async_block_till_done()
            assert link(p).attributes['last_automatic_attempt'] is None and not p.wire.calls
    finally:
        p.runtime.available = True


async def test_proxy_callback_withdraws_status_and_recovers_without_a_packet(producer):
    p = producer
    await select_mode(p)
    assert link(p).attributes.get('automatic_status') == 'listening'
    p.runtime.available = False
    try:
        for disconnect in tuple(p.runtime.disconnect_callbacks):
            disconnect()
        await p.hass.async_block_till_done()
        assert link(p).attributes['automatic_status'] == 'proxy_unavailable'
    finally:
        p.runtime.available = True
    await tick(p, 5)
    assert link(p).attributes['automatic_status'] == 'listening' and not p.wire.calls


async def test_faulted_observer_does_not_claim_to_be_listening(producer):
    p = producer
    await select_mode(p)
    assert link(p).attributes.get('automatic_status') == 'listening'
    with patch('custom_components.casio_abl100.auto_read.monotonic_time_coarse', return_value=float('nan')):
        p.wire.raw()
    await p.hass.async_block_till_done()
    assert link(p).attributes['automatic_status'] == 'observer_unavailable'
    assert 'Escucha automática no disponible' in header(p)
    assert not p.wire.calls


@pytest.mark.parametrize('mode', ['all', 'retained'])
@pytest.mark.parametrize('failure,result,stage,status', [
    ('connect', 'failed', 'connect', 133),
    ('link', 'partial', 'steps', 8),
    ('basic', 'partial', 'basic_settings', None),
    ('cleanup', 'failed', 'cleanup', None),
    (None, 'success', None, None),
])
async def test_only_actual_automatic_attempts_publish_terminal_receipts(producer, mode, failure, result, stage, status):
    p = producer
    reader = await select_mode(p, mode)
    if failure == 'connect':
        first_connect_replies(p, (133,))
    elif failure == 'link':
        def drop_link(wire_stage, request):
            if wire_stage == 'step':
                p.wire.emit(BluetoothDeviceConnectionResponse(
                    address=request.address, connected=False, error=8))
        p.wire.after = drop_link
        if mode == 'retained':
            stage = 'link'
    elif failure == 'basic':
        p.wire.failure_stage = 'get13'
    elif failure == 'cleanup':
        p.wire.failure_stage = 'disconnect'
    now = max(monotonic_time_coarse(), (reader._last_seen or 0) + 31)
    with clock(now):
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    await p.hass.async_block_till_done()
    assert sum(p.wire.stage(c) == 'connect' for c in p.wire.calls) == 1
    attempt = link(p).attributes.get('last_automatic_attempt')
    assert attempt is not None, 'A real automatic attempt must publish its own terminal result'
    assert set(attempt) == {'at', 'result', 'stage', 'native_status'}
    assert {k: attempt[k] for k in ('result', 'stage', 'native_status')} == dict(
        result=result, stage=stage, native_status=status)
    assert datetime.fromisoformat(attempt['at']).utcoffset() == timedelta(0)
    assert 'PRIVATE_WIRE_FAULT' not in json.dumps(dict(attempt))
    assert 'Último intento automático:' in header(p)
    assert {'failed': 'Fallido', 'partial': 'Parcial', 'success': 'Completado'}[result] in header(p)
    # A busy automatic window and subsequent duplicate packets cannot replace the receipt.
    async with p.session.lock:
        with clock(now + 31):
            for _ in range(4):
                p.wire.raw()
        await p.hass.async_block_till_done()
    assert link(p).attributes['last_automatic_attempt'] == attempt
    assert sum(p.wire.stage(c) == 'connect' for c in p.wire.calls) == 1


async def test_manual_reads_never_appear_as_automatic_attempts(producer):
    p = producer
    await select_mode(p)
    task = asyncio.create_task(p.session.read_all())
    await spin_until(lambda: p.session.sync_phase == 'waiting')
    p.wire.raw()
    await task
    await p.hass.async_block_till_done()
    assert p.session.sync_result == 'success'
    assert 'last_automatic_attempt' in link(p).attributes
    assert link(p).attributes['last_automatic_attempt'] is None
    assert 'Último intento automático:' not in header(p)


async def test_history_is_bounded_and_keeps_each_attempt_once(producer):
    p = producer
    reader = await select_mode(p)
    from custom_components.casio_abl100.diagnostics import async_get_config_entry_diagnostics
    diagnostics = await async_get_config_entry_diagnostics(p.hass, p.watch)
    assert diagnostics.get('automatic_attempts') == []
    now = max(monotonic_time_coarse(), (reader._last_seen or 0) + 31)
    for i in range(10):
        p.wire.failure_stage = 'get13' if i < 9 else None
        with clock(now + i * 31):
            for _ in range(3):
                p.wire.raw()
            await spin_until(lambda: reader._task is None)
    await p.hass.async_block_till_done()
    diagnostics = await async_get_config_entry_diagnostics(p.hass, p.watch)
    history = diagnostics['automatic_attempts']
    assert [row['result'] for row in history] == ['partial'] * 7 + ['success']
    assert history[-1] == dict(link(p).attributes['last_automatic_attempt'])
    assert all(a['at'] <= b['at'] for a, b in zip(history, history[1:]))
    assert sum(p.wire.stage(c) == 'connect' for c in p.wire.calls) == 10
    assert 'PRIVATE_WIRE_FAULT' not in json.dumps(history)
    calls_before_reload = tuple(p.wire.calls)
    await select_mode(p, 'off')
    p.session = p.watch.runtime_data
    assert p.session.auto_reader is None
    assert (await async_get_config_entry_diagnostics(p.hass, p.watch))['automatic_attempts'] == history
    assert link(p).attributes['last_automatic_attempt'] == history[-1]
    assert 'Conexión automática desactivada' in header(p) and 'Completado' in header(p)
    await select_mode(p, 'retained')
    assert (await async_get_config_entry_diagnostics(p.hass, p.watch))['automatic_attempts'] == history
    assert tuple(p.wire.calls) == calls_before_reload


@pytest.mark.parametrize('fails', [False, True])
async def test_steps_mode_has_its_own_receipt(hass, enable_custom_integrations, enable_bluetooth, fails):
    from types import SimpleNamespace
    from habluetooth import get_manager
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from tests.ha.test_auto_runtime import ADDRESS, advertisement
    from tests.protocol.test_transport import FakeClient

    entry = MockConfigEntry(domain='casio_abl100', title='Casio ABL-100WE',
                            data={'address': ADDRESS}, unique_id=ADDRESS,
                            options={'auto_read_steps': True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    p = SimpleNamespace(hass=hass, watch=entry, session=entry.runtime_data)
    reader = p.session.auto_reader
    client = FakeClient()
    now = max(monotonic_time_coarse(), (reader._last_seen or 0) + 31)
    with clock(now), patch('custom_components.casio_abl100.dt_util.now', return_value=datetime(2026, 8, 1)), patch(
        'custom_components.casio_abl100.establish_connection',
        return_value=client, side_effect=RuntimeError('PRIVATE_STEPS_CANARY') if fails else None,
    ) as connect:
        get_manager().scanner_adv_received(advertisement(now))
        await spin_until(lambda: reader._task is None)
        assert connect.call_count == 1
        if not fails:
            assert p.session.record.record_date == date(2026, 8, 1) and client.disconnected
    await p.hass.async_block_till_done()
    attempt = link(p).attributes.get('last_automatic_attempt')
    assert attempt is not None
    assert attempt['result'] == ('failed' if fails else 'success')
    assert attempt['stage'] == ('read' if fails else None)
    assert attempt['native_status'] is None
