"""Offline fixed-enum projection through the real diagnostics callback."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from custom_components.casio_abl100 import WatchSession
from custom_components.casio_abl100.diagnostics import async_get_config_entry_diagnostics
from custom_components.casio_abl100.native_interactive import NativeInteractiveSession, _NativeFault
from custom_components.casio_abl100.protocol import ProtocolError
from custom_components.casio_abl100.transport import ReadError


CANARY = 'PRIVATE_RETAINED_ERROR_ADDRESS_CREDENTIAL_09:30'
MAPPINGS = [
    ('Native connection not confirmed', 'native_connection_unconfirmed'),
    ('Native proxy generation changed', 'reader_guard_revoked'),
    ('Native API generation unavailable', 'api_generation_unavailable'),
    ('Native operation no longer active', 'api_operation_inactive'),
    ('Native wait invalidated', 'native_wait_invalidated'),
    ('Native link unavailable', 'adapter_link_unavailable'),
    ('Unified link closing', 'unified_link_closing'),
]
KEYS = {'state', 'source', 'exception_class', 'exception_code',
        'failure_phase', 'native_stage', 'native_status'}


def controller_pair():
    manager = WatchSession(SimpleNamespace(), 'AA:BB:CC:DD:EE:FF')
    controller = NativeInteractiveSession(manager)
    manager.interactive_session = controller
    return manager, controller


async def project(manager):
    result = await async_get_config_entry_diagnostics(None, SimpleNamespace(runtime_data=manager))
    assert CANARY not in json.dumps(result), 'private content escaped'
    return result['interactive_failure']


@pytest.mark.asyncio
@pytest.mark.parametrize('factory,label', [(ReadError, 'ReadError'), (ProtocolError, 'ProtocolError')],
                         ids=['owned-read', 'owned-protocol'])
async def test_exact_owned_types_receive_fixed_labels(factory, label):
    manager, controller = controller_pair()
    controller.failure = factory(CANARY)
    result = await project(manager)
    assert result['exception_class'] == label
    assert result['state'] == 'retained_exception'
    assert result['exception_code'] is None
    assert result['failure_phase'] == 'unknown'


@pytest.mark.asyncio
@pytest.mark.parametrize('message,code', MAPPINGS, ids=[code for _, code in MAPPINGS])
async def test_exact_retained_runtime_literal_receives_code(message, code):
    manager, controller = controller_pair()
    controller.failure = RuntimeError(message)
    result = await project(manager)
    assert result.get('exception_code') == code
    assert result['exception_class'] == 'RuntimeError'
    assert result['failure_phase'] == 'unknown'
    assert set(result) == KEYS


class PrivateString(str):
    def __hash__(self):
        raise AssertionError('untrusted string hashing forbidden')

    def __eq__(self, other):
        raise AssertionError('untrusted string comparison forbidden')


@pytest.mark.asyncio
@pytest.mark.parametrize('args', [(), ('Native connection not confirmed', CANARY),
    (None,), (7,), (object(),), (PrivateString('Native connection not confirmed'),),
    (CANARY,), ('Native connection not confirmed ',), ('native connection not confirmed',)],
    ids=['empty', 'multiple', 'none', 'number', 'object', 'string-subclass',
         'private', 'suffix', 'case'])
async def test_nonexact_or_malformed_runtime_args_have_no_code(args):
    manager, controller = controller_pair()
    controller.failure = RuntimeError(*args)
    result = await project(manager)
    assert 'exception_code' in result
    assert result['exception_code'] is None


@pytest.mark.asyncio
@pytest.mark.parametrize('base', [RuntimeError, ReadError, ProtocolError],
                         ids=['runtime-subclass', 'read-subclass', 'protocol-subclass'])
async def test_subclasses_are_unknown_without_reading_or_formatting(base):
    calls = []
    def forbidden(self, *args):
        calls.append(True)
        raise AssertionError('untrusted exception inspected')
    unknown = type(CANARY, (base,), {'__str__': forbidden, '__repr__': forbidden,
                                   '__getattribute__': forbidden})
    manager, controller = controller_pair()
    controller.failure = unknown('Native connection not confirmed')
    result = await project(manager)
    assert result['exception_class'] == 'other'
    assert result['state'] == 'unknown_cause'
    assert result['exception_code'] is None
    assert not calls


@pytest.mark.asyncio
@pytest.mark.parametrize('target', [ReadError, ProtocolError, RuntimeError],
                         ids=['alias-read', 'alias-protocol', 'alias-runtime'])
async def test_unknown_metaclass_cannot_impersonate_an_exact_known_type(target):
    calls = []

    class Alias(type):
        def __hash__(cls):
            calls.append('hash')
            return hash(target)

        def __eq__(cls, other):
            calls.append('eq')
            return other is target

    class Unlisted(Exception, metaclass=Alias):
        pass

    manager, controller = controller_pair()
    error = Unlisted(CANARY)
    controller.failure = error
    before = dict(controller.__dict__)
    result = await project(manager)
    assert type(error) is not target
    assert result['exception_class'] == 'other'
    assert result['state'] == 'unknown_cause'
    assert result['exception_code'] is None
    assert not calls
    assert controller.__dict__ == before
    assert not manager.tasks and controller.root is None


@pytest.mark.asyncio
async def test_unknown_unhashable_type_is_withheld_without_hashing():
    class Unhashable(type):
        def __hash__(cls):
            raise TypeError('unknown type hashing forbidden')

    class Unlisted(Exception, metaclass=Unhashable):
        pass

    manager, controller = controller_pair()
    controller.failure = Unlisted(CANARY)
    result = await project(manager)
    assert result['exception_class'] == 'other'
    assert result['state'] == 'unknown_cause'
    assert result['exception_code'] is None
    assert not manager.tasks and controller.root is None


@pytest.mark.asyncio
async def test_matching_message_on_other_exact_type_is_not_a_runtime_code():
    manager, controller = controller_pair()
    controller.failure = ValueError('Native connection not confirmed')
    result = await project(manager)
    assert result['exception_class'] == 'ValueError'
    assert result['exception_code'] is None


@pytest.mark.asyncio
async def test_default_shape_without_exception_or_owned_controller():
    manager, controller = controller_pair()
    for selected, state in [(None, 'no_controller'), (controller, 'no_exception'),
                            (SimpleNamespace(failure=RuntimeError(CANARY)), 'no_controller')]:
        manager.interactive_session = selected
        result = await project(manager)
        assert set(result) == KEYS
        assert result['state'] == state and result['exception_code'] is None
    other = WatchSession(SimpleNamespace(), '11:22:33:44:55:66')
    other.interactive_session = controller
    assert (await project(other))['exception_code'] is None
    assert (await project(other))['state'] == 'no_controller'


@pytest.mark.asyncio
async def test_native_fault_does_not_change_code_or_claim_initiating_phase():
    manager, controller = controller_pair()
    controller.failure = RuntimeError('Native wait invalidated')
    controller.native_fault = _NativeFault('get15_wait', 7)
    assert await project(manager) == dict(state='native_link_loss',
        source='native_interactive.native_fault', exception_class='RuntimeError',
        exception_code='native_wait_invalidated', failure_phase='unknown',
        native_stage='get15_wait', native_status=7)
    controller.failure = None
    result = await project(manager)
    assert result['state'] == 'native_link_loss' and result['exception_code'] is None


@pytest.mark.asyncio
async def test_projection_never_mutates_retained_state_or_performs_operational_io():
    manager, controller = controller_pair()
    error = RuntimeError('Native connection not confirmed')
    error.__cause__ = RuntimeError(CANARY)
    error.add_note(CANARY)
    error.private = CANARY
    controller.failure = error
    controller.phase = 'closed'
    controller.close_reason = 'connect_failed'
    before_controller = dict(controller.__dict__)
    before_manager = dict(manager.__dict__)
    before_error = (error.args, error.__cause__, error.__traceback__, error.__notes__[:], dict(error.__dict__))
    calls = []
    def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError('operational access forbidden')
    with patch.object(NativeInteractiveSession, 'active', property(forbidden)), \
         patch.object(NativeInteractiveSession, 'usable', property(forbidden)), \
         patch.object(NativeInteractiveSession, 'publish', forbidden), \
         patch.object(NativeInteractiveSession, 'start', forbidden), \
         patch('custom_components.casio_abl100.native_interactive.bluetooth.async_ble_device_from_address', forbidden), \
         patch.object(asyncio, 'create_task', forbidden):
        result = await project(manager)
    assert result['exception_code'] == 'native_connection_unconfirmed'
    assert controller.__dict__ == before_controller
    assert manager.__dict__ == before_manager
    assert (error.args, error.__cause__, error.__traceback__, error.__notes__, error.__dict__) == before_error
    assert not calls and not manager.tasks and controller.root is None
