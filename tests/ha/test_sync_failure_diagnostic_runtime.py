"""Diagnostic-only records through real HA/services and native parser; wire fake."""
import asyncio
from unittest.mock import patch

import pytest
from aioesphomeapi.api_pb2 import BluetoothDeviceConnectionResponse, BluetoothGATTGetServicesResponse
from homeassistant.exceptions import HomeAssistantError

from tests.ha.test_native_alarm_runtime import native, spin_until
from tests.ha.test_unified_sync_runtime import unified, armed, assert_clean, GROUPS, QUERIES
from tests.ha.test_auto_unified_admission_runtime import producer, admission
from tests.ha.test_auto_unified_runtime import select_mode, finished

LOGGER = 'custom_components.casio_abl100.native_sync'
CANARY = 'PRIVATE_DIAGNOSTIC_EXCEPTION_CANARY'


def records(caplog):
    return [r for r in caplog.records if r.name == LOGGER]


def check(caplog, stage, kind='error', status='unknown', cleanup='success'):
    rows = records(caplog)
    assert len(rows) == 1, 'Missing single sanitized native failure diagnostic'
    assert rows[0].getMessage() == (
        f'Unified read failed: stage={stage} kind={kind} native_status={status} cleanup={cleanup}')
    assert rows[0].exc_info is None and rows[0].stack_info is None
    assert CANARY not in caplog.text


@pytest.mark.parametrize('wire_stage,stage', [('connect', 'connect'), ('services', 'services'),
    ('notify61', 'alarms'), ('get15', 'alarms'), ('step', 'steps'), ('get13', 'basic_settings'),
    ('get18', 'timer'), ('disconnect', 'cleanup')])
async def test_public_failure_reports_boundary_without_changing_cleanup(unified, caplog, wire_stage, stage):
    unified.wire.failure_stage = wire_stage
    unified.wire.failure = RuntimeError(CANARY)
    if wire_stage == 'connect':
        # Real APIConnection sends before registering. The inherited immediate
        # reply fake registers first, so roll back only its synthetic send fault.
        original = unified.wire.send_message_callback_response
        def submit(request, callback, types):
            before = set(unified.wire.handlers)
            try:
                return original(request, callback, types)
            except BaseException:
                unified.wire.handlers.intersection_update(before)
                raise
        unified.wire.send_message_callback_response = submit
    task = await armed(unified)
    unified.wire.raw()
    with pytest.raises(HomeAssistantError) as caught:
        await task
    assert caught.value.__cause__ is unified.wire.failure
    check(caplog, stage, cleanup='failed' if stage == 'cleanup' else 'success')
    assert sum(unified.wire.stage(x) == 'connect' for x in unified.wire.calls) == 1
    assert sum(unified.wire.stage(x) == 'disconnect' for x in unified.wire.calls) == 1
    assert_clean(unified)


async def test_original_callback_status_survives_error_zero_cleanup_automatic(producer, caplog):
    p = producer
    original = p.wire.responses
    def responses(request):
        if p.wire.stage(request) == 'connect':
            return [BluetoothDeviceConnectionResponse(address=request.address, connected=False, error=133)]
        return original(request)
    p.wire.responses = responses
    await select_mode(p)
    p.wire.raw()
    await finished(p)
    check(caplog, 'connect', status=133)
    assert [p.wire.stage(x) for x in p.wire.calls] == ['connect', 'disconnect']
    assert p.session.sync_result == 'failed' and p.session.sync_cleanup_result == 'success'


@pytest.mark.parametrize('variant,status', [('absent', 'unknown'), ('zero', 0)])
async def test_callback_absence_is_not_native_zero(unified, caplog, variant, status):
    original = unified.wire.responses
    def responses(request):
        if unified.wire.stage(request) == 'connect':
            if variant == 'absent':
                raise TimeoutError(CANARY)
            return [BluetoothDeviceConnectionResponse(address=request.address, connected=False, error=0)]
        return original(request)
    unified.wire.responses = responses
    original_submit = unified.wire.send_message_callback_response
    def submit(request, callback, types):
        before = set(unified.wire.handlers)
        try:
            return original_submit(request, callback, types)
        except BaseException:
            unified.wire.handlers.intersection_update(before)
            raise
    unified.wire.send_message_callback_response = submit
    task = await armed(unified)
    unified.wire.raw()
    with pytest.raises(HomeAssistantError):
        await task
    check(caplog, 'connect', kind='timeout' if variant == 'absent' else 'error', status=status)
    assert_clean(unified)


async def test_metadata_rejection_is_distinct_from_service_error(unified, caplog):
    original = unified.wire.responses
    def responses(request):
        result = original(request)
        if unified.wire.stage(request) == 'services':
            for response in result:
                if isinstance(response, BluetoothGATTGetServicesResponse):
                    response.ClearField('services')
        return result
    unified.wire.responses = responses
    task = await armed(unified)
    unified.wire.raw()
    with pytest.raises(HomeAssistantError):
        await task
    check(caplog, 'metadata', kind='invalid_data')
    assert_clean(unified)


@pytest.mark.parametrize('variant', ['malformed', 'timeout', 'backend_cancel', 'cleanup_fault'])
async def test_query_failure_keeps_original_kind_and_independent_cleanup(unified, caplog, variant):
    if variant == 'malformed':
        unified.wire.frames[b'\x15'] = b'\x15'
    else:
        unified.wire.failure_stage = 'get15'
        unified.wire.failure = (asyncio.CancelledError(CANARY) if variant == 'backend_cancel'
                               else TimeoutError(CANARY))
    if variant == 'cleanup_fault':
        def fail(stage, request):
            if stage == 'disconnect':
                raise RuntimeError(CANARY)
        unified.wire.before = fail
    task = await armed(unified)
    unified.wire.raw()
    with pytest.raises(HomeAssistantError):
        await task
    check(caplog, 'alarms', kind={'malformed': 'invalid_data', 'backend_cancel': 'cancelled'}.get(variant, 'timeout'),
          cleanup='failed' if variant == 'cleanup_fault' else 'success')
    assert not task.cancelling()
    assert_clean(unified)


async def test_success_has_no_failure_record_and_next_refusal_has_no_stale_status(producer, caplog):
    p = producer
    await p.session.read_all(admission=admission(p))
    assert not records(caplog)
    assert p.session.sync_group_results == dict.fromkeys(GROUPS, 'success')
    assert [bytes(x.data) for x in p.wire.calls if hasattr(x, 'data') and p.wire.stage(x).startswith(('get', 'step'))] == list(QUERIES)
    assert sum(p.wire.stage(x) == 'connect' for x in p.wire.calls) == 1
    before = len(p.wire.calls)
    with pytest.raises(HomeAssistantError):
        await p.session.read_all(admission=object())
    check(caplog, 'admission', kind='invalid_data', cleanup='not_attempted')
    assert len(p.wire.calls) == before and p.session.timer_fresh


async def test_selection_refusal_is_sanitized_and_has_no_io(unified, caplog):
    with patch('custom_components.casio_abl100.native_sync.select_proxy', side_effect=ValueError(CANARY)):
        with pytest.raises(HomeAssistantError):
            await unified.session.read_all()
    check(caplog, 'selection', kind='invalid_data', cleanup='not_attempted')
    assert not unified.wire.calls
    assert_clean(unified)


async def test_caller_cancellation_remains_cancellation(unified, caplog):
    unified.wire.hold_at = 'response'
    task = asyncio.create_task(unified.session.read_all())
    await spin_until(lambda: unified.session.sync_phase == 'waiting')
    unified.wire.raw()
    await spin_until(lambda: unified.wire.entered.is_set())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    check(caplog, 'alarms', kind='cancelled')
    assert unified.session.sync_result == 'cancelled'
    assert_clean(unified)


@pytest.mark.parametrize('logger_error', [RuntimeError, asyncio.CancelledError], ids=['error', 'cancelled'])
async def test_logging_failure_cannot_replace_public_exception(unified, logger_error):
    unified.wire.failure_stage = 'get15'
    unified.wire.failure = RuntimeError(CANARY)
    task = await armed(unified)
    with patch('logging.Logger.warning', side_effect=logger_error(CANARY)):
        unified.wire.raw()
        with pytest.raises(HomeAssistantError) as caught:
            await task
    assert caught.value.__cause__ is unified.wire.failure
    assert_clean(unified)


async def test_cancellation_during_successful_cleanup_is_not_timer_failure(unified, caplog):
    unified.wire.hold_at = 'disconnect'
    task = asyncio.create_task(unified.session.read_all())
    await spin_until(lambda: unified.session.sync_phase == 'waiting')
    unified.wire.raw()
    await spin_until(lambda: unified.wire.entered.is_set())
    task.cancel()
    unified.wire.release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    check(caplog, 'cleanup', kind='cancelled')
    assert unified.session.sync_group_results == dict.fromkeys(GROUPS, 'success')
    assert_clean(unified)


async def test_late_callback_cannot_poison_next_invocation(unified, caplog):
    callbacks = []
    original = unified.wire.send_message_callback_response
    def submit(request, callback, types):
        if unified.wire.stage(request) == 'connect':
            callbacks.append(callback)
        return original(request, callback, types)
    unified.wire.send_message_callback_response = submit
    unified.wire.failure_stage = 'get15'
    task = await armed(unified)
    unified.wire.raw()
    with pytest.raises(HomeAssistantError):
        await task
    check(caplog, 'alarms')
    caplog.clear()
    # Late result reaches the old closure, never a new reader's diagnostic.
    callbacks[0](BluetoothDeviceConnectionResponse(address=unified.wire.calls[0].address,
                                                  connected=False, error=133))
    unified.wire.failure_stage = 'services'
    task = await armed(unified)
    unified.wire.raw()
    with pytest.raises(HomeAssistantError):
        await task
    check(caplog, 'services')
    assert_clean(unified)


async def test_actual_vendor_connect_timeout_freezes_before_internal_cleanup(unified, caplog):
    loop = asyncio.get_running_loop()
    original_call_at = loop.call_at
    def call_at(when, callback, *args, **kwargs):
        if getattr(callback, '__name__', '') == 'handle_timeout' and 29 < when - loop.time() <= 30:
            when = loop.time() + .01
        return original_call_at(when, callback, *args, **kwargs)
    original = unified.wire.responses
    unified.wire.responses = lambda request: [] if unified.wire.stage(request) == 'connect' else original(request)
    with patch.object(loop, 'call_at', call_at):
        task = await armed(unified)
        unified.wire.raw()
        with pytest.raises(HomeAssistantError):
            await task
    check(caplog, 'connect', kind='timeout')
    assert sum(unified.wire.stage(x) == 'connect' for x in unified.wire.calls) == 1
    assert_clean(unified)
