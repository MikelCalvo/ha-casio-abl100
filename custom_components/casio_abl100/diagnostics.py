"""Safe diagnostics: deliberately no address, raw data or exception text."""
import asyncio

from aioesphomeapi.core import (
    APIConnectionError,
    BluetoothConnectionDroppedError,
    BluetoothConnectionParamsAPIError,
    BluetoothGATTAPIError,
    ConnectionNotEstablishedAPIError,
    TimeoutAPIError,
)
from aioesphomeapi.model import BluetoothGATTError
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util


from .protocol import ProtocolError
from .transport import ReadError


# Exact type identities, not arbitrary exception class/module names or subclasses.
_EXCEPTION_CLASSES = (
    (ReadError, 'ReadError'),
    (ProtocolError, 'ProtocolError'),
    (RuntimeError, 'RuntimeError'),
    (ValueError, 'ValueError'),
    (TimeoutError, 'TimeoutError'),
    (asyncio.CancelledError, 'CancelledError'),
    (HomeAssistantError, 'HomeAssistantError'),
    (APIConnectionError, 'APIConnectionError'),
    (BluetoothConnectionDroppedError, 'BluetoothConnectionDroppedError'),
    (BluetoothConnectionParamsAPIError, 'BluetoothConnectionParamsAPIError'),
    (BluetoothGATTAPIError, 'BluetoothGATTAPIError'),
    (ConnectionNotEstablishedAPIError, 'ConnectionNotEstablishedAPIError'),
    (TimeoutAPIError, 'TimeoutAPIError'),
)
_RUNTIME_ERROR_CODES = {
    'Native connection not confirmed': 'native_connection_unconfirmed',
    'Native proxy generation changed': 'reader_guard_revoked',
    'Native API generation unavailable': 'api_generation_unavailable',
    'Native operation no longer active': 'api_operation_inactive',
    'Native wait invalidated': 'native_wait_invalidated',
    'Native link unavailable': 'adapter_link_unavailable',
    'Unified link closing': 'unified_link_closing',
}
_READ_ERROR_CODES = {
    'Invalid unified response': 'unified_response_rejected',
    'Invalid unified phase': 'unified_phase_invalid',
    'Invalid unified framing': 'unified_framing_invalid',
}
_NATIVE_STAGES = frozenset((
    'unknown', 'other', 'primary_notify', 'primary_cccd', 'connect_callback',
    'get15_submit', 'get15_wait', 'get16_submit', 'get16_wait',
    'set15_submit', 'set15_wait', 'set16_submit', 'set16_wait',
))


def _interactive_failure(manager):
    """Project retained observations only; do not inspect operational properties.

    The root preserves its caught exception through close. The final phase and
    close reason are not evidence of its initiating phase. Tracebacks (including
    frames, chains, notes and locals) are intentionally not inspected or exposed.
    """
    from .native_interactive import NativeInteractiveSession, _NativeFault

    result = dict(state='no_controller', source=None, exception_class=None,
                  exception_code=None, failure_phase='unknown', native_stage=None, native_status=None)
    controller = manager.interactive_session
    if type(controller) is not NativeInteractiveSession or controller.session is not manager:
        return result
    error = controller.failure
    result['state'] = 'no_exception'
    if error is not None:
        name = 'other'
        for known_type, label in _EXCEPTION_CLASSES:
            if type(error) is known_type:
                name = label
                break
        result.update(state='unknown_cause' if name == 'other' else 'retained_exception',
                      source='native_interactive.failure', exception_class=name)
        if type(error) is RuntimeError or type(error) is ReadError:
            args = error.args
            if type(args) is tuple and len(args) == 1 and type(args[0]) is str:
                codes = _RUNTIME_ERROR_CODES if type(error) is RuntimeError else _READ_ERROR_CODES
                result['exception_code'] = codes.get(args[0])
        if type(error) is BluetoothGATTAPIError:
            record = error.error
            if type(record) is BluetoothGATTError:
                status = record.error
                if type(status) is int and -(2**31) <= status < 2**31:
                    result.update(exception_code='native_gatt_error', native_status=status)
    fault = controller.native_fault
    if type(fault) is _NativeFault:
        stage, status = fault.stage, fault.status
        initial = type(stage) is str and stage == 'connect_callback'
        result.update(state='native_connect_unconfirmed' if initial else 'native_link_loss',
                      source='native_interactive.native_fault',
                      failure_phase='connecting' if initial else 'unknown',
                      native_stage=stage if type(stage) is str and stage in _NATIVE_STAGES else 'unknown',
                      native_status=status if type(status) is int and -(2**31) <= status < 2**31 else None)
    return result


async def async_get_config_entry_diagnostics(hass, entry):
    manager = entry.runtime_data
    return {
        'window_observation': (manager.auto_reader.window_observation()
                               if manager.auto_reader is not None and manager.auto_reader.mode == 'observe'
                               else None),
        'automatic_attempts': manager.auto_reader.attempt_history() if manager.auto_reader is not None else [],
        'model': 'ABL-100WE',
        'has_successful_read': manager.last_sync is not None,
        'last_sync': manager.last_sync.isoformat() if manager.last_sync else None,
        'record_date': manager.record.record_date.isoformat() if manager.record else None,
        'fresh': manager.fresh and bool(manager.record) and manager.record.record_date == dt_util.now().date(),
        'interactive_failure': _interactive_failure(manager),
    }
