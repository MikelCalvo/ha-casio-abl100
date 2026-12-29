"""Automatic retained source tests: real HA/native API, synthetic wire only."""
import asyncio
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from aioesphomeapi.api_pb2 import (
    BluetoothDeviceConnectionResponse, BluetoothGATTErrorResponse,
    BluetoothGATTWriteRequest, BluetoothLERawAdvertisementsResponse,
)
from bluetooth_data_tools import monotonic_time_coarse
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.casio_abl100 import DOMAIN
from custom_components.casio_abl100.auto_read import AutoStepReader
from tests.ha.test_native_alarm_runtime import native, spin_until, TARGET, SOURCE
from tests.ha.test_unified_sync_runtime import unified, QUERIES, GROUPS
from tests.ha.test_auto_unified_admission_runtime import producer, ProducerWire, admission


@contextmanager
def clock(now):
    with patch('custom_components.casio_abl100.auto_read.monotonic_time_coarse', return_value=now), patch(
        'custom_components.casio_abl100.native_sync.monotonic_time_coarse', return_value=now):
        yield


def connects(p):
    return [x for x in p.wire.calls if p.wire.stage(x) == 'connect']


def queries(p):
    return [bytes(x.data) for x in p.wire.calls if isinstance(x, BluetoothGATTWriteRequest)]


async def enable(p):
    form = await p.hass.config_entries.options.async_init(p.watch.entry_id)
    result = await p.hass.config_entries.options.async_configure(form['flow_id'], {
        'auto_read_steps': False, 'auto_read_all': False, 'auto_connect_retained': True,
        'observe_windows': False})
    assert result['type'] is FlowResultType.CREATE_ENTRY
    await p.hass.async_block_till_done()
    p.session = p.watch.runtime_data
    reader = p.session.auto_reader
    assert reader is not None and reader.mode == 'retained'
    return reader


async def initial(p, reader):
    p.wire.raw()
    await spin_until(lambda: reader._task is None)
    c = p.session.interactive_session
    assert c is not None and c.root.done() and c.close_reason == 'completed'
    assert c.operation_result == c.cleanup_result == 'success'
    return c


async def explicit_read(p):
    await p.session.connect_interactive(admission=admission(p), retain_until_disconnect=True)
    await p.session.read_interactive()
    c = p.session.interactive_session
    assert c.usable and c.operation_result == 'success'
    return c


async def test_retained_mode_dispatches_one_connect_and_initial_full_read(producer):
    """Direct real observer isolates dispatch semantics from option API absence."""
    p = producer
    reader = AutoStepReader(p.hass, p.watch, p.session, mode='retained')
    p.session.auto_reader = reader
    reader.start()
    try:
        p.wire.raw(address_type=0)
        await spin_until(lambda: reader._task is None or p.session.step_phase == 'waiting')
        assert len(connects(p)) == 1, 'Retained RAW must connect immediately without a second packet'
        assert connects(p)[0].address_type == 0
        assert queries(p) == list(QUERIES)
        c = p.session.interactive_session
        assert c.group_results == dict.fromkeys(GROUPS, 'success') and not c.usable
        assert c.root.done() and not p.session.tasks and not p.session.lock.locked()
        assert sum(p.wire.stage(x) == 'disconnect' for x in p.wire.calls) == 1
    finally:
        await p.session.close_interactive()
        await reader.stop()


async def test_automatic_cycle_never_repeats_start_after_30_seconds(producer, monkeypatch):
    p = producer
    reader = await enable(p)
    send = p.wire.send_message
    rejected_starts = []

    def reject_second_start(request):
        if (isinstance(request, BluetoothGATTWriteRequest) and request.data == QUERIES[2]
                and QUERIES[2] in queries(p)):
            p.wire.calls.append(request)
            rejected_starts.append(request.handle)
            p.wire.emit(BluetoothGATTErrorResponse(
                address=request.address, handle=request.handle, error=129))
            return
        return send(request)

    monkeypatch.setattr(p.wire, 'send_message', reject_second_start)
    now = monotonic_time_coarse()
    with clock(now):
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    c = p.session.interactive_session
    assert queries(p) == list(QUERIES) and c.group_results == dict.fromkeys(GROUPS, 'success')
    step_value, step_time = p.session.record, p.session.last_sync
    assert step_value.steps == 1485 and step_value.daily_history and p.session.fresh

    loop = asyncio.get_running_loop()
    real_time = loop.time
    with monkeypatch.context() as elapsed:
        elapsed.setattr(loop, 'time', lambda: real_time() + 31)
        await spin_until(lambda: c.root.done())
    assert queries(p).count(QUERIES[2]) == 1, (
        f'Retained refresh repeated START; GATT129 injected at {rejected_starts}')
    assert queries(p) == list(QUERIES)  # No END or SET either.
    assert len(connects(p)) == 1
    assert c.close_reason == 'completed' and c.cleanup_result == 'success'
    assert c.operation_result == 'success' and c.group_results == dict.fromkeys(GROUPS, 'success')
    outcome = c.operation_complete.result()
    assert (outcome.result, outcome.close_reason, outcome.cleanup_result) == ('success', 'completed', 'success')
    assert c.root.done() and not p.session.tasks and not p.session.lock.locked()
    assert not p.api._notify_callbacks and c.maintenance_handle is None
    assert p.session.record is step_value and p.session.last_sync == step_time and p.session.fresh
    await p.hass.async_block_till_done()
    state = p.hass.states.get('sensor.casio_abl_100we_steps_today')
    assert state.state == '1485' and state.attributes['fresh'] is True
    assert p.session.observations.step_archive
    assert p.session.observations._groups.keys() == {*GROUPS, 'step_archive', 'automatic_attempts'}
    assert [row['result'] for row in p.session.observations.attempt_history()] == ['success']


@pytest.mark.parametrize('cleanup_failed', [False, True])
async def test_automatic_cycle_waits_for_cleanup_and_consumes_raw_during_close(producer, cleanup_failed):
    p = producer
    reader = await enable(p)
    p.wire.hold_at = 'disconnect'
    if cleanup_failed:
        p.wire.failure_stage = 'disconnect'
    now = monotonic_time_coarse()
    try:
        with clock(now):
            p.wire.raw()
            await spin_until(lambda: p.wire.entered.is_set() or reader._task is None)
        c = p.session.interactive_session
        assert queries(p) == list(QUERIES)
        assert p.wire.entered.is_set(), 'Automatic read never entered DISCONNECT'
        assert c.close_reason == 'completed' and c.phase == 'closing'
        assert reader.latest_attempt is None
        assert not c.operation_complete.done() and reader._task is not None
        assert not c.root.done() and c.root in p.session.tasks and p.session.lock.locked()
        with clock(now + 31):  # Fresh even after a quiet gap, but this owner is closing.
            p.wire.raw()
            assert len(connects(p)) == 1
            p.wire.release.set()
            await spin_until(lambda: reader._task is None)
        with clock(now + 32):
            p.wire.raw()
            await spin_until(lambda: reader._task is None)
        assert len(connects(p)) == 1 and queries(p) == list(QUERIES)
        assert sum(p.wire.stage(x) == 'disconnect' for x in p.wire.calls) == 1
        assert c.root.done() and not p.session.tasks and not p.session.lock.locked()
        assert c.operation_result == 'success' and p.session.fresh and p.session.record.daily_history
        assert c.group_results == dict.fromkeys(GROUPS, 'success')
        expected = 'failed' if cleanup_failed else 'success'
        assert c.cleanup_result == expected and c.closed.result().result == expected
        assert c.operation_complete.result().cleanup_result == expected
        attempt = reader.latest_attempt
        assert attempt is not None and attempt['result'] == expected
        assert not p.api._notify_callbacks and c.maintenance_handle is None
        assert reader._retained_retry is None
    finally:
        p.wire.release.set()
        await reader.stop()


async def test_automatic_cycle_closes_without_reconciling_pending_get11(producer):
    p = producer
    reader = await enable(p)
    safety = p.session.clock_safety
    await safety.pending(lambda: None, auto_time=True)
    retained_journal = safety.path.read_bytes()
    before = p.session.auto_time_snapshot, p.session.auto_time_last_sync
    p.wire.raw()
    await spin_until(lambda: reader._task is None)
    c = p.session.interactive_session
    assert queries(p) == list(QUERIES)
    assert c.group_results == {**dict.fromkeys(GROUPS, 'success'), 'auto_time': 'withheld'}
    assert c.root.done() and c.close_reason == 'completed' and c.cleanup_result == 'success'
    assert c.operation_complete.result().result == 'success'
    assert safety.blocked and safety.auto_time_pending and safety.path.read_bytes() == retained_journal
    assert safety.auto_time_release is None and not p.session.auto_time_fresh
    assert (p.session.auto_time_snapshot, p.session.auto_time_last_sync) == before
    assert 'auto_time' not in p.session.observations._groups
    assert p.session.clock_draft.submitted_count == 0


async def test_manual_refresh_wins_handoff_without_automatic_second_cycle(producer):
    p = producer
    reader = await enable(p)
    original = p.session.connect_interactive
    ready, resume = asyncio.Event(), asyncio.Event()

    async def hold_observer_handoff(**kwargs):
        await original(**kwargs)
        ready.set()
        await resume.wait()

    try:
        with patch.object(p.session, 'connect_interactive', new=hold_observer_handoff):
            p.wire.raw()
            await asyncio.wait_for(ready.wait(), 2)
            c = p.session.interactive_session
            assert not queries(p)
            await p.session.read_interactive()
            assert c.usable and queries(p) == list(QUERIES)
            resume.set()
            await spin_until(lambda: reader._task is None)
            assert c.usable and c.operation_result == 'success'
            assert len(connects(p)) == 1 and queries(p) == list(QUERIES)
            assert reader.latest_attempt is None, 'Manual handoff is not an automatic read'
            await p.session.read_interactive()
            assert c.usable and queries(p) == list(QUERIES) * 2
    finally:
        resume.set()
        await reader.stop()


async def test_options_select_retained_without_cached_work(producer):
    from tests.ha.test_auto_runtime import advertisement
    from bluetooth_data_tools import monotonic_time_coarse
    from habluetooth import get_manager
    p = producer
    get_manager().scanner_adv_received(advertisement(monotonic_time_coarse()))
    p.wire.raw()
    reader = await enable(p)
    assert not p.wire.calls and reader._task is None
    p.wire.raw()
    await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == 0  # Setup's cached burst is already consumed.


@pytest.mark.parametrize('options', [
    {'auto_connect_retained': True, 'auto_read_steps': True},
    {'auto_connect_retained': True, 'auto_read_all': True},
    {'auto_connect_retained': 1}, {'auto_connect_retained': None}])
async def test_invalid_retained_setup_fails_before_platforms(hass, enable_custom_integrations, options):
    entry = MockConfigEntry(domain=DOMAIN, data={'address': 'AA:BB:CC:DD:EE:FF'},
                            unique_id='AA:BB:CC:DD:EE:FF', options=options)
    entry.add_to_hass(hass)
    with patch.object(hass.config_entries, 'async_forward_entry_setups') as forward:
        assert not await hass.config_entries.async_setup(entry.entry_id)
        assert forward.call_count == 0 and entry.runtime_data.closed


@pytest.mark.parametrize('other', ['auto_read_steps', 'auto_read_all', 'observe_windows'])
async def test_retained_options_conflict_preserves_entry(hass, enable_custom_integrations, other):
    entry = MockConfigEntry(domain=DOMAIN, data={'address': 'AA:BB:CC:DD:EE:FF'},
                            options={'keep': [1]})
    entry.add_to_hass(hass)
    form = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(form['flow_id'], {
        'auto_read_steps': False, 'auto_read_all': False, 'auto_connect_retained': True, other: True})
    assert result['type'] is FlowResultType.FORM
    assert result['errors'] == {'base': 'automatic_modes_conflict'} and entry.options == {'keep': [1]}


async def test_admission_api_retains_without_application_read_and_is_single_use(producer):
    p = producer
    ticket = admission(p, address_type=0)
    await p.session.connect_interactive(admission=ticket, retain_until_disconnect=True)
    c = p.session.interactive_session
    assert ticket.consumed and c.usable and not queries(p)
    assert len(connects(p)) == 1 and connects(p)[0].address_type == 0
    await p.session.close_interactive()
    before = len(p.wire.calls)
    with pytest.raises(HomeAssistantError):
        await p.session.connect_interactive(admission=ticket, retain_until_disconnect=True)
    assert len(p.wire.calls) == before and p.session.interactive_session is c


@pytest.mark.parametrize('invalid', ['expired', 'future', 'type', 'target', 'source', 'generation',
    'runtime', 'owner', 'wrong_session', 'unavailable', 'model', 'fake', 'bounded_ticket', 'manual_retained',
    'client', 'proxy', 'callbacks', 'unloaded', 'nan'])
async def test_invalid_retained_permission_precedes_state_mutation_and_io(producer, invalid):
    p = producer
    args = {}
    from bluetooth_data_tools import monotonic_time_coarse
    if invalid == 'expired': args['seen'] = monotonic_time_coarse() - 6
    if invalid == 'future': args['seen'] = monotonic_time_coarse() + 1
    if invalid == 'nan': args['seen'] = float('nan')
    if invalid == 'type': args['address_type'] = 2
    if invalid == 'target': args['target'] = TARGET + 1
    ticket = admission(p, **args)
    owner = p.watch.runtime_data
    if invalid == 'source': p.device.details['source'] = '00:00:00:00:00:00'
    if invalid == 'generation': p.api.wire = ProducerWire()
    if invalid == 'runtime': p.esp.runtime_data = SimpleNamespace()
    if invalid == 'client': p.runtime.client = object()
    if invalid == 'proxy': p.runtime.bluetooth_device = object()
    if invalid == 'callbacks': p.runtime.disconnect_callbacks = set()
    if invalid == 'unloaded': p.watch._async_set_state(p.hass, ConfigEntryState.UNLOAD_IN_PROGRESS, None)
    if invalid == 'owner': p.watch.runtime_data = object()
    if invalid == 'wrong_session': ticket.session = object()
    if invalid == 'unavailable': p.runtime.available = False
    if invalid == 'model': p.device.name = 'OTHER'
    if invalid == 'fake': ticket = object()
    if invalid == 'manual_retained': ticket = None
    p.session.alarms_fresh = True
    try:
        with pytest.raises(HomeAssistantError):
            await p.session.connect_interactive(admission=ticket, retain_until_disconnect=invalid != 'bounded_ticket')
        assert p.session.interactive_session is None and p.session.alarms_fresh
        assert not p.wire.calls and not p.api.wire.calls
    finally:
        p.watch.runtime_data = owner
        p.esp.runtime_data = p.runtime
        p.runtime.client = p.api
        p.runtime.bluetooth_device = p.proxy
        p.watch._async_set_state(p.hass, ConfigEntryState.LOADED, None)
        p.runtime.available = True
        p.api.wire = p.wire


async def test_consumption_rechecks_permission_without_manual_fallback(producer):
    from custom_components.casio_abl100.native_interactive import _InteractiveRead
    p = producer
    ticket = admission(p)
    original = _InteractiveRead.wait
    async def revoke(reader):
        ticket.consumed = True
        return await original(reader)
    with patch.object(_InteractiveRead, 'wait', revoke):
        with pytest.raises(HomeAssistantError):
            await p.session.connect_interactive(admission=ticket, retain_until_disconnect=True)
    assert not p.wire.calls and not p.session.tasks


async def test_retained_outlives_old_deadlines_but_refresh_still_finite(producer, monkeypatch):
    from custom_components.casio_abl100 import native_interactive as module
    p = producer
    monkeypatch.setattr(module, 'CHECK_SECONDS', .005)
    monkeypatch.setattr(module, 'IDLE_SECONDS', .2)
    monkeypatch.setattr(module, 'SESSION_SECONDS', .3)
    monkeypatch.setattr(module, 'REFRESH_SECONDS', .3)
    c = await explicit_read(p)
    assert c._idle_deadline is c._session_deadline is None
    assert c.idle_expires_at is c.session_expires_at is None
    await asyncio.sleep(.35)
    assert c.usable and not c.root.done()
    await p.session.read_interactive()
    assert len(connects(p)) == 1 and queries(p) == list(QUERIES) * 2
    p.wire.hold_at = 'response'
    with pytest.raises(HomeAssistantError):
        await p.session.read_interactive()
    assert c.root.done() and c.close_reason == 'refresh_expired' and c.cleanup_result == 'success'


async def test_terminal_cleanup_starts_quiet_gap_and_busy_packets_extend_it(producer):
    p = producer
    reader = await enable(p)
    from bluetooth_data_tools import monotonic_time_coarse
    now = monotonic_time_coarse()
    p.wire.hold_at = 'disconnect'
    with clock(now):
        p.wire.raw()
        await asyncio.wait_for(p.wire.entered.wait(), 2)
        c = p.session.interactive_session
        assert not c.root.done()
    with clock(now + 100):
        p.wire.release.set()
        await spin_until(lambda: reader._task is None)
        assert c.root.done()
        p.wire.raw()  # Queued old closing-burst delivery.
        await spin_until(lambda: reader._task is None)
        assert len(connects(p)) == 1
    with clock(now + 129):
        p.wire.raw()  # Extends last-observed/post-terminal watermark.
    with clock(now + 158):
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
        assert len(connects(p)) == 1
    with clock(now + 189):
        p.wire.hold_at = None
        await initial(p, reader)
        assert len(connects(p)) == 2
        await p.session.close_interactive()


async def test_busy_time_raw_cannot_advance_terminal_rearm_boundary(producer):
    p = producer
    reader = await enable(p)
    from bluetooth_data_tools import monotonic_time_coarse
    now = monotonic_time_coarse()
    p.wire.hold_at = 'disconnect'
    with clock(now):
        p.wire.raw()
        await asyncio.wait_for(p.wire.entered.wait(), 2)
        c = p.session.interactive_session
        assert not c.root.done()
    with clock(now + 90):
        p.wire.raw()  # Already occupied, never deferred.
    with clock(now + 100):
        p.wire.release.set()
        await spin_until(lambda: reader._task is None)
        assert c.root.done()
    with clock(now + 120):
        p.wire.raw()  # >QUIET_GAP from busy packet, <QUIET_GAP from terminal.
        await spin_until(lambda: reader._task is None)
        assert len(connects(p)) == 1
    with clock(now + 151):
        await initial(p, reader)
        assert len(connects(p)) == 2
        await p.session.close_interactive()


@pytest.mark.parametrize('raw', ['wrong_watch', 'bad_type', 'bad_model', 'no_name'])
async def test_retained_raw_requires_exact_live_identity(producer, raw):
    p = producer
    reader = await enable(p)
    if raw == 'wrong_watch':
        p.wire.raw(TARGET + 1)
    elif raw == 'bad_type':
        p.wire.raw(address_type=2)
    else:
        p.wire.raw(data=b'\x04\x09BAD' if raw == 'bad_model' else b'\x02\x01\x06')
    await spin_until(lambda: reader._task is None)
    assert not p.wire.calls and p.session.interactive_session is None


@pytest.mark.parametrize('boundary', ['suspend', 'stop', 'source_loss'])
async def test_pending_observer_permission_revoked(producer, boundary):
    p = producer
    reader = await enable(p)
    p.wire.raw()
    if boundary == 'suspend':
        reader.suspend(); reader.resume()
    elif boundary == 'stop':
        await reader.stop()
    else:
        for cb in tuple(p.runtime.disconnect_callbacks): cb()
    await spin_until(lambda: reader._task is None)
    assert not connects(p) and p.session.interactive_session is None


@pytest.mark.parametrize('phase', ['initial', 'later'])
async def test_progressive_failure_retains_prior_observations(producer, phase):
    p = producer
    reader = await enable(p)
    if phase == 'later':
        await explicit_read(p)
    previous = p.session.basic_settings_snapshot
    previous_time = p.session.basic_settings_last_sync
    p.wire.failure_stage = 'get13'
    if phase == 'initial':
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    else:
        with pytest.raises(HomeAssistantError):
            await p.session.read_interactive()
    c = p.session.interactive_session
    assert c.root.done() and c.operation_result == 'partial'
    assert p.session.alarms_fresh and p.session.zones_fresh
    assert p.session.basic_settings_snapshot is previous and p.session.basic_settings_last_sync == previous_time
    assert not p.session.basic_settings_fresh and not p.session.tasks
    assert p.session.fresh and p.session.record.daily_history and p.session.last_sync is not None
    assert p.session.observations.step_archive


@pytest.mark.parametrize('terminal', ['release', 'generation', 'close', 'unload', 'failed_unload', 'stop'])
async def test_retained_root_terminal_ownership_and_observer_cleanup(producer, terminal, monkeypatch):
    from custom_components.casio_abl100 import native_interactive as module, async_unload_entry
    p = producer
    monkeypatch.setattr(module, 'CHECK_SECONDS', .005)
    reader = await enable(p)
    p.wire.hold_at = 'response'
    p.wire.raw()
    await asyncio.wait_for(p.wire.entered.wait(), 2)
    c = p.session.interactive_session
    assert reader._task is not None and not c.root.done() and c.phase == 'reading'
    replacement = ProducerWire()
    try:
        if terminal == 'release':
            p.wire.emit(BluetoothDeviceConnectionResponse(address=TARGET, connected=False))
            p.wire.emit(BluetoothDeviceConnectionResponse(address=TARGET, connected=True, mtu=512))
        elif terminal == 'generation':
            p.api.wire = replacement
            reader._maintain_raw(None)
        elif terminal == 'close':
            await p.session.close_interactive()
        elif terminal == 'unload':
            assert await p.hass.config_entries.async_unload(p.watch.entry_id)
        elif terminal == 'failed_unload':
            with patch.object(p.hass.config_entries, 'async_unload_platforms', return_value=False):
                assert not await async_unload_entry(p.hass, p.watch)
            assert not reader._suspended and not reader._stopped
            p.wire.raw()
            await spin_until(lambda: reader._task is None)
            assert len(connects(p)) == 1
        else:
            p.hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
            await p.hass.async_block_till_done()
            assert p.session.closed and reader._stopped and not p.session.listeners
        await asyncio.wait_for(asyncio.wait({c.root}), 2)
        assert c.root.done() and not c.usable and not p.session.tasks and not p.session.lock.locked()
        assert not p.api._notify_callbacks and not replacement.calls
        assert c.close_reason == {'release': 'link_lost', 'generation': 'generation_lost', 'close': 'explicit_close',
            'unload': 'unload', 'failed_unload': 'unload', 'stop': 'shutdown'}[terminal]
    finally:
        await reader.stop()
        p.api.wire = p.wire


async def test_cancel_between_connect_handoff_and_initial_read_closes_retained_owner(producer):
    p = producer
    reader = await enable(p)
    original = p.session.connect_interactive
    async def cancel_at_handoff(**kwargs):
        await original(**kwargs)
        asyncio.current_task().cancel()
    with patch.object(p.session, 'connect_interactive', new=cancel_at_handoff):
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    c = p.session.interactive_session
    try:
        assert c.root.done() and not c.usable and not p.session.tasks
        assert len(connects(p)) == 1 and not queries(p)
    finally:
        await p.session.close_interactive()


async def test_stop_cancelled_initial_read_joins_original_cleanup(producer):
    p = producer
    reader = await enable(p)
    p.wire.hold_at = 'response'
    p.wire.raw()
    await p.wire.entered.wait()
    c = p.session.interactive_session
    p.wire.entered.clear()
    p.wire.hold_at = 'disconnect'
    stopper = asyncio.create_task(reader.stop())
    await p.wire.entered.wait()
    stopper.cancel()
    await asyncio.sleep(0)
    assert not stopper.done() and not c.root.done()
    p.wire.release.set()
    await asyncio.gather(stopper, return_exceptions=True)
    assert c.root.done() and not p.session.tasks and not p.api._notify_callbacks


@pytest.mark.parametrize('fault', ['listen', 'on_unload'])
async def test_stop_listener_setup_fault_cleans_owned_resources(producer, fault):
    p = producer
    original = type(p.hass.bus).async_listen_once
    def listen(bus, event, cb):
        if event == EVENT_HOMEASSISTANT_STOP:
            raise RuntimeError('PRIVATE_STOP')
        return original(bus, event, cb)
    ctx = (patch.object(type(p.hass.bus), 'async_listen_once', new=listen) if fault == 'listen'
           else patch.object(type(p.watch), 'async_on_unload', side_effect=RuntimeError('PRIVATE_STOP')))
    with ctx:
        p.hass.config_entries.async_update_entry(p.watch, options={'auto_connect_retained': True})
        await p.hass.async_block_till_done()
    p.session = p.watch.runtime_data
    assert p.watch.state is ConfigEntryState.SETUP_ERROR and p.session.closed
    assert not p.session.tasks and not p.watch.update_listeners and len(p.wire.handlers) == 1


@pytest.mark.parametrize('block', ['lock', 'tasks'])
async def test_retained_busy_burst_is_consumed_without_queue(producer, block):
    p = producer
    reader = await enable(p)
    if block == 'lock':
        await p.session.lock.acquire()
    else:
        p.session.tasks.add(object())
    p.wire.raw()
    if block == 'lock':
        p.session.lock.release()
    else:
        p.session.tasks.clear()
    p.wire.raw()
    await spin_until(lambda: reader._task is None)
    assert not p.wire.calls and reader._claimed


async def test_second_retained_watch_does_not_borrow_first_target_or_cleanup(producer):
    p = producer
    reader = await enable(p)
    address = 'AA:BB:CC:DD:EE:01'
    other = MockConfigEntry(domain=DOMAIN, title='Other watch', data={'address': address},
                            unique_id=address, options={'auto_connect_retained': True})
    other.add_to_hass(p.hass)
    def lookup(_hass, address, **kwargs):
        return SimpleNamespace(address=address, name='ABL-100WE', details={'source': SOURCE})
    with patch('custom_components.casio_abl100.bluetooth.async_ble_device_from_address', side_effect=lookup):
        assert await p.hass.config_entries.async_setup(other.entry_id)
        second = other.runtime_data
        try:
            await initial(p, reader)
            assert second.interactive_session is None
            p.wire.raw(int(address.replace(':', ''), 16))
            await spin_until(lambda: second.auto_reader._task is None)
            owner = second.interactive_session
            assert owner.root.done() and owner.close_reason == 'completed'
            assert owner.operation_result == owner.cleanup_result == 'success'
            assert await p.hass.config_entries.async_unload(p.watch.entry_id)
            assert second.interactive_session is owner and not p.session.tasks
            assert {x.address for x in connects(p)} == {TARGET, int(address.replace(':', ''), 16)}
        finally:
            assert await p.hass.config_entries.async_unload(other.entry_id)
    assert len(p.wire.handlers) == 1 and not p.runtime.disconnect_callbacks


@pytest.mark.parametrize('timeout', [False, True])
async def test_retained_explicit_apply_uses_original_owner_and_uncertain_barrier(producer, monkeypatch, timeout):
    from datetime import time
    from custom_components.casio_abl100 import native_interactive as module
    from tests.ha.test_native_alarm_editing_runtime import MemoryWire
    p = producer
    class RetainedMemoryWire(MemoryWire, ProducerWire):
        pass
    p.remove_scanner()
    wire = RetainedMemoryWire()
    p.wire = p.api.wire = wire
    # This case needs no scanner; compiled RAW observer remains the dispatch path.
    monkeypatch.setattr(module, 'REFRESH_SECONDS', .3)
    monkeypatch.setattr(module, 'CHECK_SECONDS', .005)
    reader = await enable(p)
    c = await explicit_read(p)
    assert not wire.sets
    p.session.stage_alarm_time(5, time(1, 2))
    wire.hold_readback = timeout
    if timeout:
        with pytest.raises(HomeAssistantError):
            await p.session.apply_alarm_draft()
        assert c.close_reason == 'refresh_expired' and c.root.done()
        assert p.session.alarm_draft.needs_reconciliation
        assert p.session.alarm_safety.blocked
    else:
        await p.session.apply_alarm_draft()
        assert c.usable and p.session.alarm_draft.outcome.result == 'verified'
    assert [bytes(x.data)[0] for x in wire.sets] == [0x15, 0x16] and len(connects(p)) == 1
    wire.release_readback()
    await p.session.close_interactive()
    await reader.stop()
    assert not wire.handlers and not p.session.tasks


def first_connect_replies(p, *statuses):
    """Inject ordered connection callbacks through the compiled packet dispatch."""
    ordinary = p.wire.responses

    def responses(request):
        if p.wire.stage(request) == 'connect' and 0 < (attempt := len(connects(p))) <= len(statuses):
            return [BluetoothDeviceConnectionResponse(address=TARGET, connected=False, error=code)
                    for code in statuses[attempt - 1]]
        return ordinary(request)

    p.wire.responses = responses


async def failed_first_open(p, reader, now, *, status=133, cleanup='success', second=None):
    first_connect_replies(p, (status,), *((second,) if second is not None else ()))
    with clock(now):
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    old = p.session.interactive_session
    assert old is not None and old.root.done() and not p.session.lock.locked() and not p.session.tasks
    assert old.cleanup_result == cleanup and old.close_reason == 'connect_failed'
    assert (old.native_fault.stage, old.native_fault.status) == ('connect_callback', status)
    assert not old.reader.link_established and old.group_results == dict.fromkeys(GROUPS, 'not_attempted')
    assert len(connects(p)) == 1 and not queries(p)
    return old


@pytest.mark.parametrize('delta', [0, 1])
async def test_retained_retry_133_fresh_raw_publishes_steps(producer, delta):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    owners_at_connect = []

    def record_owner(stage, _request):
        if stage == 'connect':
            owners_at_connect.append((old.root.done(), set(p.session.tasks), p.session.lock.locked()))

    p.wire.before = record_owner
    with clock(now + delta):  # Distinct callbacks can share a coarse clock tick.
        p.wire.raw(address_type=0)
        await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == 2, 'One fresh matching RAW must recover the joined first 133'
    new = p.session.interactive_session
    assert new is not old and new.root.done() and new.close_reason == 'completed'
    assert new.operation_result == new.cleanup_result == 'success'
    assert owners_at_connect == [(True, {new.root}, True)] and connects(p)[1].address_type == 0
    assert queries(p) == list(QUERIES) and new.group_results == dict.fromkeys(GROUPS, 'success')
    await p.hass.async_block_till_done()
    state = p.hass.states.get('sensor.casio_abl_100we_steps_today')
    assert state.state == '1485' and state.attributes['fresh'] is True
    with clock(now + 2):
        await p.session.close_interactive()
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == 2


async def test_retained_retry_both_133_never_third_until_quiet_burst(producer):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now, second=(133,))
    with clock(now + 1):
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == 2, 'The same burst must use its single 133 recovery budget'
    retry = p.session.interactive_session
    assert retry is not old and retry.root.done() and retry.cleanup_result == 'success'
    assert (retry.native_fault.stage, retry.native_fault.status) == ('connect_callback', 133)
    assert not queries(p)
    with clock(now + 2):
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
        assert len(connects(p)) == 2 and p.session.interactive_session is retry
    with clock(now + 32):
        await initial(p, reader)
    assert len(connects(p)) == 3 and queries(p) == list(QUERIES)


async def test_retained_retry_needs_new_raw_after_exact_root_join(producer, monkeypatch):
    from habluetooth import get_manager
    from tests.ha.test_auto_runtime import advertisement

    p = producer
    reader = await enable(p)
    ordinary_terminal = reader.retained_terminal
    during_terminal = []

    def terminal(controller):
        ordinary_terminal(controller)
        during_terminal.append(not controller.root.done())
        p.wire.raw()  # _finish has called retained_terminal, but the root is still live.

    monkeypatch.setattr(reader, 'retained_terminal', terminal)
    first_connect_replies(p, (133,))
    p.wire.hold_at = 'disconnect'
    now = monotonic_time_coarse()
    with clock(now):
        message = BluetoothLERawAdvertisementsResponse()
        for _ in range(2):  # Two valid records in one produced callback do not give two grants.
            message.advertisements.add(address=TARGET, address_type=1, data=b'\x0a\x09ABL-100WE')
        p.wire.emit(message)
        try:
            await asyncio.wait_for(p.wire.entered.wait(), 2)
            old = p.session.interactive_session
            assert not old.root.done() and p.session.lock.locked() and p.session.tasks == {old.root}
            assert old.native_fault.status == 133
            p.wire.raw()
            assert len(connects(p)) == 1
        finally:
            p.wire.hold_at = None
            p.wire.release.set()
        await spin_until(lambda: reader._task is None)
    assert during_terminal == [True] and old.root.done() and old.cleanup_result == 'success'
    with clock(now + 1):
        get_manager().scanner_adv_received(advertisement(now + 1))
        reader._maintain_raw(None)
        await p.hass.async_block_till_done()
        assert len(connects(p)) == 1 and p.session.interactive_session is old and not queries(p)
    with clock(now + 2):
        await initial(p, reader)
    assert len(connects(p)) == 2


async def test_retained_retry_requires_matching_raw_after_failure(producer):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    with clock(now + 1):
        p.wire.raw(TARGET + 1)
        p.wire.raw(address_type=2)
        p.wire.raw(data=b'\x04\x09BAD')
        p.wire.raw(data=b'\x02\x01\x06')
        await spin_until(lambda: reader._task is None)
        assert len(connects(p)) == 1 and p.session.interactive_session is old
        await initial(p, reader)
    assert len(connects(p)) == 2


@pytest.mark.parametrize('boundary', ['slot', 'allocation', 'tracked', 'competing', 'generation', 'rebind',
                                     'suspend', 'reload', 'manual_close', 'manual_read', 'manual_connect'])
async def test_retained_retry_revoked_without_same_burst_replay(producer, boundary):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    wire = p.wire
    expected = 1
    with clock(now + 1):
        if boundary in ('slot', 'allocation', 'tracked', 'competing'):
            blocker = object()
            allocations = p.proxy.ble_allocations[:]
            if boundary == 'slot':
                p.proxy.ble_connections_free = 0
            elif boundary == 'allocation':
                p.proxy.ble_allocations.append(TARGET)
            elif boundary == 'tracked':
                p.proxy._tracked_clients[TARGET] = blocker
            else:
                p.session.tasks.add(blocker)
            try:
                wire.raw()
                await spin_until(lambda: reader._task is None)
                assert p.session.interactive_session is old and len(connects(p)) == expected
            finally:
                p.proxy.ble_connections_free = 1
                p.proxy.ble_allocations[:] = allocations
                p.proxy._tracked_clients.pop(TARGET, None)
                p.session.tasks.discard(blocker)
        elif boundary == 'generation':
            p.api.wire = ProducerWire()
            reader._maintain_raw(None)
            p.api.wire.raw()
            assert not p.api.wire.calls
            p.api.wire = wire
            reader._maintain_raw(None)
        elif boundary == 'rebind':
            for callback in tuple(p.runtime.disconnect_callbacks):
                callback()
            reader._maintain_raw(None)  # Same APIConnection, different subscriber binding.
        elif boundary == 'suspend':
            reader.suspend()
            reader.resume()
        elif boundary == 'reload':
            assert await p.hass.config_entries.async_reload(p.watch.entry_id)
            await p.hass.async_block_till_done()
            assert reader._stopped and p.watch.runtime_data is not p.session
            p.session = p.watch.runtime_data
            reader = p.session.auto_reader
        elif boundary == 'manual_close':
            await p.session.close_interactive()
        else:
            manual = asyncio.create_task(p.session.read_all() if boundary == 'manual_read'
                                         else p.session.connect_interactive())
            try:
                await spin_until(lambda: p.session.sync_phase == 'waiting' or (
                    p.session.interactive_session is not old and p.session.interactive_session.phase == 'waiting'))
                # Deliver the manual owner's RAW without the automatic observer seeing it.
                with patch.object(reader, '_raw_advertisement', return_value=None):
                    wire.raw()
                    await asyncio.wait_for(manual, 2)
                assert len(connects(p)) == 2
                if boundary == 'manual_connect':
                    await p.session.close_interactive()
                expected = 2
            finally:
                if not manual.done():
                    manual.cancel()
                    await asyncio.gather(manual, return_exceptions=True)
    with clock(now + 2):
        current = p.session.interactive_session
        wire.raw()
        await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == expected and p.session.interactive_session is current


@pytest.mark.parametrize('action', ['suspend', 'generation', 'lock', 'manual_close', 'slot', 'unavailable',
                                    'entry_state'])
async def test_retained_retry_admission_cannot_replay_after_dispatch_veto(producer, action):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    with clock(now + 1):
        p.wire.raw()
        assert reader._task is not None, 'The new RAW should admit the one recovery before the veto'
        if action == 'suspend':
            reader.suspend()
            reader.resume()
        elif action == 'generation':
            p.api.wire = ProducerWire()
        elif action == 'lock':
            await p.session.lock.acquire()
        elif action == 'manual_close':
            await p.session.close_interactive()
        elif action == 'slot':
            p.proxy.ble_connections_free = 0
        elif action == 'unavailable':
            p.runtime.available = False
        else:
            p.watch._async_set_state(p.hass, ConfigEntryState.UNLOAD_IN_PROGRESS, None)
        try:
            await spin_until(lambda: reader._task is None)
            assert p.session.interactive_session is old and len(connects(p)) == 1
        finally:
            p.api.wire = p.wire
            if action == 'lock':
                p.session.lock.release()
            p.proxy.ble_connections_free = 1
            p.runtime.available = True
            if action == 'entry_state':
                p.watch._async_set_state(p.hass, ConfigEntryState.LOADED, None)
    with clock(now + 2):
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    assert p.session.interactive_session is old and len(connects(p)) == 1


async def test_retained_retry_noop_close_during_cleanup_vetoes_recovery(producer):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    first_connect_replies(p, (133,))
    p.wire.hold_at = 'disconnect'
    with clock(now):
        p.wire.raw()
        await asyncio.wait_for(p.wire.entered.wait(), 2)
        old = p.session.interactive_session
        assert old.close_reason == 'connect_failed' and not old.root.done()
        close = asyncio.create_task(p.session.close_interactive())
        try:
            await asyncio.sleep(0)
            assert not close.done()
        finally:
            p.wire.hold_at = None
            p.wire.release.set()
            await close
        await spin_until(lambda: reader._task is None)
    assert old.cleanup_result == 'success' and old.root.done()
    with clock(now + 1):
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == 1 and p.session.interactive_session is old


@pytest.mark.parametrize('mode', ['manual', 'all'])
async def test_retained_retry_does_not_change_other_modes(producer, mode):
    from tests.ha.test_unified_sync_runtime import drive

    p = producer
    first_connect_replies(p, (133,))
    if mode == 'manual':
        manual = asyncio.create_task(p.session.connect_interactive())
        with pytest.raises(HomeAssistantError):
            await drive(manual, p)
        assert p.session.interactive_session.native_fault.status == 133
        p.wire.raw()
    else:
        reader = AutoStepReader(p.hass, p.watch, p.session, mode='all')
        p.session.auto_reader = reader
        reader.start()
        now = monotonic_time_coarse()
        with clock(now):
            p.wire.raw()
            await spin_until(lambda: reader._task is None)
        assert p.session.sync_result == 'failed' and p.session.sync_cleanup_result == 'success'
        with clock(now + 1):
            p.wire.raw()
            await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == 1 and not queries(p)


async def test_retained_retry_slot_verified_on_fresh_raw_not_old_cleanup(producer, monkeypatch):
    p = producer
    reader = await enable(p)
    ordinary_terminal = reader.retained_terminal

    def terminal(controller):
        ordinary_terminal(controller)
        p.proxy.ble_connections_free = 0  # Synthetic delayed proxy slot update.

    monkeypatch.setattr(reader, 'retained_terminal', terminal)
    now = monotonic_time_coarse()
    await failed_first_open(p, reader, now)
    assert p.proxy.ble_connections_free == 0
    p.proxy.ble_connections_free = 1
    monkeypatch.setattr(reader, 'retained_terminal', ordinary_terminal)
    with clock(now + 1):
        await initial(p, reader)
    assert len(connects(p)) == 2


@pytest.mark.parametrize('fault', ['cleanup_status', 'generic_after_callback', 'lookalike_after_callback'])
async def test_retained_retry_needs_real_connect_failure_and_successful_cleanup(producer, fault, monkeypatch):
    p = producer
    reader = await enable(p)
    ordinary = p.wire.responses
    if fault == 'cleanup_status':
        def responses(request):
            if p.wire.stage(request) == 'disconnect':
                return [BluetoothDeviceConnectionResponse(address=TARGET, error=8)]
            return ordinary(request)
        p.wire.responses = responses
    else:
        from custom_components.casio_abl100 import native_interactive

        original = native_interactive._InteractiveAPI.bluetooth_device_connect
        if fault == 'lookalike_after_callback':
            p.wire.failure = RuntimeError('Native connection not confirmed')

        async def fail_after_result(api, *args, **kwargs):
            remove = await original(api, *args, **kwargs)
            remove()
            raise p.wire.failure

        monkeypatch.setattr(native_interactive._InteractiveAPI, 'bluetooth_device_connect', fail_after_result)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    if fault == 'cleanup_status':
        assert old.reader.teardown_status == 8  # Vendor's await accepts the error frame.
    else:
        assert old.failure is p.wire.failure
    p.wire.responses = ordinary
    with clock(now + 1):
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == 1 and p.session.interactive_session is old


@pytest.mark.parametrize('reason', ['other_status', 'cleanup_failed', 'post_positive_133',
                                    'recorded_133_then_positive', 'read_failed', 'timeout', 'cancelled'])
async def test_retained_retry_only_exact_pre_link_133(producer, reason, monkeypatch):
    from custom_components.casio_abl100 import native_interactive

    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    if reason in ('other_status', 'cleanup_failed'):
        if reason == 'cleanup_failed':
            p.wire.failure_stage = 'disconnect'
        old = await failed_first_open(p, reader, now, status=8 if reason == 'other_status' else 133,
                                      cleanup='failed' if reason == 'cleanup_failed' else 'success')
        p.wire.failure_stage = None
    else:
        ordinary = p.wire.responses
        if reason in ('post_positive_133', 'recorded_133_then_positive'):
            def responses(request):
                if p.wire.stage(request) != 'connect':
                    return ordinary(request)
                positive = BluetoothDeviceConnectionResponse(address=TARGET, connected=True, mtu=512)
                negative = BluetoothDeviceConnectionResponse(address=TARGET, connected=False, error=133)
                return [positive, negative] if reason == 'post_positive_133' else [negative, positive, negative]
            p.wire.responses = responses
        elif reason == 'read_failed':
            p.wire.failure_stage = 'get15'
        else:
            p.wire.responses = lambda req: [] if p.wire.stage(req) == 'connect' else ordinary(req)
            if reason == 'timeout':
                original = native_interactive._InteractiveAPI.bluetooth_device_connect

                async def use_small_backend_budget(api, *args, **kwargs):
                    kwargs['timeout'] = .005
                    return await original(api, *args, **kwargs)

                monkeypatch.setattr(native_interactive._InteractiveAPI, 'bluetooth_device_connect',
                                    use_small_backend_budget)
        with clock(now):
            p.wire.raw()
            await spin_until(lambda: bool(connects(p)))
            old = p.session.interactive_session
            if reason == 'cancelled':
                assert not old.root.done()
                await p.session.close_interactive()
            else:
                await asyncio.wait_for(asyncio.wait({old.root}), 2)
            await spin_until(lambda: reader._task is None)
        assert old.root.done() and old.failure is not None and old.cleanup_result == 'success'
        assert old.reader.link_established is (reason not in ('timeout', 'cancelled'))
        assert bool(queries(p)) is (reason == 'read_failed')
        if reason == 'recorded_133_then_positive':
            assert (old.native_fault.stage, old.native_fault.status) == ('connect_callback', 133)
        if reason in ('timeout', 'cancelled'):
            assert old.native_fault is None
    with clock(now + 1):
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == 1 and p.session.interactive_session is old


@pytest.mark.parametrize(('initial', 'cleanup', 'retry'), [
    pytest.param([(False, 133)], [], True, id='pure_133'),
    pytest.param([(False, 133), (False, 133)], [], True, id='repeated_133'),
    pytest.param([(False, 133), (False, 8)], [], False, id='mixed_negative'),
    pytest.param([(False, 133), (False, 0), (False, 133)], [], False, id='pre_cleanup_zero'),
    pytest.param([(True, 133)], [], False, id='positive_with_error'),
    pytest.param([(False, 133)], [(True, 0)], False, id='cleanup_positive'),
    pytest.param([(False, 133)], [(True, 8)], False, id='cleanup_positive_with_error'),
])
async def test_retained_retry_requires_uncontradicted_addressed_first_open(producer, initial, cleanup, retry):
    p = producer
    reader = await enable(p)
    ordinary = p.wire.responses
    sent = asyncio.Event()
    rcv = lambda connected, error, address=TARGET: BluetoothDeviceConnectionResponse(
        address=address, connected=connected, error=error, mtu=23)

    def responses(request):
        stage = p.wire.stage(request)
        if len(connects(p)) == 1 and stage == 'connect':
            # A foreign positive must not contradict the original addressed reply.
            return [rcv(True, 0, TARGET + 1), *(rcv(*reply) for reply in initial)]
        if len(connects(p)) == 1 and stage == 'disconnect' and cleanup:
            return []
        return ordinary(request)

    p.wire.responses = responses
    p.wire.after = lambda stage, _: sent.set() if stage == 'disconnect' else None
    now = monotonic_time_coarse()
    with clock(now):
        p.wire.raw()
        if cleanup:
            await asyncio.wait_for(sent.wait(), 2)
            active = p.session.interactive_session
            try:
                assert active.reader.remove_connection is not None and not active.root.done()
                assert [p.wire.stage(req) for req in p.wire.calls] == ['connect', 'disconnect']
                for reply in cleanup:
                    p.wire.emit(rcv(*reply))
            finally:
                p.wire.emit(rcv(False, 0))
        await spin_until(lambda: reader._task is None)
    old = p.session.interactive_session
    assert old.root.done() and not p.session.tasks and not p.session.lock.locked()
    assert (old.native_fault.stage, old.native_fault.status) == ('connect_callback', 133)
    assert not old.reader.link_established and old.reader.remove_connection is None
    assert old.cleanup_result == 'success' and old.reader.teardown_status == 0 and not queries(p)
    with clock(now + 1):
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == (2 if retry else 1)
    assert queries(p) == (list(QUERIES) if retry else [])


@pytest.mark.parametrize('point', ['admitted', 'reserved'])
@pytest.mark.parametrize(('method', 'args', 'kwargs', 'error'), [
    ('read_interactive', (), {}, HomeAssistantError),
    ('apply_alarm_draft', (), {}, HomeAssistantError),
    ('read_clock_configuration', (), {}, HomeAssistantError),
    ('sync_primary_time', (), {}, HomeAssistantError),
    ('apply_primary_time_draft', (), {}, HomeAssistantError),
    ('apply_secondary_offset_draft', (), {}, HomeAssistantError),
    ('select_time_format', ('24h',), {}, HomeAssistantError),
    ('select_auto_time', ('enabled',), {}, HomeAssistantError),
    ('set_auto_time_minute', (42,), {}, HomeAssistantError),
    ('select_time_zone', ('UTC',), {'primary': True}, HomeAssistantError),
    ('select_time_zone', ('UTC',), {'primary': False}, HomeAssistantError),
    ('select_time_format', (None,), {}, ValueError),
    ('select_auto_time', (None,), {}, ValueError),
    ('set_auto_time_minute', (True,), {}, ValueError),
    ('select_time_zone', (None,), {'primary': True}, ValueError),
], ids=['refresh', 'alarm_apply', 'clock_read', 'clock_sync', 'clock_apply', 'offset_apply',
        'format', 'auto_enabled', 'auto_minute', 'primary_zone', 'secondary_zone',
        'invalid_format', 'invalid_enabled', 'invalid_minute', 'invalid_zone'])
async def test_refused_manual_session_operation_spends_retry(producer, point, method, args, kwargs, error):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    with clock(now + 1):
        p.wire.raw()
        assert reader._pending_retry is not None
        if point == 'reserved':
            # One loop turn starts the observer and reserves the non-eager root.
            await asyncio.sleep(0)
        active = p.session.interactive_session
        assert (active is old) is (point == 'admitted')
        assert active.root.done() is (point == 'admitted') and len(connects(p)) == 1
        with pytest.raises(error):
            await getattr(p.session, method)(*args, **kwargs)
        await spin_until(lambda: reader._task is None)
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == 1 and not queries(p)
    assert not p.session.tasks and not p.session.lock.locked()


@pytest.mark.parametrize('reserved', [False, True])
async def test_public_clock_button_vetoes_retained_retry(producer, reserved):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    calls = []
    original = type(p.session).read_clock_configuration

    async def record(session):
        calls.append((len(connects(p)), session.interactive_session is old))
        await original(session)

    with clock(now + 1), patch.object(type(p.session), 'read_clock_configuration', record):
        p.wire.raw()
        assert reader._pending_retry is not None
        if reserved:
            await asyncio.sleep(0)
            assert p.session.interactive_session is not old and not p.session.interactive_session.root.done()
        with pytest.raises(HomeAssistantError):
            await p.hass.services.async_call('button', 'press', {
                'entity_id': 'button.casio_abl_100we_read_clock_configuration_only',
            }, blocking=True)
        await spin_until(lambda: reader._task is None)
    assert calls == [(1, not reserved)]
    assert len(connects(p)) == 1 and not queries(p)


@pytest.mark.parametrize('action', ['steps', 'alarms', 'zones', 'all', 'connect', 'read', 'minute'])
async def test_manual_entity_refused_before_session_dispatch_vetoes_reserved_retry(producer, action):
    from custom_components.casio_abl100.button import (
        InteractiveButton, ReadAlarmsButton, ReadAllButton, ReadStepsButton, ReadTimeZonesButton,
    )
    from custom_components.casio_abl100.number import AutoTimeAdjustmentMinute

    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    buttons = {'steps': ReadStepsButton, 'alarms': ReadAlarmsButton,
               'zones': ReadTimeZonesButton, 'all': ReadAllButton}
    if action == 'minute':
        press = lambda: AutoTimeAdjustmentMinute(p.session).async_set_native_value(0.5)
    elif action in buttons:
        press = buttons[action](p.session).async_press
    else:
        press = InteractiveButton(p.session, action).async_press
    with clock(now + 1):
        p.wire.raw()
        assert reader._pending_retry is not None
        await asyncio.sleep(0)
        assert p.session.interactive_session is not old and not p.session.interactive_session.root.done()
        with pytest.raises(HomeAssistantError):
            await press()
        await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == 1 and not queries(p)


async def test_retained_retry_vetoes_mixed_negative_before_disconnect_submission(producer, monkeypatch):
    from custom_components.casio_abl100.native_interactive import NativeInteractiveSession

    p = producer
    reader = await enable(p)
    publish = NativeInteractiveSession.publish
    injected = []

    def inject_before_submit(controller):
        if controller.cleanup_in_progress and not injected:
            injected.append([p.wire.stage(req) for req in p.wire.calls])
            p.wire.emit(BluetoothDeviceConnectionResponse(address=TARGET, error=8))
        publish(controller)

    monkeypatch.setattr(NativeInteractiveSession, 'publish', inject_before_submit)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    assert injected == [['connect']] and old.reader.teardown_status == 0
    with clock(now + 1):
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == 1 and not queries(p)


@pytest.mark.parametrize('busy', ['slot', 'allocation', 'tracked'])
async def test_retained_retry_checks_slot_inside_native_execution(producer, busy):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    with clock(now + 1):
        p.wire.raw()
        await spin_until(lambda: p.session.interactive_session is not old and
                         p.session.interactive_session.reader is not None)
        retry = p.session.interactive_session
        assert retry.reader.execution is not None and not retry.reader.attempted
        assert not retry.root.done() and p.session.lock.locked() and len(connects(p)) == 1
        allocations = p.proxy.ble_allocations[:]
        free = p.proxy.ble_connections_free
        try:
            if busy == 'slot':
                p.proxy.ble_connections_free = 0
            elif busy == 'allocation':
                p.proxy.ble_allocations.append(TARGET)
            else:
                p.proxy._tracked_clients[TARGET] = object()
            await spin_until(lambda: reader._task is None)
        finally:
            p.proxy.ble_connections_free = free
            p.proxy.ble_allocations[:] = allocations
            p.proxy._tracked_clients.pop(TARGET, None)
        assert retry.root.done() and not p.session.tasks and not p.session.lock.locked()
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    assert [p.wire.stage(req) for req in p.wire.calls] == ['connect', 'disconnect']
