"""Retained observations through real HA objects; no external IO or setup."""
import asyncio
import json
from unittest.mock import patch

import pytest
from aioesphomeapi.core import BluetoothGATTAPIError
from aioesphomeapi.model import BluetoothGATTError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.casio_abl100 import WatchSession
from custom_components.casio_abl100.diagnostics import async_get_config_entry_diagnostics
from custom_components.casio_abl100.native_interactive import NativeInteractiveSession, _NativeFault
from custom_components.casio_abl100.transport import ReadError

CANARY = 'SYNTHETIC_PRIVATE_CLOCK_GATT_CANARY'
KEYS = {'state', 'source', 'exception_class', 'exception_code',
        'failure_phase', 'native_stage', 'native_status'}
READ_CODES = [
    ('Invalid unified response', 'unified_response_rejected'),
    ('Invalid unified phase', 'unified_phase_invalid'),
    ('Invalid unified framing', 'unified_framing_invalid'),
]


def pair(hass):
    entry = MockConfigEntry(domain='casio_abl100', data={})
    manager = WatchSession(hass, 'AA:BB:CC:DD:EE:FF')
    entry.runtime_data = manager
    controller = NativeInteractiveSession(manager)
    manager.interactive_session = controller
    return entry, manager, controller


async def project(hass, entry):
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert CANARY not in json.dumps(result), 'private projection content escaped'
    assert set(result['interactive_failure']) == KEYS
    return result['interactive_failure']


def gatt(record):
    # The real constructor formats producer fields. Replace its retained record
    # only for malformed-record cases, without formatting untrusted payloads.
    error = BluetoothGATTAPIError(BluetoothGATTError(address=0xAABBCCDDEEFF, handle=61, error=7))
    error.error = record
    error.args = (CANARY,)
    return error


@pytest.mark.parametrize('message,code', READ_CODES, ids=[c for _, c in READ_CODES])
async def test_exact_read_literals(hass, message, code):
    entry, manager, controller = pair(hass)
    controller.failure = ReadError(message)
    result = await project(hass, entry)
    assert result['exception_code'] == code
    assert result['exception_class'] == 'ReadError'
    assert result['state'] == 'retained_exception'
    assert result['failure_phase'] == 'unknown'
    assert result['native_stage'] is None and result['native_status'] is None


class StringSubclass(str):
    def __hash__(self):
        raise AssertionError('untrusted string hashing')


@pytest.mark.parametrize('args', [(), (CANARY,), ('Invalid unified response', CANARY),
    (None,), (1,), (StringSubclass('Invalid unified response'),),
    ('Invalid unified response ',), ('invalid unified response',)],
    ids=['empty', 'private', 'multiple', 'none', 'int', 'subclass', 'suffix', 'case'])
async def test_read_args_rejected(hass, args):
    entry, _, controller = pair(hass)
    controller.failure = ReadError(*args)
    assert (await project(hass, entry))['exception_code'] is None


@pytest.mark.parametrize('status', [0, 7, -(2**31), 2**31 - 1],
                         ids=['zero', 'seven', 'lower', 'upper'])
async def test_typed_gatt_scalar(hass, status):
    entry, _, controller = pair(hass)
    controller.failure = gatt(BluetoothGATTError(address=0xAABBCCDDEEFF, handle=61, error=status))
    result = await project(hass, entry)
    assert result['exception_code'] == 'native_gatt_error'
    assert result['native_status'] == status
    assert result['native_stage'] is None and result['failure_phase'] == 'unknown'
    assert result['state'] == 'retained_exception'
    assert result['exception_class'] == 'BluetoothGATTAPIError'


@pytest.mark.parametrize('status', [True, -(2**31)-1, 2**31, 7.0, CANARY, None],
                         ids=['bool', 'underflow', 'overflow', 'float', 'text', 'none'])
async def test_typed_gatt_invalid_scalar(hass, status):
    entry, _, controller = pair(hass)
    record = BluetoothGATTError()
    object.__setattr__(record, 'error', status)
    controller.failure = gatt(record)
    result = await project(hass, entry)
    assert result['native_status'] is None and result['exception_code'] is None


@pytest.mark.parametrize('variant', ['none', 'duck', 'record-subclass', 'alias'])
async def test_gatt_record_exact_identity(hass, variant):
    calls = []
    class Duck:
        def __getattribute__(self, name):
            calls.append(name)
            raise AssertionError('untrusted record inspected')
    class Child(BluetoothGATTError):
        def __getattribute__(self, name):
            calls.append(name)
            raise AssertionError('subclass record inspected')
    class Alias(type):
        def __eq__(cls, other):
            calls.append('eq')
            return True
        def __hash__(cls):
            calls.append('hash')
            return hash(BluetoothGATTError)
    class Impostor(Duck, metaclass=Alias):
        pass
    record = {'none': None, 'duck': Duck(), 'record-subclass': object.__new__(Child), 'alias': Impostor()}[variant]
    entry, _, controller = pair(hass)
    controller.failure = gatt(record)
    result = await project(hass, entry)
    assert result['native_status'] is None and result['exception_code'] is None
    assert not calls


@pytest.mark.parametrize('base', [ReadError, BluetoothGATTAPIError], ids=['read', 'gatt'])
async def test_unknown_exception_subclasses_are_not_inspected(hass, base):
    calls = []
    class Alias(type):
        def __eq__(cls, other):
            calls.append('eq')
            return True
        def __hash__(cls):
            calls.append('hash')
            return hash(base)
    class Child(base, metaclass=Alias):
        def __getattribute__(self, name):
            calls.append(name)
            raise AssertionError('untrusted exception inspected')
    error = BaseException.__new__(Child)
    BaseException.__init__(error, CANARY)
    entry, _, controller = pair(hass)
    controller.failure = error
    result = await project(hass, entry)
    assert result['state'] == 'unknown_cause' and result['exception_class'] == 'other'
    assert result['exception_code'] is None and not calls


@pytest.mark.parametrize('stage,status,expected', [('get15_wait', 9, 9),
    ('connect_callback', 0, 0), ('unknown', True, None)],
    ids=['native-link', 'initial-zero', 'invalid-native-status'])
async def test_native_fault_wins_but_gatt_code_survives(hass, stage, status, expected):
    entry, _, controller = pair(hass)
    controller.failure = gatt(BluetoothGATTError(error=7))
    controller.native_fault = _NativeFault(stage, status)
    result = await project(hass, entry)
    assert result['exception_code'] == 'native_gatt_error'
    assert result['native_status'] == expected
    assert result['native_stage'] == stage
    assert result['source'] == 'native_interactive.native_fault'
    assert result['failure_phase'] == ('connecting' if stage == 'connect_callback' else 'unknown')
    assert result['state'] == ('native_connect_unconfirmed' if stage == 'connect_callback' else 'native_link_loss')


async def test_independent_controllers_nonmutation_and_no_operations(hass):
    first, manager, controller = pair(hass)
    second, other, other_controller = pair(hass)
    record = BluetoothGATTError(error=7)
    error = gatt(record)
    error.__cause__ = ReadError(CANARY)
    error.add_note(CANARY)
    controller.failure = error
    other_controller.failure = ReadError('Invalid unified framing')
    before = (dict(manager.__dict__), dict(controller.__dict__), dict(error.__dict__), error.args)
    calls = []
    def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError('operational access forbidden')
    with patch.object(NativeInteractiveSession, 'active', property(forbidden)), \
         patch.object(NativeInteractiveSession, 'usable', property(forbidden)), \
         patch.object(NativeInteractiveSession, 'publish', forbidden), \
         patch.object(NativeInteractiveSession, 'start', forbidden), \
         patch.object(asyncio, 'create_task', forbidden):
        one = await project(hass, first)
        two = await project(hass, second)
    assert one['exception_code'] == 'native_gatt_error'
    assert two['exception_code'] == 'unified_framing_invalid'
    assert (manager.__dict__, controller.__dict__, error.__dict__, error.args) == before
    assert controller.failure is error and error.error is record
    assert not calls and not manager.tasks and not other.tasks
    assert controller.root is None and other_controller.root is None
    other.interactive_session = controller
    assert (await project(hass, second))['state'] == 'no_controller'
