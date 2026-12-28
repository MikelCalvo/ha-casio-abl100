"""Real HA services and installed native callbacks; only wire IO is synthetic."""
import asyncio

import pytest
from aioesphomeapi.api_pb2 import BluetoothDeviceConnectionResponse, BluetoothDeviceRequest
from homeassistant.exceptions import HomeAssistantError

from custom_components.casio_abl100.diagnostics import async_get_config_entry_diagnostics
from tests.ha.test_native_alarm_runtime import native, TARGET, spin_until  # noqa: F401
from tests.ha.test_unified_sync_runtime import unified, drive, assert_clean, GROUPS, QUERIES  # noqa: F401
from tests.ha.test_native_interactive_ui_runtime import connect_ui, press, status, pristine
from tests.ha.test_first_native_fault_runtime import AUTOMATIC_IDLE, cleanup_count, queries, FAULT_KEYS, OLD_KEYS


def initial_replies(w, codes, *, positive=False):
    ordinary = w.responses
    def responses(request):
        if isinstance(request, BluetoothDeviceRequest) and int(request.request_type) != 1:
            replies = [BluetoothDeviceConnectionResponse(address=TARGET, connected=False, error=code) for code in codes]
            if positive:
                replies.append(BluetoothDeviceConnectionResponse(address=TARGET, connected=True, error=0))
            return replies
        return ordinary(request)
    w.responses = responses


async def diagnostic(p, code):
    attrs = status(p)['attributes']
    assert set(attrs) == OLD_KEYS | FAULT_KEYS | AUTOMATIC_IDLE.keys() | {'friendly_name', 'icon'}
    assert {key: attrs[key] for key in AUTOMATIC_IDLE} == AUTOMATIC_IDLE
    assert {key: attrs[key] for key in FAULT_KEYS} == dict(
        failure_kind='native_connect_unconfirmed', failure_stage='connect_callback', native_status=code)
    result = (await async_get_config_entry_diagnostics(p.hass, p.watch))['interactive_failure']
    assert result == dict(state='native_connect_unconfirmed', source='native_interactive.native_fault',
        exception_class='RuntimeError', exception_code='native_connection_unconfirmed',
        failure_phase='connecting', native_stage='connect_callback', native_status=code)


@pytest.mark.parametrize('code', [0, 8, 19, -2147483648, 2147483647])
@pytest.mark.parametrize('cleanup_fault', [False, True])
async def test_initial_negative_callback_preserves_public_failure_and_first_observation(unified, code, cleanup_fault):
    p, w = unified, unified.wire
    initial_replies(w, [code, 19])
    if cleanup_fault:
        w.failure_stage = 'disconnect'
    caller = asyncio.create_task(press(p, 'connect_interactive'))
    with pytest.raises(HomeAssistantError) as caught:
        await drive(caller, p)
    assert caught.value.translation_key == 'interactive_connect_failed'
    await p.hass.async_block_till_done()
    c = p.session.interactive_session
    # Operational oracle precedes the independent diagnostic oracle.
    assert [w.stage(request) for request in w.calls] == ['connect', 'disconnect']
    assert queries(w) == [] and cleanup_count(w) == 1
    assert c.phase == 'closed' and c.close_reason == 'connect_failed'
    assert c.cleanup_result == ('failed' if cleanup_fault else 'success')
    assert c.group_results == dict.fromkeys(GROUPS, 'not_attempted')
    assert c.operation_result == 'never' and c.root.done() and not c.usable
    assert type(c.failure) is RuntimeError and c.failure.args == ('Native connection not confirmed',)
    assert p.session.alarm_snapshot is None and p.session.alarm_last_sync is None
    assert_clean(p)
    await diagnostic(p, code)
    frozen = c.native_fault
    c.reader.observe_link(False, 0)
    c.reader.observe_link(True, 0)
    assert c.native_fault is frozen
    await diagnostic(p, code)


async def test_later_positive_callback_preserves_successful_connect_read_close(unified):
    p, w = unified, unified.wire
    initial_replies(w, [8], positive=True)
    c = await connect_ui(p)
    assert c.usable and c.failure is None
    await press(p, 'read_interactive')
    assert queries(w) == list(QUERIES) and c.group_results == dict.fromkeys(GROUPS, 'success')
    await press(p, 'close_interactive')
    await p.hass.async_block_till_done()
    assert c.close_reason == 'explicit_close' and c.cleanup_result == 'success'
    assert cleanup_count(w) == 1 and c.root.done()
    assert_clean(p)
    attrs = status(p)['attributes']
    assert attrs['failure_kind'] == 'native_connect_unconfirmed' and attrs['native_status'] == 8
    result = (await async_get_config_entry_diagnostics(p.hass, p.watch))['interactive_failure']
    assert result['failure_phase'] == 'connecting' and result['exception_class'] == 'CancelledError'


@pytest.mark.parametrize('reset', ['successor', 'reload'])
async def test_initial_observation_resets_for_new_controller(unified, reset):
    p, w = unified, unified.wire
    ordinary = w.responses
    initial_replies(w, [19])
    with pytest.raises(HomeAssistantError):
        await drive(asyncio.create_task(press(p, 'connect_interactive')), p)
    old = p.session.interactive_session
    await diagnostic(p, 19)
    w.responses = ordinary
    if reset == 'reload':
        assert await p.hass.config_entries.async_reload(p.watch.entry_id)
        await p.hass.async_block_till_done()
        p.session = p.watch.runtime_data
        pristine(status(p))
        assert p.session.interactive_session is None
    else:
        newer = await connect_ui(p)
        assert newer is not old and newer.native_fault is None and newer.usable
        old.reader.observe_link(False, 8)
        assert newer.native_fault is None
        await press(p, 'close_interactive')
    assert_clean(p)


@pytest.mark.parametrize('reason', ['explicit_close', 'caller_cancelled'])
async def test_prior_close_or_cancellation_while_initial_callback_pending_is_not_fault(unified, reason):
    p, w = unified, unified.wire
    ordinary = w.responses
    def hold(request):
        if isinstance(request, BluetoothDeviceRequest) and int(request.request_type) != 1:
            w.entered.set()
            return []
        return ordinary(request)
    w.responses = hold
    caller = asyncio.create_task(press(p, 'connect_interactive'))
    for _ in range(1000):
        if w.entered.is_set():
            break
        w.raw()
        await asyncio.sleep(0)
    assert w.entered.is_set()
    c = p.session.interactive_session
    if reason == 'caller_cancelled':
        caller.cancel()
        closer = None
    else:
        closer = asyncio.create_task(press(p, 'close_interactive'))
    await spin_until(lambda: c.close_reason == reason)
    w.emit(BluetoothDeviceConnectionResponse(address=TARGET, connected=False, error=19))
    if closer is not None:
        await closer
    with pytest.raises(asyncio.CancelledError if reason == 'caller_cancelled' else HomeAssistantError):
        await caller
    await p.hass.async_block_till_done()
    assert c.native_fault is None and c.close_reason == reason and c.root.done()
    # Cancellation during acquisition also exercises vendor-internal release.
    assert queries(w) == [] and cleanup_count(w) == 2
    assert_clean(p)
