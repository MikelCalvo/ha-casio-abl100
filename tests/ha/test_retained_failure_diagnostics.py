"""Offline retained-controller diagnostics; no device or API execution."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from aioesphomeapi.core import BluetoothConnectionParamsAPIError, TimeoutAPIError
from homeassistant.exceptions import HomeAssistantError

from custom_components.casio_abl100 import WatchSession
from custom_components.casio_abl100.diagnostics import async_get_config_entry_diagnostics
from custom_components.casio_abl100.native_interactive import NativeInteractiveSession, _NativeFault


CANARY = 'PRIVATE_ADDRESS_AA:BB:CC:DD:EE:FF_DESIRED_09:30_CREDENTIAL'
KEYS = {'state', 'source', 'exception_class', 'exception_code', 'failure_phase', 'native_stage', 'native_status'}


def setup_controller():
    manager = WatchSession(SimpleNamespace(), 'AA:BB:CC:DD:EE:FF')
    controller = NativeInteractiveSession(manager)
    manager.interactive_session = controller
    return manager, controller


async def project(manager):
    result = await async_get_config_entry_diagnostics(None, SimpleNamespace(runtime_data=manager))
    assert CANARY not in json.dumps(result), 'private diagnostic content escaped'
    assert set(result['interactive_failure']) == KEYS
    return result['interactive_failure']


@pytest.mark.asyncio
async def test_no_exception_is_not_a_connection_failure():
    manager, controller = setup_controller()
    assert await project(manager) == dict(state='no_exception', source=None,
        exception_class=None, exception_code=None, failure_phase='unknown', native_stage=None, native_status=None)
    assert controller.failure is None


@pytest.mark.asyncio
@pytest.mark.parametrize('factory,expected', [
    (RuntimeError, 'RuntimeError'), (ValueError, 'ValueError'),
    (TimeoutError, 'TimeoutError'), (asyncio.CancelledError, 'CancelledError'),
    (HomeAssistantError, 'HomeAssistantError'), (TimeoutAPIError, 'TimeoutAPIError'),
], ids=['runtime', 'value', 'timeout', 'cancelled', 'ha', 'api-timeout'])
async def test_retained_exception_is_exact_class_only_and_never_formatted(factory, expected):
    manager, controller = setup_controller()
    error = factory(CANARY)
    error.private = CANARY
    error.__cause__ = ValueError(CANARY)
    error.add_note(CANARY)
    controller.failure = error
    controller.phase = 'closed'
    controller.close_reason = 'connect_failed'
    before = (error.args, error.__traceback__, error.__cause__, error.__notes__[:], dict(error.__dict__))
    result = await project(manager)
    assert result == dict(state='retained_exception', source='native_interactive.failure',
        exception_class=expected, exception_code=None, failure_phase='unknown', native_stage=None, native_status=None)
    assert controller.failure is error
    assert (error.args, error.__traceback__, error.__cause__, error.__notes__, error.__dict__) == before
    assert controller.phase == 'closed' and controller.close_reason == 'connect_failed'
    assert not manager.tasks and controller.root is None


@pytest.mark.asyncio
async def test_unknown_dynamic_class_and_traceback_filename_are_withheld():
    manager, controller = setup_controller()
    calls = []
    def forbidden(self):
        calls.append(True)
        raise AssertionError('exception formatting forbidden')
    unknown = type(CANARY, (RuntimeError,), {'__str__': forbidden, '__repr__': forbidden})
    namespace = {'error': unknown(CANARY)}
    try:
        exec(compile('raise error', '/private/' + CANARY + '.py', 'exec'), namespace)
    except BaseException as error:
        controller.failure = error
    retained = controller.failure
    traceback = retained.__traceback__
    result = await project(manager)
    assert result['state'] == 'unknown_cause' and result['exception_class'] == 'other'
    assert result['failure_phase'] == 'unknown'
    assert controller.failure is retained and retained.__traceback__ is traceback
    assert not calls


@pytest.mark.asyncio
@pytest.mark.parametrize('status,expected', [(7, 7), (0, 0), (True, None), (2**40, None), (CANARY, None)],
                         ids=['status', 'zero', 'boolean', 'overflow', 'text'])
async def test_native_status_only_from_exact_typed_fault(status, expected):
    manager, controller = setup_controller()
    controller.native_fault = _NativeFault('primary_notify', status)
    controller.failure = asyncio.CancelledError(CANARY)
    result = await project(manager)
    assert result == dict(state='native_link_loss', source='native_interactive.native_fault',
        exception_class='CancelledError', exception_code=None, failure_phase='unknown',
        native_stage='primary_notify', native_status=expected)


@pytest.mark.asyncio
async def test_untyped_fault_and_exception_numeric_text_cannot_supply_status():
    manager, controller = setup_controller()
    controller.failure = BluetoothConnectionParamsAPIError(0xAABBCCDDEEFF, 7)
    controller.native_fault = SimpleNamespace(stage=CANARY, status=7)
    result = await project(manager)
    assert result['exception_class'] == 'BluetoothConnectionParamsAPIError'
    assert result['native_status'] is None and result['native_stage'] is None
    controller.native_fault = _NativeFault(CANARY, 7)
    result = await project(manager)
    assert result['native_stage'] == 'unknown' and result['native_status'] == 7


@pytest.mark.asyncio
async def test_borrowed_controller_is_not_reported_for_another_entry():
    manager, controller = setup_controller()
    controller.failure = RuntimeError(CANARY)
    other = WatchSession(SimpleNamespace(), '11:22:33:44:55:66')
    other.interactive_session = controller
    assert (await project(other))['state'] == 'no_controller'


@pytest.mark.asyncio
async def test_real_root_retains_failure_through_closed_without_diagnostic_io():
    manager, controller = setup_controller()
    manager._schedule_alarm_delivery = lambda: None
    controller.root = asyncio.current_task()
    original = ValueError(CANARY)
    with patch('custom_components.casio_abl100.native_interactive.bluetooth.async_ble_device_from_address',
               side_effect=original) as lookup:
        await controller._run()
    assert lookup.call_count == 1
    assert controller.phase == 'closed' and controller.failure is original
    assert controller.close_reason == 'connect_failed'
    before = dict(controller.__dict__)
    result = await project(manager)
    assert result['exception_class'] == 'ValueError' and result['failure_phase'] == 'unknown'
    assert controller.__dict__ == before and not manager.tasks
