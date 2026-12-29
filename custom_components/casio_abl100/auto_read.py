"""Optional HA-native step requests for observed advertisement windows."""
import asyncio
from collections import deque
from datetime import datetime, timedelta, timezone
import logging
import math

from aioesphomeapi import APIConnectionError
from aioesphomeapi.api_pb2 import BluetoothLERawAdvertisementsResponse
from bluetooth_data_tools import monotonic_time_coarse, parse_advertisement_data_bytes
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers.event import async_track_time_interval

from .native_alarms import NativeProxyNotReady, _usable, select_proxy
from .observations import ATTEMPT_HISTORY_MAX

_LOGGER = logging.getLogger(__name__)
QUIET_GAP = 30.0
MAX_AGE = 5.0
_NAMES = ('ABL-100', 'ABL-100WE', 'CASIO ABL-100', 'CASIO ABL-100WE')
_WINDOW_COUNT_MAX = 2**31 - 1
_WINDOW_HISTORY_MAX = 16


def _finite_time(value):
    """Validate producer/local numbers without overflowing arbitrary integers."""
    try:
        return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
    except OverflowError:
        return False


class AutoStepReader:
    """One request per observed burst, except one retained first-open recovery."""

    def __init__(self, hass, entry, session, *, mode='steps'):
        self.hass, self.entry, self.session = hass, entry, session
        self.mode = mode
        self._clock = None
        self._last_seen = None
        self._claimed = False
        self._suspended = False
        self._stopped = False
        self._faulted = False
        self._started = False
        self._ready = False
        self._task = None
        self._stop_cancelled_task = None
        self._cancel_callback = None
        self._cancel_timer = None
        self._cancel_disconnect = None
        self._raw_binding = None
        self._raw_started = False
        self._proxy_entry = None
        self._source = None
        self._pending_admission = None
        self._retained_admission = None
        self._retained_retry = None  # The exact first controller and RAW binding, never a packet.
        self._armed_retry_visible = False  # Last projection queued for HA; not authority.
        self._pending_retry = None
        self._retained_retry_epoch = 0
        # Capture state is never admission authority or persisted watch data.
        self._window_started = datetime.now(timezone.utc).isoformat()
        self._window_coverage = None
        self._window_last_seen = None
        self._window_bursts = []
        self._window_burst_count = 0
        self._window_raw_count = 0
        self._window_gap_count = 0
        self._published_status = None
        self._attempts = deque(maxlen=ATTEMPT_HISTORY_MAX)

    @property
    def observation_status(self):
        """Report the observer binding, never watch presence or free link capacity."""
        if self.session.closed or not self._ready or self._suspended or self._stopped or self._faulted:
            return 'observer_unavailable'
        if self.mode == 'steps':
            return 'listening' if self._cancel_callback is not None else 'observer_unavailable'
        if self._cancel_callback is None or not self._raw_valid():
            return 'proxy_unavailable'
        return 'passive' if self.mode == 'observe' else 'listening'

    def _publish_status(self):
        status = self.observation_status
        if status != self._published_status:
            self._published_status = status
            self._publish_observation()

    def _publish_observation(self):
        if publish := getattr(self.session, '_schedule_alarm_delivery', None):
            publish()

    @property
    def latest_attempt(self):
        history = self.attempt_history()
        return history[-1] if history else None

    def attempt_history(self):
        observations = getattr(self.session, 'observations', None)
        if observations is not None:
            return observations.attempt_history()
        return [dict(attempt) for attempt in self._attempts]

    def _record_attempt(self, result, stage=None, status=None):
        attempt = dict(at=datetime.now(timezone.utc).isoformat(), result=result, stage=stage, native_status=status)
        observations = getattr(self.session, 'observations', None)
        if observations is None:
            self._attempts.append(attempt)
        else:
            observations.record_attempt(attempt)
        self._publish_observation()

    def _read_failure(self, admission):
        if self.mode == 'all' and admission is not None and admission.failure is not None:
            return admission.failure
        if self.mode == 'retained':
            controller = self.session.interactive_session
            if controller is not None and controller.admission is admission:
                fault = controller.native_fault
                status = fault.status if fault is not None else None
                if controller.close_reason == 'completed' and controller.cleanup_result != 'success':
                    return 'failed', 'cleanup', status
                if fault is not None:
                    stage = 'connect' if fault.stage == 'connect_callback' else 'link'
                else:
                    stage = next((group for group, result in controller.group_results.items()
                                  if result == 'failed'),
                                 'connect' if controller.close_reason == 'connect_failed' else 'read')
                result = 'partial' if 'success' in controller.group_results.values() else 'failed'
                return result, stage, status
        return 'failed', 'read' if self.mode == 'steps' else 'admission', None

    def _has_pending_retry(self):
        return self._pending_retry is not None and not self._pending_retry.consumed

    def _has_unspent_retry(self):
        return self._retained_retry is not None or self._has_pending_retry()

    def _armed_retry_current(self):
        now = self._peek_now()
        return (now is not None and self._last_seen is not None
                and 0 <= now - self._last_seen < QUIET_GAP)

    @property
    def retained_retry_actionable(self):
        """An exact manual action may veto; this is not BLE or write admission."""
        # An admitted packet has its own freshness guard, not the armed window.
        return ((self._has_pending_retry()
                 or (self._retained_retry is not None and self._armed_retry_current()))
                and not self.session.closed and self._retry_ready())

    def revoke_retained_retry(self):
        """Discard both a future recovery and an admitted but unconsumed retry."""
        publish = self._has_unspent_retry()
        self._retained_retry_epoch += 1
        self._retained_retry = None
        self._armed_retry_visible = False
        if self._pending_retry is not None:
            self._pending_retry.consumed = True
        if publish:
            self.session._schedule_alarm_delivery()

    def _clear_retained_retry(self):
        if self._retained_retry is not None:
            self._retained_retry = None
            self._armed_retry_visible = False
            # Deferred delivery sees the final state, including any admission
            # installed synchronously by the current RAW callback.
            self.session._schedule_alarm_delivery()

    def _publish_armed_retry_availability(self):
        if self._retained_retry is not None:
            visible = self._armed_retry_current()
            if visible != self._armed_retry_visible:
                self._armed_retry_visible = visible
                self.session._schedule_alarm_delivery()

    def _retry_valid(self, controller, binding):
        return (self._retry_ready() and binding is self._raw_binding and self._raw_valid()
                and controller is self.session.interactive_session
                and controller.root.done() and not self._busy())

    def _retry_ready(self):
        return (self._ready and not (self._suspended or self._stopped or self._faulted)
                and self.entry.state is ConfigEntryState.LOADED
                and self.entry.runtime_data is self.session and self.session.auto_reader is self)

    @staticmethod
    def _retry_slot_free(admission):
        proxy, target = admission.proxy, admission.target
        return (proxy.ble_connections_free > 0 and target not in proxy.ble_allocations
                and target not in proxy._tracked_clients)

    def owns_retained_admission(self, admission, caller):
        """Recognize only this observer and its exact RAW admission."""
        return (caller is not None and caller is self._task and admission is not None
                and admission is self._retained_admission)

    def owns_retained_read(self, controller, caller):
        return (controller is not None and controller is self.session.interactive_session
                and self.owns_retained_admission(controller.admission, caller))

    def _end_window_coverage(self):
        if self.mode == 'observe' and self._window_coverage is not None:
            self._window_gap_count = min(_WINDOW_COUNT_MAX, self._window_gap_count + 1)
            self._window_coverage = None
            self._window_last_seen = None

    def _begin_window_coverage(self):
        if (self.mode == 'observe' and not self._stopped and not self._faulted
                and not self._suspended and self._window_coverage is None):
            self._window_coverage = datetime.now(timezone.utc).isoformat()

    def _capture_window(self, seen):
        stamp = datetime.now(timezone.utc).isoformat()
        if self._window_last_seen is None or seen - self._window_last_seen >= QUIET_GAP:
            self._window_burst_count = min(_WINDOW_COUNT_MAX, self._window_burst_count + 1)
            self._window_bursts.append({
                'first_seen_utc': stamp, 'last_seen_utc': stamp,
                'raw_record_count': 0, 'cause': 'unknown',
            })
            del self._window_bursts[:-_WINDOW_HISTORY_MAX]
        burst = self._window_bursts[-1]
        burst['last_seen_utc'] = stamp
        burst['raw_record_count'] = min(_WINDOW_COUNT_MAX, burst['raw_record_count'] + 1)
        self._window_raw_count = min(_WINDOW_COUNT_MAX, self._window_raw_count + 1)
        self._window_last_seen = seen

    def window_observation(self):
        """Copy only the bounded, address-free host-reception projection."""
        if self.mode != 'observe':
            return None
        bound = self._raw_valid() and not self._stopped and not self._faulted
        if not bound:
            self._detach_raw()
        return {
            'enabled': not self._stopped, 'bound': bound, 'suspended': self._suspended,
            'coverage_since_utc': self._window_coverage,
            'observation_started_utc': self._window_started,
            'burst_count': self._window_burst_count, 'raw_record_count': self._window_raw_count,
            'coverage_gap_count': self._window_gap_count,
            'recent_bursts': [dict(burst) for burst in self._window_bursts],
            'cause': 'unknown', 'clock_fault': self._faulted,
        }

    def retained_terminal(self, controller):
        """Anchor rearm to joined native cleanup, never the initial read return."""
        if self.mode != 'retained' or controller.admission is not self._retained_admission:
            return
        self._retained_admission = None
        now = self._now()
        if now is not None:
            self._last_seen = max(now, self._last_seen or now)
        self._claimed = True

    def _arm_retained_retry(self, controller, binding):
        """Publish eligibility only after the observer has joined the original root."""
        reader = controller.reader
        if (reader is not None and reader.first_open_133 is True and reader.first_open_unconfirmed
                and controller.close_reason == 'connect_failed' and controller.cleanup_result == 'success'
                # The vendor disconnect await discards status; a timeout reply is not cleanup proof.
                and reader.teardown_status == 0
                and type(controller.failure) is RuntimeError
                and controller.failure.args == ('Native connection not confirmed',)
                and self._retry_valid(controller, binding)):
            self._retained_retry = controller, binding
            self._publish_armed_retry_availability()

    def _mark_faulted(self):
        # The input may already make the live property false; withdraw the
        # previously advertised state even when the clock is now invalid.
        publish = ((self._armed_retry_visible or self._has_pending_retry())
                   and not self.session.closed and self._retry_ready())
        self._armed_retry_visible = False
        self._faulted = True
        self._end_window_coverage()
        self._publish_status()
        if publish:
            self.session._schedule_alarm_delivery()

    def _peek_now(self):
        now = monotonic_time_coarse()
        if not _finite_time(now) or (self._clock is not None and now < self._clock):
            return None
        return now

    def _now(self):
        now = self._peek_now()
        if now is None:
            self._mark_faulted()
            return None
        self._clock = now
        return now

    @callback
    def start(self):
        """Observe passively without cached replay or a connection at setup."""
        if self._started or self._stopped:
            return
        self._started = True
        now = self._now()
        cached = bluetooth.async_last_service_info(self.hass, self.session.address, connectable=True)
        if cached is not None and self.mode != 'observe':
            self._observe(cached, allow_request=False)
        if now is None or self._faulted:
            return
        try:
            if self.mode in ('all', 'retained', 'observe'):
                try:
                    self._select_raw()
                    self._bind_raw(self._proxy_entry)
                except NativeProxyNotReady:
                    self._detach_raw()
                    _LOGGER.debug('Waiting for the native automatic source')
                self._cancel_timer = async_track_time_interval(
                    self.hass, self._maintain_raw, timedelta(seconds=1),
                )
                self._ready = True
                return
            self._cancel_callback = bluetooth.async_register_callback(
                self.hass, self._advertisement,
                {'address': self.session.address, 'connectable': True},
                bluetooth.BluetoothScanningMode.PASSIVE,
                replay=bluetooth.BluetoothCallbackReplay.DISABLED,
            )
            self._cancel_timer = async_track_time_interval(
                self.hass, self._sample, timedelta(seconds=1),
            )
            self._ready = True
        except (Exception, asyncio.CancelledError):
            self._stopped = True
            if self._cancel_callback is not None:
                cancel, self._cancel_callback = self._cancel_callback, None
                try:
                    cancel()
                except (Exception, asyncio.CancelledError):
                    _LOGGER.warning('Automatic step observer cleanup failed')
            if self.mode in ('all', 'retained', 'observe'):
                self._detach_raw()
                if self._cancel_timer is not None:
                    cancel, self._cancel_timer = self._cancel_timer, None
                    cancel()
                raise ConfigEntryError('Unable to observe native automatic source') from None
            raise
        finally:
            self._publish_status()

    def _detach_raw(self):
        self.revoke_retained_retry()
        self._end_window_coverage()
        self._raw_binding = None
        if self._pending_admission is not None:
            self._pending_admission.consumed = True
            self._pending_admission = None
        for attribute in ('_cancel_callback', '_cancel_disconnect'):
            cancel = getattr(self, attribute)
            setattr(self, attribute, None)
            if cancel is not None:
                try:
                    cancel()
                except (Exception, asyncio.CancelledError):
                    _LOGGER.warning('Automatic watch observer cleanup failed')

    def _select_raw(self):
        device = None
        if self._source is None:
            device = bluetooth.async_ble_device_from_address(self.hass, self.session.address, connectable=True)
            name = (device.name or '').rstrip('\x00 \t\r\n') if device is not None else ''
            if device is not None and (device.address.upper() != self.session.address or name not in _NAMES):
                raise ValueError('Unverified watch model')
        try:
            proxy = select_proxy(self.hass, device, expected_source=self._source)
        except NativeProxyNotReady as exc:
            if self._source is None:
                self._source = exc.source
            raise
        if proxy is None:
            raise ValueError('Native automatic source required')
        self._proxy_entry = proxy
        self._source = proxy.runtime_data.bluetooth_device.mac_address

    def _bind_raw(self, proxy_entry):
        if not _usable(proxy_entry):
            raise NativeProxyNotReady('Native automatic source unavailable', source=self._source)
        runtime = proxy_entry.runtime_data
        proxy = runtime.bluetooth_device
        if proxy.mac_address != self._source:
            raise NativeProxyNotReady('Native automatic source changed', source=self._source)
        client = runtime.client
        try:
            connection = client._get_connection()
        except APIConnectionError:
            raise NativeProxyNotReady('Native automatic client unavailable') from None
        callbacks = runtime.disconnect_callbacks
        binding = self._raw_binding = (runtime, client, connection, proxy, callbacks)
        def raw(message):
            # A producer can retain a delivery snapshot after handler removal.
            if self._raw_binding is binding:
                self._raw_advertisement(message)
        try:
            self._cancel_callback = connection.add_message_callback(
                raw, (BluetoothLERawAdvertisementsResponse,),
            )
            def disconnected():
                if self._raw_binding is binding:
                    self._detach_raw()
                    self._publish_status()
            callbacks.add(disconnected)
            self._cancel_disconnect = lambda: callbacks.discard(disconnected)
            self._raw_started = True
            self._begin_window_coverage()
        except BaseException:
            self._detach_raw()
            raise

    def _raw_valid(self):
        try:
            runtime, client, connection, proxy, callbacks = self._raw_binding
            return (_usable(self._proxy_entry)
                    and self._proxy_entry.runtime_data is runtime
                    and runtime.client is client and runtime.bluetooth_device is proxy
                    and runtime.disconnect_callbacks is callbacks
                    and proxy.mac_address == self._source
                    and client._get_connection() is connection)
        except Exception:
            return False

    @callback
    def _maintain_raw(self, _now):
        try:
            self._refresh_raw_binding()
        finally:
            self._publish_status()

    def _refresh_raw_binding(self):
        if self._stopped or self._faulted:
            return
        if self._raw_valid():
            # The live property is immediate; HA's saved state follows this
            # existing 1 s tick. Leave burst/RAW authority with _claim().
            self._publish_armed_retry_availability()
            return
        self._detach_raw()
        if self._suspended and self.mode != 'observe':
            return
        try:
            if self._proxy_entry is None:
                self._select_raw()
            if not self._raw_started and self.mode != 'observe':
                # A late initial bind has the same suppression barrier as startup.
                cached = bluetooth.async_last_service_info(self.hass, self.session.address, connectable=True)
                if cached is not None:
                    self._observe(cached, allow_request=False)
                if self._faulted:
                    return
            self._bind_raw(self._proxy_entry)
        except NativeProxyNotReady:
            self._detach_raw()
        except (Exception, asyncio.CancelledError):
            self._detach_raw()
            if self.mode == 'observe' and self._raw_started:
                # Preserve the receive-only mode's existing same-proxy recovery.
                return
            # A callback-registration or validation fault is not proxy startup.
            self._faulted = True
            if self._cancel_timer is not None:
                cancel, self._cancel_timer = self._cancel_timer, None
                cancel()
            _LOGGER.warning('Automatic watch observer stopped after an unexpected error')

    @callback
    def _raw_advertisement(self, message):
        if self._stopped or self._faulted or not self._raw_valid():
            if self.mode == 'observe':
                self._detach_raw()
            else:
                self.revoke_retained_retry()
            self._publish_status()
            return
        if self.mode == 'observe' and self._suspended:
            return
        for adv in message.advertisements:
            if adv.address != int(self.session.address.replace(':', ''), 16) or adv.address_type not in (0, 1):
                continue
            name = parse_advertisement_data_bytes(bytes(adv.data))[0]
            if (name or '').rstrip('\x00 \t\r\n') not in _NAMES:
                continue
            seen = self._now()
            if seen is None:
                return
            if self.mode == 'observe':
                self._capture_window(seen)
                continue
            from .native_sync import _RawSyncAdmission
            runtime, client, connection, proxy, callbacks = self._raw_binding
            admission = _RawSyncAdmission(
                self.session, self._proxy_entry, runtime=runtime, client=client,
                connection=connection, proxy=proxy, disconnect_callbacks=callbacks,
                target=adv.address, address_type=adv.address_type, seen=seen,
            )
            self._claim(seen, seen, admission=admission)
            return

    @callback
    def _advertisement(self, info, change):
        if change is bluetooth.BluetoothChange.ADVERTISEMENT:
            self._observe(info)

    @callback
    def _sample(self, _now):
        if self._stopped or self._faulted:
            return
        cached = bluetooth.async_last_service_info(self.hass, self.session.address, connectable=True)
        if cached is not None:
            self._observe(cached)

    def _observe(self, info, *, allow_request=True):
        if self._stopped or self._faulted:
            return
        if (info.address != self.session.address or not info.connectable
                or (info.name or '').rstrip('\x00 \t\r\n') not in _NAMES):
            return
        now = self._now()
        seen = info.time
        if now is None or not _finite_time(seen) or seen > now:
            self._mark_faulted()
            return
        if self.mode in ('all', 'retained') and self._last_seen is not None and seen <= self._last_seen:
            # Scanner and local RAW ingress stamp independently. Older public
            # metadata can suppress a window, never revoke newer RAW observation.
            return
        self._claim(seen, now, allow_request=allow_request and self.mode == 'steps')

    def _claim(self, seen, now, *, allow_request=True, admission=None):
        previous = self._last_seen
        retry = None
        if previous is not None:
            if seen < previous:
                self._mark_faulted()
                return
            if seen == previous and (admission is None or self._retained_retry is None):
                return
        # Read metadata even when HA suppressed the equal-payload callback.
        self._last_seen = seen
        if previous is None or seen - previous >= QUIET_GAP:
            self._claimed = False
            self._clear_retained_retry()
        if self._claimed:
            if admission is None or self._retained_retry is None:
                return
            # Only a new RAW callback can reach here after the exact root join.
            # Refusals burn the opportunity too: never hold it for later replay.
            retry = self._retained_retry
            self._clear_retained_retry()
            if not self._retry_valid(*retry) or not self._retry_slot_free(admission):
                return
        self._claimed = True  # Consume failures, busy skips and stale bursts too.
        if (not self._ready or not allow_request or self._suspended or now - seen > MAX_AGE
                or self._busy() or self._task is not None):
            return
        self._pending_admission = admission
        if retry is not None:
            self._pending_retry = admission
        coroutine = self._read(seen, admission=admission, retry=retry)
        try:
            self._task = self.entry.async_create_background_task(
                self.hass, coroutine, 'Casio automatic step read', eager_start=False,
            )
        except (Exception, asyncio.CancelledError):
            coroutine.close()
            if admission is not None:
                admission.consumed = True
            self._pending_admission = None
            self._pending_retry = None
            _LOGGER.warning('Unable to schedule automatic step read')

    def _busy(self):
        return self.session.closed or self.session.lock.locked() or bool(self.session.tasks)

    async def _read(self, seen, *, admission=None, retry=None):
        attempted = False
        try:
            now = self._now()
            if (now is None or self._faulted or self._stopped or self._suspended
                    or self.entry.state is not ConfigEntryState.LOADED
                    or self.entry.runtime_data is not self.session
                    or asyncio.current_task().cancelling()
                    or self._busy() or not 0 <= now - seen <= MAX_AGE):
                return
            if retry is not None and (admission is None or admission.consumed
                                      or not self._retry_valid(*retry) or not self._retry_slot_free(admission)):
                return
            # No yield between the final check and entering the existing session.
            if self.mode in ('all', 'retained'):
                if not self._raw_valid():
                    return
                admission.guard(self.session)
                attempted = True
                if self.mode == 'retained':
                    self._retained_admission = admission
                    binding, epoch = self._raw_binding, self._retained_retry_epoch
                    connected = False
                    try:
                        await self.session.connect_interactive(
                            admission=admission, retain_until_disconnect=True)
                        connected = True
                        await self.session.read_interactive()
                        controller = self.session.interactive_session
                        if controller is not None and controller.admission is admission and controller.manual_handoff:
                            # No automatic read ran: a manual action took the link.
                            return
                    except BaseException:
                        # A matching ticket identifies the original root, but
                        # only an unclaimed handoff still belongs to this observer.
                        controller = self.session.interactive_session
                        if (controller is not None and controller.admission is admission
                                and not controller.manual_handoff):
                            controller.request_close('automatic_read_abandoned')
                            await controller._join()
                            if not connected and retry is None and epoch == self._retained_retry_epoch:
                                self._arm_retained_retry(controller, binding)
                        raise
                else:
                    await self.session.read_all(admission=admission)
            else:
                attempted = True
                await self.session.read()
        except asyncio.CancelledError:
            task = asyncio.current_task()
            if task is not None and task.cancelling():
                if attempted:
                    self._record_attempt('cancelled')
                raise
            if attempted:
                self._record_attempt(*self._read_failure(admission))
            _LOGGER.warning('Automatic step read failed')
        except Exception:
            if attempted:
                self._record_attempt(*self._read_failure(admission))
            _LOGGER.warning('Automatic step read failed')
        else:
            self._record_attempt('success')
        finally:
            if self._pending_admission is admission:
                self._pending_admission = None
            if self._pending_retry is admission:
                publish = self._pending_retry is not None and not self._pending_retry.consumed
                self._pending_retry = None
                if publish:
                    self.session._schedule_alarm_delivery()
            if self._task is asyncio.current_task():
                self._task = None

    @callback
    def suspend(self):
        self._suspended = True
        self._publish_status()
        self.revoke_retained_retry()
        self._end_window_coverage()
        if self._pending_admission is not None:
            self._pending_admission.consumed = True
            self._pending_admission = None

    @callback
    def resume(self):
        # A failed unload must not reinterpret the current window as a new one.
        cached = bluetooth.async_last_service_info(self.hass, self.session.address, connectable=True)
        if cached is not None and self.mode != 'observe':
            self._observe(cached, allow_request=False)
        self._suspended = False
        if self.mode == 'observe':
            if self._raw_valid():
                self._begin_window_coverage()
            else:
                self._detach_raw()
        self._publish_status()

    async def stop(self):
        """Remove observers; wait for cooperative cleanup even if this caller cancels.

        An uncooperative session backend can still prevent completion; stopping
        does not impose a timeout or forcibly abandon the owned reader.
        """
        self._stopped = True
        self._publish_status()
        if self.mode in ('all', 'retained', 'observe'):
            self._detach_raw()
        for attribute in ('_cancel_callback', '_cancel_timer', '_cancel_disconnect'):
            cancel = getattr(self, attribute)
            setattr(self, attribute, None)
            if cancel is not None:
                try:
                    cancel()
                except (Exception, asyncio.CancelledError):
                    _LOGGER.warning('Automatic step observer cleanup failed')
        controller = self.session.interactive_session if self.mode == 'retained' else None
        if controller is not None and controller.admission is self._retained_admission:
            controller.request_close('observer_stopped')
        else:
            controller = None
        task = self._task
        if task is not None:
            # Claim once before yielding: concurrent stops must not re-cancel
            # a reader already awaiting asynchronous session cleanup.
            if self._stop_cancelled_task is not task:
                self._stop_cancelled_task = task
                task.cancel()
            cancelled = None
            while not task.done():
                try:
                    # wait() never forwards caller cancellation to the child,
                    # and removes its callback when cancelled (no shield orphan).
                    await asyncio.wait({task})
                except asyncio.CancelledError as err:
                    cancelled = err
            if not task.cancelled():
                task.exception()  # Retrieve any failure before propagating ours.
            if self._task is task:
                self._task = None
            if self._stop_cancelled_task is task:
                self._stop_cancelled_task = None
            if cancelled is not None:
                raise cancelled
        if controller is not None:
            await controller._join()
