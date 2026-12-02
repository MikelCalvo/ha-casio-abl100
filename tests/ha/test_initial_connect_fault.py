"""Offline initial-callback observation and defensive, non-protobuf inputs."""
from types import SimpleNamespace

import pytest

from custom_components.casio_abl100.native_interactive import _InteractiveRead, _NativeFault
from tests.ha.test_retained_failure_diagnostics import setup_controller, project, CANARY


def reader_for(controller):
    reader = _InteractiveRead.__new__(_InteractiveRead)
    reader.controller = controller
    reader.link_established = False
    reader.link_lost = False
    reader.adapter = None
    return reader


@pytest.mark.parametrize('value,expected', [(-2147483648, -2147483648), (2147483647, 2147483647),
    (0, 0), (8, 8), (19, 19), (None, None), (True, None), (False, None),
    (1.5, None), ('text', None), ([], None), ({}, None), (-2147483649, None), (2147483648, None)],
    ids=['min', 'max', 'zero', 'eight', 'nineteen', 'null', 'true', 'false', 'float', 'text',
         'list', 'dict', 'below', 'above'])
async def test_initial_defensive_status_capture_and_real_diagnostics(value, expected):
    manager, controller = setup_controller()
    reader = reader_for(controller)
    before = (controller.phase, controller.close_reason, controller.link_state, controller.operation_result)
    assert reader.observe_link(False, value) is False
    # No operational state or authority change for an initial unconfirmed reply.
    assert (controller.phase, controller.close_reason, controller.link_state, controller.operation_result) == before
    assert type(controller.native_fault) is _NativeFault
    assert controller.native_fault.stage == 'connect_callback'
    assert controller.native_fault.status == expected
    assert await project(manager) == dict(state='native_connect_unconfirmed', source='native_interactive.native_fault',
        exception_class=None, exception_code=None, failure_phase='connecting',
        native_stage='connect_callback', native_status=expected)


async def test_typed_initial_fault_projects_connecting_independently_of_exception():
    manager, controller = setup_controller()
    controller.native_fault = _NativeFault('connect_callback', 8)
    controller.failure = RuntimeError('Native connection not confirmed')
    assert await project(manager) == dict(state='native_connect_unconfirmed', source='native_interactive.native_fault',
        exception_class='RuntimeError', exception_code='native_connection_unconfirmed', failure_phase='connecting',
        native_stage='connect_callback', native_status=8)


@pytest.mark.parametrize('guard', ['cleanup', 'closed', 'existing'])
async def test_initial_capture_respects_existing_observation_guards(guard):
    manager, controller = setup_controller()
    reader = reader_for(controller)
    if guard == 'cleanup':
        controller.cleanup_in_progress = True
    elif guard == 'closed':
        controller.close_reason = 'explicit_close'
    else:
        controller.native_fault = _NativeFault('primary_notify', 8)
    previous = controller.native_fault
    reader.observe_link(False, 19)
    assert controller.native_fault is previous


async def test_initial_first_event_is_immutable_and_controller_local():
    manager, controller = setup_controller()
    reader = reader_for(controller)
    reader.observe_link(False, 8)
    first = controller.native_fault
    reader.observe_link(False, 19)
    reader.observe_link(True, 0)
    reader.observe_link(False, 0)
    controller.cleanup_in_progress = True
    reader.observe_link(False, 19)
    assert controller.native_fault is first
    assert first.stage == 'connect_callback' and first.status == 8
    other, successor = setup_controller()
    assert successor.native_fault is None
    assert (await project(other))['state'] == 'no_exception'


@pytest.mark.parametrize('fault', [SimpleNamespace(stage='connect_callback', status=8),
    _NativeFault(CANARY, 8), _NativeFault(True, 8)], ids=['untyped', 'unknown-stage', 'boolean-stage'])
async def test_only_exact_typed_allowlisted_stage_gets_initial_phase(fault):
    manager, controller = setup_controller()
    controller.native_fault = fault
    result = await project(manager)
    assert result['failure_phase'] == 'unknown'
    assert result['state'] != 'native_connect_unconfirmed'
