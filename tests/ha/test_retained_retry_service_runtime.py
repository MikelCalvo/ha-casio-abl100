"""Manual retry veto through the real HA entity service and synthetic BLE wire."""
import asyncio
from datetime import timedelta

import pytest
from bluetooth_data_tools import monotonic_time_coarse
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from tests.ha.test_auto_retained_runtime import (
    QUERIES, clock, connects, enable, failed_first_open, native, producer, queries,
    spin_until, unified,
)
from tests.ha.test_auto_runtime import advertisement

PREFIX = 'button.casio_abl_100we_'
CONNECT = 'connect_watch'
REFRESH = 'refresh_connected_watch'
CLOSE = 'close_watch_connection'
READ_ALL = 'read_watch_data'
ONE_SHOTS = (READ_ALL, 'read_steps', 'read_alarms', 'read_time_zones')
BUSY = 'interactive_busy'
NOT_CONNECTED = 'interactive_not_connected'


def entity(p, name):
    found = p.hass.data['entity_components']['button'].get_entity(PREFIX + name)
    assert found is not None
    return found


async def press(p, name):
    await p.hass.services.async_call('button', 'press', {'entity_id': PREFIX + name}, blocking=True)


async def at_point(p, reader, old, point):
    assert reader._retained_retry is not None and reader._retained_retry[0] is old
    if point != 'armed':
        p.wire.raw()
        assert reader._pending_retry is not None and not reader._pending_retry.consumed
        if point == 'reserved':
            await asyncio.sleep(0)
    active = p.session.interactive_session
    if point == 'reserved':
        assert active is not old and not active.root.done()
        assert active.admission is reader._pending_retry and not active.admission.consumed
    else:
        assert active is old and old.root.done()
    assert [p.wire.stage(req) for req in p.wire.calls] == ['connect', 'disconnect']
    return active


@pytest.mark.parametrize(('point', 'action', 'error'), [
    ('armed', CLOSE, None),
    ('armed', REFRESH, NOT_CONNECTED),
    ('queued', CLOSE, None),
    ('queued', REFRESH, NOT_CONNECTED),
    ('reserved', CLOSE, None),  # Already routed by the ordinary cleanup availability.
    ('reserved', CONNECT, BUSY),
    ('reserved', REFRESH, NOT_CONNECTED),
    *(('reserved', name, BUSY) for name in ONE_SHOTS),
])
async def test_public_service_boundary(producer, point, action, error):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    with clock(now + 1):
        active = await at_point(p, reader, old, point)
        target = entity(p, action)
        before = target.available
        service_error = None
        try:
            await press(p, action)
        except HomeAssistantError as exc:
            service_error = exc.translation_key
        await spin_until(lambda: reader._task is None)
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == 1, (point, action, before, service_error, len(queries(p)))
    assert not queries(p)
    assert [p.wire.stage(req) for req in p.wire.calls] == ['connect', 'disconnect']
    assert before and service_error == error
    assert p.session.interactive_session is active and active.root.done()
    assert not p.session.tasks and not p.session.lock.locked()
    assert reader._retained_retry is reader._pending_retry is None


@pytest.mark.parametrize('point', ['armed', 'queued'])
@pytest.mark.parametrize('action', [CONNECT, READ_ALL])
async def test_public_admitted_manual_wait_replaces_recovery(producer, point, action):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    with clock(now + 1):
        # The public service runs immediately until its first yield. Queue RAW
        # in that same task so it has not yet reserved the automatic root.
        async def operator():
            await at_point(p, reader, old, point)
            await press(p, action)

        manual = asyncio.create_task(operator())
        try:
            def waiting():
                active = p.session.interactive_session
                return (p.session.sync_phase == 'waiting' if action == READ_ALL else
                        active is not old and active.phase == 'waiting')

            await spin_until(lambda: manual.done() or waiting())
            assert not manual.done() and waiting()
            assert len(connects(p)) == 1 and not queries(p)
            assert reader._task is None and reader._pending_retry is None
            owner = p.session.interactive_session
            if action == CONNECT:
                assert owner is not old and owner.admission is None and not owner.retain_until_disconnect
            else:
                assert owner is old
            # Only the later packet for the manual waiter can cause wire IO.
            p.wire.raw(address_type=0)
            await asyncio.wait_for(manual, 2)
            await spin_until(lambda: reader._task is None)
            assert [req.address_type for req in connects(p)] == [1, 0]
            assert queries(p) == ([] if action == CONNECT else list(QUERIES))
            if action == CONNECT:
                await press(p, CLOSE)
            p.wire.raw()
            await spin_until(lambda: reader._task is None)
            assert len(connects(p)) == 2 and p.session.interactive_session is owner
        finally:
            if not manual.done():
                manual.cancel()
                await asyncio.gather(manual, return_exceptions=True)
            await p.session.close_interactive()


@pytest.mark.parametrize('unresolved', [False, True])
async def test_clean_public_retry_and_post_submission_controls(producer, unresolved):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    for name in (CLOSE, REFRESH):
        assert not entity(p, name).available
        assert p.hass.states.get(PREFIX + name).state == STATE_UNAVAILABLE
    old = await failed_first_open(p, reader, now)
    with clock(now + 1):
        await at_point(p, reader, old, 'armed')
        await p.hass.async_block_till_done()  # Drain the existing deferred state delivery.
        for name in (CLOSE, REFRESH, CONNECT, *ONE_SHOTS):
            assert entity(p, name).available
            assert p.hass.states.get(PREFIX + name).state != STATE_UNAVAILABLE
        assert len(connects(p)) == 1 and not queries(p)
        if unresolved:
            await press(p, 'nonexistent_watch_action')
        p.wire.hold_at = 'services'
        p.wire.raw()
        try:
            await asyncio.wait_for(p.wire.entered.wait(), 2)
            owner = p.session.interactive_session
            assert owner is not old and owner.admission.consumed and owner.retain_until_disconnect
            assert len(connects(p)) == 2 and not queries(p)
            assert entity(p, CLOSE).available
            for name in (CONNECT, REFRESH, *ONE_SHOTS):
                assert not entity(p, name).available
                assert p.hass.states.get(PREFIX + name).state == STATE_UNAVAILABLE
                await press(p, name)  # Ordinary unavailable; no veto/queue after submission.
            assert owner.close_reason is None and not owner.root.done()
        finally:
            p.wire.release.set()
        await spin_until(lambda: reader._task is None)
        assert owner.root.done() and owner.close_reason == 'completed'
        assert owner.operation_result == owner.cleanup_result == 'success'
        await p.hass.async_block_till_done()
        assert not entity(p, REFRESH).available and not entity(p, CLOSE).available
        await press(p, REFRESH)
        await press(p, CLOSE)
        assert len(connects(p)) == 2 and queries(p) == list(QUERIES)
        assert [p.wire.stage(req) for req in p.wire.calls].count('disconnect') == 2
        for name in (CLOSE, REFRESH):
            assert not entity(p, name).available
            assert p.hass.states.get(PREFIX + name).state == STATE_UNAVAILABLE
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
    assert len(connects(p)) == 2 and not p.session.tasks and not p.session.lock.locked()


@pytest.mark.parametrize('end', ['close', 'slot', 'generation', 'clock'])
async def test_retry_lease_state_is_republished_without_wire_activity(producer, end):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    with clock(now + 1):
        await at_point(p, reader, old, 'armed')
        await p.hass.async_block_till_done()  # Drain the existing deferred state delivery.
        armed = [p.hass.states.get(PREFIX + name).state for name in (CLOSE, REFRESH)]
        if end == 'close':
            await press(p, CLOSE)
        elif end == 'slot':
            p.proxy.ble_connections_free = 0
            try:
                p.wire.raw()
                assert reader._task is None
            finally:
                p.proxy.ble_connections_free = 1
        elif end == 'generation':
            for callback in tuple(p.runtime.disconnect_callbacks):
                callback()
        else:
            with clock(now - 1):
                p.wire.raw()
            assert reader._faulted and reader._task is None
        await p.hass.async_block_till_done()
        assert not entity(p, CLOSE).available and not entity(p, REFRESH).available
        assert all(p.hass.states.get(PREFIX + name).state == STATE_UNAVAILABLE for name in (CLOSE, REFRESH))
    assert STATE_UNAVAILABLE not in armed
    assert [p.wire.stage(req) for req in p.wire.calls] == ['connect', 'disconnect']


@pytest.mark.parametrize('maintain', [False, True], ids=['no-tick', 'ha-tick'])
async def test_quiet_expiry_uses_live_clock_and_only_raw_opens_next_burst(producer, maintain):
    p = producer
    # Use an exactly representable origin and boundary. At an arbitrary host
    # clock value, (t + 30) - t can round to just under 30 seconds.
    t = 131_070.25
    with clock(t):
        reader = await enable(p)
    old = await failed_first_open(p, reader, t)
    with clock(t + 29.999):
        await p.hass.async_block_till_done()
        assert all(entity(p, name).available for name in (CLOSE, REFRESH))
        assert all(p.hass.states.get(PREFIX + name).state != STATE_UNAVAILABLE for name in (CLOSE, REFRESH))
    with clock(t + 30):
        assert all(not entity(p, name).available for name in (CLOSE, REFRESH))
        assert all(p.hass.states.get(PREFIX + name).state != STATE_UNAVAILABLE for name in (CLOSE, REFRESH))
        assert reader._clock == reader._last_seen == t and reader._claimed
        if maintain:
            async_fire_time_changed(p.hass, dt_util.utcnow() + timedelta(seconds=31))
            await p.hass.async_block_till_done()
            assert all(p.hass.states.get(PREFIX + name).state == STATE_UNAVAILABLE for name in (CLOSE, REFRESH))
            await press(p, CLOSE)
            await press(p, REFRESH)
        assert reader._clock == reader._last_seen == t and reader._claimed
        assert reader._task is reader._pending_admission is reader._pending_retry is None
        assert p.session.interactive_session is old and not p.session.tasks and not p.session.lock.locked()
        assert [p.wire.stage(req) for req in p.wire.calls] == ['connect', 'disconnect']
        p.wire.raw(address_type=0)
        assert reader._pending_retry is None and reader._pending_admission is not None
        try:
            await spin_until(lambda: reader._task is None)
            assert [req.address_type for req in connects(p)] == [1, 0] and queries(p) == list(QUERIES)
        finally:
            await p.session.close_interactive()


@pytest.mark.parametrize('observed_at', [20, 31], ids=['continuous', 'delayed-public-sample'])
async def test_public_observation_progress_extends_armed_veto_without_wire_activity(producer, observed_at):
    p = producer
    reader = await enable(p)
    t = monotonic_time_coarse()
    old = await failed_first_open(p, reader, t)
    with clock(t + observed_at):
        if observed_at == 31:
            async_fire_time_changed(p.hass, dt_util.utcnow() + timedelta(seconds=31))
            await p.hass.async_block_till_done()
            assert all(p.hass.states.get(PREFIX + name).state == STATE_UNAVAILABLE for name in (CLOSE, REFRESH))
        seen = t + min(observed_at, 29)
        reader._observe(advertisement(seen))
        assert reader._last_seen == seen
    with clock(t + 32):
        async_fire_time_changed(p.hass, dt_util.utcnow() + timedelta(seconds=31))
        await p.hass.async_block_till_done()
        assert all(entity(p, name).available for name in (CLOSE, REFRESH))
        assert all(p.hass.states.get(PREFIX + name).state != STATE_UNAVAILABLE for name in (CLOSE, REFRESH))
        assert reader._task is None and p.session.interactive_session is old
        await press(p, CLOSE)
        await p.hass.async_block_till_done()
        assert all(p.hass.states.get(PREFIX + name).state == STATE_UNAVAILABLE for name in (CLOSE, REFRESH))
        p.wire.raw(address_type=0)
        assert reader._task is None  # The still-live burst was manually vetoed.
    assert [p.wire.stage(req) for req in p.wire.calls] == ['connect', 'disconnect']


async def test_quiet_deadline_does_not_expire_an_admitted_retry(producer):
    p = producer
    reader = await enable(p)
    t = monotonic_time_coarse()
    old = await failed_first_open(p, reader, t)
    with clock(t + 29):
        p.wire.raw(address_type=0)
        pending = reader._pending_retry
        assert pending is not None and not pending.consumed
    with clock(t + 31):
        assert entity(p, CLOSE).available and entity(p, REFRESH).available
        await spin_until(lambda: reader._task is None)
        try:
            owner = p.session.interactive_session
            assert owner is not old and owner.root.done() and owner.close_reason == 'completed'
            assert owner.operation_result == owner.cleanup_result == 'success'
            assert [req.address_type for req in connects(p)] == [1, 0] and queries(p) == list(QUERIES)
        finally:
            await p.session.close_interactive()


@pytest.mark.parametrize('clock_fault', ['backward', 'nan'])
async def test_armed_veto_availability_is_pure_on_invalid_clock(producer, clock_fault):
    p = producer
    reader = await enable(p)
    t = monotonic_time_coarse()
    old = await failed_first_open(p, reader, t)
    with clock(t):
        await p.hass.async_block_till_done()
        assert entity(p, CLOSE).available and reader._retained_retry[0] is old
    lease = reader._retained_retry
    with clock(t - 1 if clock_fault == 'backward' else float('nan')):
        assert not entity(p, CLOSE).available and not entity(p, REFRESH).available
        assert not reader._faulted and reader._clock == reader._last_seen == t
        assert reader._retained_retry is lease and reader._claimed and not p.session.alarm_delivery_handles
    with clock(t + 1):
        assert entity(p, CLOSE).available and reader._retained_retry is lease
    assert [p.wire.stage(req) for req in p.wire.calls] == ['connect', 'disconnect']


@pytest.mark.parametrize(('domain', 'service', 'suffix', 'data', 'error'), [
    *(('button', 'press', action, {}, 'clock_action_failed') for action in (
        'synchronize_main_time_now', 'send_main_target_instant', 'send_secondary_standard_offset',
        'read_clock_configuration_only',
    )),
    ('button', 'press', 'apply_alarm_draft', {}, 'alarm_apply_disconnected'),
    *(('select', 'select_option', name, {'option': option}, 'clock_action_failed') for name, option in (
        ('time_format_setting', '24h'), ('watch_automatic_time_adjustment', 'enabled'),
        ('primary_time_zone', 'UTC'), ('secondary_time_zone', 'UTC'),
    )),
    ('number', 'set_value', 'automatic_adjustment_minute', {'value': 42}, 'clock_action_failed'),
    ('switch', 'turn_off', 'listen_for_watch', {}, None),
])
async def test_other_public_watch_actions_already_dispatch_at_reservation(
        producer, domain, service, suffix, data, error):
    p = producer
    reader = await enable(p)
    now = monotonic_time_coarse()
    old = await failed_first_open(p, reader, now)
    with clock(now + 1):
        active = await at_point(p, reader, old, 'reserved')
        target = f'{domain}.casio_abl_100we_{suffix}'
        assert p.hass.data['entity_components'][domain].get_entity(target).available
        call = p.hass.services.async_call(domain, service, {'entity_id': target, **data}, blocking=True)
        if error is None:
            await call
            assert reader._stopped
        else:
            with pytest.raises(HomeAssistantError) as caught:
                await call
            assert caught.value.translation_key == error
        await spin_until(lambda: reader._task is None)
    assert active.root.done()
    assert [p.wire.stage(req) for req in p.wire.calls] == ['connect', 'disconnect']
