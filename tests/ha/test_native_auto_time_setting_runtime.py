"""Stock HA services on the original retained owner, with synthetic BLE only."""
import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from aioesphomeapi.api_pb2 import (BluetoothDeviceConnectionResponse, BluetoothDeviceRequest, BluetoothGATTErrorResponse,
                                 BluetoothGATTNotifyRequest, BluetoothGATTWriteRequest)
from aioesphomeapi.model import BluetoothDeviceRequestType as RequestType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from tests.ha.test_clock_control_support import set_native
from tests.ha.test_compact_time_runtime import CompactWire, state
from tests.ha.test_native_alarm_editing_runtime import spin_until
from tests.ha.test_native_alarm_runtime import native
from tests.ha.test_native_interactive_ui_runtime import connect_ui, entities, press

SETTING = 'auto_time_setting'
MINUTE = 'auto_time_adjustment_minute'
OFF = bytes.fromhex('11 01 02 03 04 05 06 07 08 09 0a 0b 80 1e 55')
ON = OFF[:12] + b'\x00' + OFF[13:]


class AutoTimeWire(CompactWire):
    def __init__(self):
        super().__init__()
        self.auto = OFF
        self.auto_gets = []
        self.auto_sets = []
        self.auto_events = []
        self.echo = None
        self.delayed_echo = False
        self.same_link_stale = False
        self.stop_error = 0x16
        self.epoch = 0
        self.write_epoch = None
        self.auto_dirty_at_set = []
        self.on_set: Callable[[], bool] = lambda: False
        self.early_get = False
        self.early_subscription = False

    def responses(self, request):
        replies = super().responses(request)
        if isinstance(request, BluetoothDeviceRequest) and request.request_type == RequestType.DISCONNECT:
            replies[0].error = self.stop_error
            replies[0].mtu = 0
        return replies

    def send_message(self, request):
        if isinstance(request, BluetoothDeviceRequest):
            if request.request_type != RequestType.DISCONNECT:
                self.epoch += 1
            elif self.auto_events[-1:] != ['disconnect']:
                self.auto_events.append('disconnect')
        elif isinstance(request, BluetoothGATTWriteRequest) and request.data == b'\x1d\0' and self.early_get:
            self.notify(request.address, 61, ON)
        self._send(request)

    async def send_messages_await_response_complex(self, requests, append, stop, types, timeout):
        if self.early_subscription and isinstance(requests[0], BluetoothGATTNotifyRequest):
            self.notify(requests[0].address, 61, ON)
        if isinstance(requests[0], BluetoothDeviceRequest):
            self.auto_events.append('disconnect')
        return await super().send_messages_await_response_complex(requests, append, stop, types, timeout)

    def _send(self, request):
        message = request
        if isinstance(message, BluetoothGATTWriteRequest):
            raw = bytes(message.data)
            if raw == b'\x11' and message.handle != 61:
                self.calls.append(message)
                self.auto_gets.append(message)
                self.auto_events.append('get')
                if self.epoch == self.write_epoch and self.delayed_echo:
                    self.notify(message.address, 61, bytes(self.auto_sets[-1].data))
                elif self.epoch == self.write_epoch and self.same_link_stale:
                    self.notify(message.address, 61, OFF)
                else:
                    self.notify(message.address, 61, self.auto)
                return
            if raw[0] == 0x11 and message.handle == 61:
                self.calls.append(message)
                self.auto_sets.append(message)
                self.auto_events.append('set')
                self.write_epoch = self.epoch
                self.auto_dirty_at_set.append(self.on_set())
                self.auto = raw if self.echo is None else self.echo
                if self.hold_clock == 'clockset11':
                    self.entered.set()
                    self.clock_pending.append(message)
                else:
                    for response in self.responses(message):
                        self.emit(response)
                return
        super().send_message(message)


@pytest.fixture
async def adjustable(native):
    native.wire = native.api.wire = AutoTimeWire()
    native.runtime.device_info = replace(native.runtime.device_info, esphome_version='2026.9.1')
    native.wire.on_set = lambda: b'"auto_time_pending":true' in native.session.clock_safety.path.read_bytes()
    yield native


async def choose(p, option):
    assert SETTING in entities(p), 'Automatic adjustment must be a stock HA control'
    await set_native(p, SETTING, 'select_option', 'option', option)


async def minute(p, value):
    assert MINUTE in entities(p), 'Adjustment minute must be a stock HA control'
    await set_native(p, MINUTE, 'set_value', 'value', value)


async def test_late_set_echo_cannot_publish_new_state_or_clear_barrier(adjustable):
    p = adjustable
    owner = await connect_ui(p)
    p.wire.echo = OFF  # Watch retains OFF despite the ATT ACK.
    p.wire.delayed_echo = True
    await choose(p, 'enabled')
    assert p.wire.auto == OFF and p.wire.auto_dirty_at_set == [True]
    assert state(p, SETTING).attributes['config_result'] == 'reconciliation_required'
    assert state(p, SETTING).attributes['operation_result'] == 'att_completed'
    assert p.wire.auto_events == ['get', 'set', 'disconnect']
    assert owner.root.done() and not owner.usable
    assert p.session.clock_safety.blocked and p.session.clock_safety.auto_time_pending
    assert state(p, SETTING).state == 'disabled'
    assert state(p, SETTING).attributes['fresh'] is False
    assert state(p, SETTING).attributes['last_read'] == p.session.auto_time_last_sync.isoformat()
    assert (p.session.clock_draft.submitted_count, p.session.clock_draft.att_completed_count) == (1, 1)


async def test_delayed_get_on_current_link_cannot_reconcile_a_pending_set(adjustable):
    p = adjustable
    await connect_ui(p)
    with pytest.raises(HomeAssistantError):
        await choose_after_lost_ack_error(p)
    assert p.session.clock_safety.auto_time_pending
    # The native finalizer fails without closing the physical link. A new
    # controller can appear connected because CONNECT can reuse that link.
    p.wire.failure_stage = None
    p.wire.hold_clock = None
    p.wire.epoch -= 1
    await p.hass.async_block_till_done()
    await connect_ui(p)
    p.wire.same_link_stale = True
    assert p.session.interactive_session.usable
    with pytest.raises(HomeAssistantError):
        await press(p, 'read_clock_configuration')
    assert p.session.clock_safety.blocked
    assert len(p.wire.auto_gets) == 1 and len(p.wire.auto_sets) == 1
    assert state(p, SETTING).attributes['fresh'] is False


async def choose_after_lost_ack_error(p, *, fail_cleanup=True):
    if fail_cleanup:
        p.wire.failure_stage = 'disconnect'
    p.wire.hold_clock = 'clockset11'
    task = asyncio.create_task(choose(p, 'enabled'))
    await spin_until(lambda: p.wire.entered.is_set() or task.done())
    assert p.wire.entered.is_set() and not task.done()
    request, = p.wire.clock_pending
    p.wire.emit(BluetoothGATTErrorResponse(address=request.address, handle=request.handle, error=133))
    await task


async def test_second_get_on_successor_link_cannot_reconcile(adjustable):
    p = adjustable
    await connect_ui(p)
    p.wire.echo = OFF
    # Baseline refuses SET11 verification and closes; on the fix the service
    # acknowledges transport only and also closes.
    try:
        await choose(p, 'enabled')
    except HomeAssistantError:
        assert p.session.clock_safety.auto_time_pending
    if not p.session.interactive_session.root.done():
        await p.session.close_interactive()  # Baseline can leave a mismatch connected.
    await p.hass.async_block_till_done()
    await connect_ui(p)
    with patch.object(dt_util, 'now', return_value=datetime(2026, 10, 18, tzinfo=timezone.utc)):
        await press(p, 'read_interactive')
    assert p.session.clock_safety.auto_time_pending
    prior = len(p.wire.auto_gets)
    with pytest.raises(HomeAssistantError):
        await press(p, 'read_clock_configuration')
    assert len(p.wire.auto_gets) == prior and p.session.clock_safety.blocked
    assert state(p, SETTING).attributes['fresh'] is False


@pytest.mark.parametrize('version', ['2026.9.1', '2026.10.0', '2026.11.1'])
async def test_first_get_on_explicit_fresh_link_reads_actual_off_without_replay(adjustable, version):
    p = adjustable
    p.runtime.device_info = replace(p.runtime.device_info, esphome_version=version)
    await connect_ui(p)
    p.wire.echo = OFF
    try:
        await choose(p, 'enabled')
    except HomeAssistantError:
        assert p.session.clock_safety.auto_time_pending
    await p.hass.async_block_till_done()
    await connect_ui(p)
    await press(p, 'read_clock_configuration')
    assert p.wire.auto_events == ['get', 'set', 'disconnect', 'get']
    assert not p.session.clock_safety.blocked and len(p.wire.auto_sets) == 1
    assert state(p, SETTING).state == 'disabled'
    assert state(p, SETTING).attributes['fresh'] is True
    assert state(p, SETTING).attributes['config_result'] == 'configuration_read'


@pytest.mark.parametrize('edge', ['early', 'timeout_close', 'generic_close', 'new_generation',
                                  'intervening_read', 'reload'])
async def test_reconciliation_cannot_use_unproven_epoch(adjustable, edge):
    p = adjustable
    await connect_ui(p)
    p.wire.echo = OFF
    if edge in ('timeout_close', 'generic_close'):
        # timeout (can be synthesized) and error=0 (may only be GATT close).
        p.wire.stop_error = 0x08 if edge == 'timeout_close' else 0
    try:
        await choose(p, 'enabled')
    except HomeAssistantError:
        assert p.session.clock_safety.auto_time_pending
    if not p.session.interactive_session.root.done():
        await p.session.close_interactive()
    await p.hass.async_block_till_done()
    if edge == 'intervening_read':
        from tests.ha.test_unified_sync_runtime import drive
        with patch.object(dt_util, 'now', return_value=datetime(2026, 10, 18, tzinfo=timezone.utc)):
            await drive(asyncio.create_task(press(p, 'read_all')), p)
        assert p.session.clock_safety.auto_time_pending
        assert state(p, SETTING).attributes['fresh'] is False
    elif edge == 'new_generation':
        previous = p.wire
        p.wire = p.api.wire = AutoTimeWire()
        p.wire.auto = previous.auto
    elif edge == 'reload':
        assert await p.hass.config_entries.async_reload(p.watch.entry_id)
        p.session = p.watch.runtime_data
        assert p.session.clock_safety.auto_time_pending
    await connect_ui(p)
    assert p.session.interactive_session.usable
    if edge == 'early':
        p.wire.early_get = True
    with pytest.raises(HomeAssistantError):
        await press(p, 'read_clock_configuration')
    assert p.session.clock_safety.auto_time_pending
    assert state(p, SETTING).attributes['fresh'] is False


@pytest.mark.parametrize('connected,reason,recovers', [
    (False, 0x13, True), (False, 0x08, False), (False, 0, False), (True, 0x13, False),
])
async def test_peer_disconnect_before_cleanup_can_prove_new_epoch(adjustable, connected, reason, recovers):
    p = adjustable
    p.runtime.device_info = replace(p.runtime.device_info, esphome_version='2026.11.1')
    p.wire.stop_error = 0  # The later local DISCONNECT sees an empty slot.
    await connect_ui(p)
    await choose(p, 'enabled')
    await p.hass.async_block_till_done()
    assert p.session.clock_safety.auto_time_pending and len(p.wire.auto_sets) == 1
    owner = await connect_ui(p)
    assert owner.usable
    p.wire.emit(BluetoothDeviceConnectionResponse(
        address=p.wire.auto_sets[0].address, connected=connected, error=reason))
    await owner.closed
    assert owner.cleanup_result == 'success' and owner.close_reason == 'link_lost'
    assert p.session.clock_safety.auto_time_pending
    await connect_ui(p)
    if recovers:
        await press(p, 'read_clock_configuration')
        assert state(p, SETTING).state == 'enabled'
        assert state(p, SETTING).attributes['fresh'] is True
        assert not p.session.clock_safety.blocked
    else:
        with pytest.raises(HomeAssistantError):
            await press(p, 'read_clock_configuration')
        assert p.session.clock_safety.blocked
        assert state(p, SETTING).attributes['fresh'] is False
    assert len(p.wire.auto_sets) == 1


async def test_uncertain_set_retains_matching_proven_teardown(adjustable):
    p = adjustable
    p.wire.stop_error = 0x13
    owner = await connect_ui(p)
    with pytest.raises(HomeAssistantError):
        await choose_after_lost_ack_error(p, fail_cleanup=False)
    await owner.closed
    assert owner.cleanup_result == 'success' and p.session.clock_safety.auto_time_pending
    assert len(p.wire.auto_sets) == 1
    await connect_ui(p)
    await press(p, 'read_clock_configuration')
    assert state(p, SETTING).state == 'enabled'
    assert state(p, SETTING).attributes['fresh'] is True
    assert not p.session.clock_safety.blocked and len(p.wire.auto_sets) == 1


async def test_reload_can_recover_after_operator_obtains_a_confirmed_teardown(adjustable):
    p = adjustable
    await connect_ui(p)
    p.wire.echo = OFF
    try:
        await choose(p, 'enabled')
    except HomeAssistantError:
        assert p.session.clock_safety.auto_time_pending
    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    p.session = p.watch.runtime_data
    await connect_ui(p)
    # Operator deliberately establishes a known boundary; this close is not
    # a read, a SET, or an implicit reconnection.
    await press(p, 'close_interactive')
    assert p.session.clock_safety.auto_time_pending
    assert len(p.wire.auto_gets) == 1
    await p.hass.async_block_till_done()
    await connect_ui(p)
    await press(p, 'read_clock_configuration')
    assert p.wire.auto_events == ['get', 'set', 'disconnect', 'disconnect', 'get']
    assert not p.session.clock_safety.blocked and p.wire.auto_dirty_at_set == [True]
    assert state(p, SETTING).state == 'disabled'


@pytest.mark.parametrize('precondition', ['prior_get', 'unknown_proxy'])
async def test_no_set_without_attributable_baseline_and_supported_proxy(adjustable, precondition):
    p = adjustable
    if precondition == 'unknown_proxy':
        p.runtime.device_info = replace(p.runtime.device_info, esphome_version='unknown')
    owner = await connect_ui(p)
    assert owner.usable and owner.admission is None
    if precondition == 'prior_get':
        with patch.object(dt_util, 'now', return_value=datetime(2026, 10, 18, tzinfo=timezone.utc)):
            await press(p, 'read_interactive')
    assert len(p.wire.auto_gets) == (1 if precondition == 'prior_get' else 0)
    before = len(p.wire.calls)
    with pytest.raises(HomeAssistantError) as error:
        await choose(p, 'enabled')
    assert error.value.translation_key == 'clock_action_failed'
    assert [p.wire.stage(x) for x in p.wire.calls[before:]] == ['disconnect']
    assert owner.root.done() and owner.cleanup_result == 'success' and owner.close_reason == 'read_failed'
    assert not p.session.tasks and not p.session.lock.locked()
    assert not p.wire.auto_sets and not p.session.clock_safety.blocked
    assert not p.session.clock_safety.auto_time_pending


async def test_early_notify_during_subscription_cannot_authorize_baseline(adjustable):
    p = adjustable
    await connect_ui(p)
    p.wire.early_subscription = True
    with pytest.raises(HomeAssistantError):
        await choose(p, 'enabled')
    assert not p.wire.auto_sets and not p.wire.auto_gets
    assert not p.session.clock_safety.blocked


async def test_acknowledged_write_waits_for_joined_cleanup(adjustable):
    p = adjustable
    owner = await connect_ui(p)
    p.wire.hold_at = 'disconnect'
    task = asyncio.create_task(choose(p, 'enabled'))
    try:
        await spin_until(lambda: p.wire.entered.is_set() or task.done())
        assert p.wire.entered.is_set() and not task.done()
        assert owner.phase == 'closing' and not owner.usable
        assert p.session.clock_safety.auto_time_pending and not p.session.auto_time_fresh
        assert p.wire.auto_events == ['get', 'set', 'disconnect']
    finally:
        p.wire.release.set()
        await task
    assert owner.root.done() and owner.cleanup_result == 'success'


@pytest.mark.parametrize('key,new,expected,writes', [
    (SETTING, 'enabled', ON, 1), (SETTING, 'disabled', OFF, 0),
    (MINUTE, 0, OFF[:13] + b'\x00' + OFF[14:], 1),
    (MINUTE, 59, OFF[:13] + b'\x3b' + OFF[14:], 1),
    (MINUTE, 30, OFF, 0),
])
async def test_only_selected_field_is_written_and_read_on_new_link(adjustable, key, new, expected, writes):
    p = adjustable
    assert SETTING in entities(p) and MINUTE in entities(p)
    assert state(p, SETTING).state == 'unknown'
    assert not p.wire.calls
    await connect_ui(p)
    owner = p.session.interactive_session
    before = len([x for x in p.wire.calls if isinstance(x, BluetoothDeviceRequest)])
    select = state(p, SETTING).attributes
    number = state(p, MINUTE).attributes
    assert select['options'] == ['enabled', 'disabled']
    assert (number['min'], number['max'], number['step']) == (0, 59, 1)
    if key == SETTING:
        await choose(p, new)
    else:
        await minute(p, new)
    assert len([x for x in p.wire.calls if isinstance(x, BluetoothDeviceRequest)]) == before + writes
    assert p.session.interactive_session is owner
    assert [bytes(w.data) for w in p.wire.auto_sets] == ([expected] if writes else [])
    assert all(w.response for w in p.wire.auto_sets) and not p.wire.clock_sets
    assert p.session.clock_draft.submitted_count == p.session.clock_draft.att_completed_count == writes
    if writes:
        assert p.wire.auto_events == ['get', 'set', 'disconnect']
        assert p.session.clock_safety.auto_time_pending and owner.root.done()
        assert state(p, SETTING).state == 'disabled'
        assert int(float(state(p, MINUTE).state)) == OFF[13]
        assert state(p, SETTING).attributes['fresh'] is False
        await p.hass.async_block_till_done()
        await connect_ui(p)
        await press(p, 'read_clock_configuration')
        assert p.wire.auto_events == ['get', 'set', 'disconnect', 'get']
        assert len(p.wire.auto_sets) == 1
    else:
        assert p.wire.auto_events == ['get'] and owner.usable
        assert state(p, SETTING).attributes['operation_result'] == 'unchanged'
    assert state(p, SETTING).state == ('disabled' if expected[12] else 'enabled')
    assert int(float(state(p, MINUTE).state)) == expected[13]
    assert state(p, SETTING).attributes['fresh'] is True
    assert state(p, 'automatic_time_adjustment').state == state(p, SETTING).state
    assert not p.session.clock_safety.blocked
    assert p.session.clock_safety.time_effect == 'not_submitted'
    await p.session.close_interactive()


async def test_refuses_disconnected_fractional_and_unknown_baseline(adjustable):
    p = adjustable
    assert SETTING in entities(p) and MINUTE in entities(p)
    with pytest.raises(HomeAssistantError):
        await choose(p, 'enabled')
    assert not p.wire.calls
    await connect_ui(p)
    with pytest.raises((HomeAssistantError, ValueError)):
        await minute(p, 12.5)
    assert not p.wire.auto_gets
    p.wire.auto = OFF[:12] + b'\x81' + OFF[13:]
    with pytest.raises(HomeAssistantError):
        await choose(p, 'enabled')
    assert p.wire.auto_events == ['get', 'disconnect']
    assert not p.session.clock_safety.blocked
    assert state(p, SETTING).state == 'unknown'


@pytest.mark.parametrize('failure', ['mismatch', 'opaque', 'lost_ack'])
async def test_uncertain_write_survives_reload_without_replay_requires_complete_get(adjustable, failure):
    p = adjustable
    assert SETTING in entities(p)
    await connect_ui(p)
    if failure == 'lost_ack':
        p.wire.hold_clock = 'clockset11'
        task = asyncio.create_task(choose(p, 'enabled'))
        await spin_until(lambda: p.wire.entered.is_set() or task.done())
        assert p.wire.entered.is_set()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        p.wire.release_clock()
    else:
        p.wire.echo = OFF if failure == 'mismatch' else ON[:-1] + b'\x56'
        await choose(p, 'enabled')  # ACK only; no guess from matching raw bytes.
    assert len(p.wire.auto_sets) == 1
    assert p.session.clock_safety.blocked and p.session.clock_safety.auto_time_pending
    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    p.session = p.watch.runtime_data
    assert p.session.clock_safety.blocked and p.session.clock_safety.auto_time_pending
    assert len(p.wire.auto_sets) == 1
    await connect_ui(p)
    with pytest.raises(HomeAssistantError):
        await choose(p, 'enabled')
    with pytest.raises(HomeAssistantError):
        await press(p, 'read_clock_configuration')  # Reload did not prove teardown.
    assert p.session.clock_safety.blocked
    await p.hass.async_block_till_done()
    await connect_ui(p)
    await press(p, 'close_interactive')
    await connect_ui(p)
    p.wire.auto = OFF[:-1]
    with pytest.raises(HomeAssistantError):
        await press(p, 'read_clock_configuration')  # Attributable but malformed.
    assert p.session.clock_safety.blocked and len(p.wire.auto_sets) == 1
    assert not p.session.auto_time_fresh
    await p.hass.async_block_till_done()
    await connect_ui(p)
    await press(p, 'close_interactive')
    p.wire.auto = OFF
    await connect_ui(p)
    await press(p, 'read_clock_configuration')
    assert not p.session.clock_safety.blocked and not p.session.clock_safety.auto_time_pending
    assert len(p.wire.auto_sets) == 1 and not p.wire.clock_sets
    assert state(p, SETTING).state == 'disabled'
