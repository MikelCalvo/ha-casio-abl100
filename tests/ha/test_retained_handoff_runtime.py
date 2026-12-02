"""Observer/manual handoff through real HA tasks and synthetic native IO."""
import asyncio
from dataclasses import replace
from datetime import datetime, time, timezone
from threading import get_ident
from zoneinfo import _tzpath

import pytest
from aioesphomeapi.api_pb2 import BluetoothDeviceConnectionResponse, BluetoothGATTGetServicesResponse
from homeassistant.exceptions import HomeAssistantError

from custom_components.casio_abl100.native_clock_edit import madrid_binding
from tests.ha.test_auto_retained_runtime import connects, enable, queries
from tests.ha.test_auto_unified_admission_runtime import ProducerWire, producer, unified, native
from tests.ha.test_clock_control_support import DST, HOME, SECONDARY, QUERIES as CLOCK_QUERIES, set_native
from tests.ha.test_compact_time_runtime import BASIC
from tests.ha.test_native_alarm_runtime import TARGET, spin_until
from tests.ha.test_native_auto_time_setting_runtime import OFF, choose, minute
from tests.ha.test_native_interactive_ui_runtime import connect_ui, press
from tests.ha.test_unified_sync_runtime import GROUPS, QUERIES


def writable(p):
    ordinary = p.wire.responses

    def responses(request):
        replies = ordinary(request)
        for reply in replies:
            if isinstance(reply, BluetoothGATTGetServicesResponse):
                for service in reply.services:
                    for char in service.characteristics:
                        if char.handle == 61:
                            char.properties |= 0x08  # Required even for Apply's verified no-op.
        return replies

    p.wire.responses = responses


def manual_operation(p, action):
    if action == 'read':
        return p.session.read_interactive(), QUERIES
    if action == 'apply':
        writable(p)
        p.session.stage_alarm_time(1, time(7, 35))  # Existing synthetic AL1, no SET.
        return p.session.apply_alarm_draft(), QUERIES[:2]
    p.wire.frames.update(zip(CLOCK_QUERIES, (DST, HOME, SECONDARY), strict=True))
    p.wire.frames[b'\x13'] = BASIC
    return p.session.read_clock_configuration(), (*CLOCK_QUERIES, b'\x13')


def assert_manual_result(p, c, action, expected):
    assert p.session.interactive_session is c and len(connects(p)) == 1
    assert queries(p) == list(expected)
    assert c.close_reason is None and c.usable and c.operation_caller is None
    if action == 'read':
        assert c.operation_result == 'success' and c.group_results == dict.fromkeys(GROUPS, 'success')
        assert p.session.fresh and p.session.record.steps == 1485
    elif action == 'apply':
        assert c.operation_result == p.session.alarm_draft.outcome.result == 'unchanged'
        assert p.session.alarms_fresh and not p.session.alarm_draft.outcome.write_submitted
    else:
        assert c.operation_result == p.session.clock_draft.outcome.result == 'configuration_read'
        assert p.session.zones_fresh and p.session.basic_settings_fresh
        assert p.session.clock_draft.outcome.submitted_count == 0
    assert c._periodic_deadline is None
    assert not any(p.wire.stage(x) == 'disconnect' for x in p.wire.calls)


@pytest.mark.parametrize('action', ['read', 'apply', 'clock'])
async def test_observer_cancellation_leaves_admitted_manual_operation_on_same_raw(producer, action):
    p = producer
    observer = await enable(p)
    operation, expected = manual_operation(p, action)
    manual = None
    admitted = None

    def start_manual(_):
        nonlocal manual, admitted
        c, origin = p.session.interactive_session, observer._task
        manual = p.hass.async_create_task(operation, 'Manual handoff', eager_start=True)
        admitted = c, origin, c.admission is observer._retained_admission, c.operation_caller is manual
        origin.cancel()

    def register_on_services(stage, _):
        if stage == 'services':
            p.session.interactive_session.ready.add_done_callback(start_manual)

    p.wire.after = register_on_services
    p.wire.hold_at = 'response'
    try:
        p.wire.raw()
        await spin_until(lambda: observer._task is None)
        assert admitted is not None and manual is not None
        c, origin, exact_ticket, admitted_before_cancel = admitted
        assert exact_ticket and admitted_before_cancel and origin.cancelled()
        entered = asyncio.create_task(p.wire.entered.wait())
        try:
            done, _ = await asyncio.wait({entered, manual}, timeout=5,
                                         return_when=asyncio.FIRST_COMPLETED)
            assert done, 'Manual work neither reached the wire nor returned a result'
        finally:
            entered.cancel()
            await asyncio.gather(entered, return_exceptions=True)
        if p.wire.entered.is_set():
            assert queries(p) == [expected[0]]
            p.wire.hold_at = None
            p.wire.notify(TARGET, 61, p.wire.frames[expected[0]])
        (result,) = await asyncio.wait_for(asyncio.gather(manual, return_exceptions=True), 5)
        assert result is None, (c.close_reason, c.cleanup_result, result)
        assert_manual_result(p, c, action, expected)
    finally:
        await p.session.close_interactive()
        if manual is None:
            operation.close()
        else:
            await asyncio.gather(manual, return_exceptions=True)


@pytest.mark.parametrize(('action', 'cancel'), [
    ('read', True), ('apply', True), ('clock', True), ('apply', False), ('clock', False),
])
async def test_completed_manual_handoff_is_not_reclaimed_by_observer(producer, monkeypatch, action, cancel):
    p = producer
    observer = await enable(p)
    connected, resume = asyncio.Event(), asyncio.Event()
    original_connect = p.session.connect_interactive

    async def hold_observer_after_real_connect(**kwargs):
        await original_connect(**kwargs)
        connected.set()
        await resume.wait()

    monkeypatch.setattr(p.session, 'connect_interactive', hold_observer_after_real_connect)
    operation, expected = manual_operation(p, action)
    started = False
    try:
        p.wire.raw()
        await asyncio.wait_for(connected.wait(), 2)
        c, origin = p.session.interactive_session, observer._task
        assert c.admission is observer._retained_admission and c.usable and not queries(p)
        started = True
        await operation
        assert_manual_result(p, c, action, expected)
        if cancel:
            origin.cancel()
        resume.set()
        await spin_until(lambda: observer._task is None)
        assert origin.cancelled() is cancel
        assert_manual_result(p, c, action, expected)
    finally:
        resume.set()
        await p.session.close_interactive()
        if not started:
            operation.close()


@pytest.mark.parametrize('late_manual', [False, True])
async def test_cancel_before_manual_ownership_revokes_and_joins_original_raw(producer, late_manual):
    p = producer
    observer = await enable(p)
    manual = None
    abandoned = None

    def cancel_first(_):
        nonlocal manual, abandoned
        c, origin = p.session.interactive_session, observer._task
        abandoned = c, origin, c.admission is observer._retained_admission and c.usable
        origin.cancel()
        if late_manual:
            # Attempt admission in the same callback, before the observer can unwind.
            manual = p.hass.async_create_task(p.session.read_interactive(), 'Late manual', eager_start=True)

    def register_on_services(stage, _):
        if stage == 'services':
            p.session.interactive_session.ready.add_done_callback(cancel_first)

    p.wire.after = register_on_services
    p.wire.hold_at = 'disconnect'
    try:
        p.wire.raw()
        await asyncio.wait_for(p.wire.entered.wait(), 2)
        assert abandoned is not None
        c, origin, exact_usable_ticket = abandoned
        assert exact_usable_ticket
        assert c.close_reason == 'automatic_read_abandoned' and c.operation_complete is None
        assert not origin.done() and not c.root.done() and p.session.lock.locked()
        assert not queries(p) and len(connects(p)) == 1
        p.wire.release.set()
        if late_manual:
            assert manual is not None
            with pytest.raises(HomeAssistantError):
                await manual
        await spin_until(lambda: observer._task is None)
        assert origin.cancelled() and c.root.done() and c.cleanup_result == 'success'
        assert not p.session.tasks and not p.session.lock.locked() and not p.api._notify_callbacks
        assert observer._retained_retry is None
        assert sum(p.wire.stage(x) == 'disconnect' for x in p.wire.calls) == 1
    finally:
        p.wire.release.set()
        await p.session.close_interactive()
        if manual is not None:
            await asyncio.gather(manual, return_exceptions=True)


def on_raw_ready(p, callback):
    def register_on_services(stage, _):
        if stage == 'services':
            p.session.interactive_session.ready.add_done_callback(callback)

    p.wire.after = register_on_services


def clock_frames(p):
    p.wire.frames.update(zip(CLOCK_QUERIES, (DST, HOME, SECONDARY), strict=True))
    p.wire.frames.update({b'\x13': BASIC, b'\x11': OFF})


@pytest.mark.parametrize('edge', [
    'select', 'number', 'pending_get11', 'invalid_journal', 'missing_sync_profile',
    'missing_draft_profile', 'out_of_range_target', 'madrid_rules',
])
async def test_policy_ineligible_stock_clock_cannot_disown_cancelled_auto(producer, monkeypatch, edge):
    p = producer
    # Retained option reload seeds the clock draft from this valid but unapproved HA zone.
    if edge in ('missing_sync_profile', 'missing_draft_profile'):
        p.hass.config.time_zone = 'America/New_York'
    madrid_threads = []
    if edge == 'madrid_rules':
        find_tzfile = _tzpath.find_tzfile

        def no_madrid_rules(name):
            if name == 'Europe/Madrid':
                madrid_threads.append(get_ident())
                raise OSError('Synthetic unavailable Madrid rules')
            return find_tzfile(name)

        madrid_binding.cache_clear()
        monkeypatch.setattr(_tzpath, 'find_tzfile', no_madrid_rules)
    observer = await enable(p)
    writable(p)
    clock_frames(p)
    p.runtime.device_info = replace(p.runtime.device_info, esphome_version='2026.9.1')
    safety = p.session.clock_safety
    if edge == 'pending_get11':
        await safety.pending(lambda: None, auto_time=True)
        assert safety.blocked and safety.auto_time_pending
    elif edge == 'invalid_journal':
        safety.path.write_text('invalid synthetic clock journal')
        await safety.async_load()
        assert safety.blocked and safety.invalid_record and not safety.auto_time_pending
    else:
        assert not safety.blocked
    if edge in ('missing_sync_profile', 'missing_draft_profile'):
        p.hass.config.time_zone = 'America/New_York'  # Valid HA zone, not an approved watch profile.
        assert p.session.clock_draft.primary_time_zone is None
    if edge in ('missing_draft_profile', 'out_of_range_target'):
        if edge == 'out_of_range_target':
            await set_native(p, 'primary_time_zone_draft', 'select_option', 'option', 'UTC')
        target = datetime(1998 if edge == 'out_of_range_target' else 2026, 6, 15, tzinfo=timezone.utc)
        await set_native(p, 'primary_time_draft', 'set_value', 'datetime', target.isoformat())
        assert p.session.clock_draft.primary_time == target
    prior_journal = safety.path.read_bytes() if safety.path.exists() else None
    race = []

    def compete(_):
        c, origin = p.session.interactive_session, observer._task
        raw_ready = c.usable and c.admission is observer._retained_admission
        if edge == 'select':
            operation = choose(p, 'enabled')
        elif edge == 'number':
            operation = minute(p, 31)
        elif edge == 'madrid_rules':
            operation = set_native(p, 'primary_time_zone', 'select_option', 'option', 'Europe/Madrid')
        else:
            action = {'missing_sync_profile': 'sync_primary_time', 'missing_draft_profile': 'apply_primary_time_draft',
                      'out_of_range_target': 'apply_primary_time_draft'}.get(edge, 'read_clock_configuration')
            operation = press(p, action)
        manual = p.hass.async_create_task(operation, 'Manual clock service', eager_start=True)
        # Stock HA may reserve from an eager nested entity task, not manual.
        race.append((c, origin, manual, raw_ready, c.operation_caller))
        origin.cancel()

    on_raw_ready(p, compete)
    entered = asyncio.Event()
    emit = p.wire.emit
    held_responses = []

    def hold_disconnect_response(message):
        if (isinstance(message, BluetoothDeviceConnectionResponse)
                and message.address == TARGET and not message.connected):
            held_responses.append(message)
            entered.set()
        else:
            emit(message)

    def release_disconnect_response():
        p.wire.emit = emit
        for message in held_responses:
            emit(message)
        held_responses.clear()

    p.wire.emit = hold_disconnect_response
    try:
        p.wire.raw()
        await asyncio.wait_for(entered.wait(), 2)
        (c, origin, manual, was_usable, reserving_task), = race
        assert was_usable and c.reader.auto_time_proxy_supported
        for _ in range(3):  # Let the cancelled caller reach its cleanup join.
            await asyncio.sleep(0)
        assert not c.root.done() and p.session.lock.locked()
        assert len(connects(p)) == len(held_responses) == 1
        assert sum(p.wire.stage(x) == 'disconnect' for x in p.wire.calls) == 1
        held = (reserving_task is not None, c.manual_handoff, origin.done(),
                c.close_reason, tuple(q.hex() for q in queries(p)))
        assert held == (False, False, False, 'automatic_read_abandoned', ()), held
        assert c.operation_complete is None and c.clock_request is None
        assert manual.done(), 'Known clock refusal waited for teardown instead of being immediate'
        with pytest.raises(HomeAssistantError) as error:
            await manual
        assert error.value.translation_key == 'clock_action_failed'
        p.wire.raw()  # A packet during joined cleanup must not queue a retry.
        release_disconnect_response()
        await spin_until(lambda: observer._task is None)
        await asyncio.sleep(0)
        assert origin.cancelled() and c.root.done() and c.cleanup_result == 'success'
        assert not queries(p) and len(connects(p)) == 1
        assert sum(p.wire.stage(x) == 'disconnect' for x in p.wire.calls) == 1
        assert not p.session.tasks and not p.session.lock.locked() and not c.reader.api._notify_callbacks
        assert observer._retained_retry is None and observer._pending_retry is None
        assert (safety.path.read_bytes() if safety.path.exists() else None) == prior_journal
        assert safety.auto_time_release is None and not p.session.auto_time_fresh
        assert not p.session.clock_draft.applying and not p.session.clock_draft.submitted_count
        if edge == 'madrid_rules':
            assert madrid_threads and get_ident() not in madrid_threads
    finally:
        release_disconnect_response()
        tasks = [task for _, origin, manual, _, _ in race for task in (origin, manual)]
        await asyncio.gather(p.session.close_interactive(), *tasks, return_exceptions=True)
        if edge == 'madrid_rules':
            madrid_binding.cache_clear()


@pytest.mark.parametrize('journal', ['clean', 'unknown_write'])
async def test_stock_clock_read_wins_raw_handoff_and_reconciles_ordinary_journal(producer, journal):
    p = producer
    observer = await enable(p)
    clock_frames(p)
    safety = p.session.clock_safety
    if journal == 'unknown_write':
        await safety.pending_time(lambda: None)
        assert safety.blocked and not safety.auto_time_pending
    race = []

    def compete(_):
        c, origin = p.session.interactive_session, observer._task
        manual = p.hass.async_create_task(press(p, 'read_clock_configuration'), eager_start=True)
        race.append((c, origin, manual, c.operation_caller is not None))
        origin.cancel()

    on_raw_ready(p, compete)
    try:
        p.wire.raw()
        await spin_until(lambda: observer._task is None)
        (c, origin, manual, reserved), = race
        await asyncio.wait_for(manual, 2)
        assert reserved and origin.cancelled() and c.manual_handoff
        assert_manual_result(p, c, 'clock', (*CLOCK_QUERIES, b'\x13'))
        assert not safety.blocked
        if journal == 'unknown_write':
            assert safety.time_effect == 'time_effect_unknown' and safety.historical_time_unknown
    finally:
        await asyncio.gather(p.session.close_interactive(), *(row[2] for row in race), return_exceptions=True)


async def test_stock_clock_read_cannot_use_an_old_native_generation(producer):
    p = producer
    observer = await enable(p)
    clock_frames(p)
    replacement = ProducerWire()
    race = []

    def compete(_):
        c, origin = p.session.interactive_session, observer._task
        original_usable = c.usable and c.admission is observer._retained_admission
        p.api.wire = replacement
        manual = p.hass.async_create_task(press(p, 'read_clock_configuration'), eager_start=True)
        race.append((c, origin, manual, original_usable, c.operation_caller))
        observer._maintain_raw(None)
        replacement.raw(TARGET + 1)
        replacement.raw()
        origin.cancel()

    on_raw_ready(p, compete)
    try:
        p.wire.raw()
        await spin_until(lambda: observer._task is None)
        (c, origin, manual, original_usable, owner), = race
        assert original_usable and owner is None and not c.manual_handoff
        with pytest.raises(HomeAssistantError) as error:
            await asyncio.wait_for(manual, 2)
        assert error.value.translation_key == 'clock_action_failed'
        assert origin.cancelled() and c.root.done() and c.cleanup_result == 'generation_lost'
        assert len(connects(p)) == 1 and not queries(p) and not replacement.calls
    finally:
        p.api.wire = p.wire
        await asyncio.gather(p.session.close_interactive(), *(row[2] for row in race), return_exceptions=True)


@pytest.mark.parametrize('edge', ['invalid_journal', 'missing_profile', 'out_of_range_target'])
async def test_ineligible_clock_action_preserves_existing_independent_manual_outcome(producer, edge):
    p = producer
    # Retained option reload seeds the clock draft from a valid but unapproved HA zone.
    if edge == 'missing_profile':
        p.hass.config.time_zone = 'America/New_York'
    await enable(p)  # Listening is enabled, but the explicit Connect owns its link.
    if edge == 'out_of_range_target':
        await set_native(p, 'primary_time_draft', 'set_value', 'datetime', '1998-06-15T00:00:00+00:00')
    writable(p)
    clock_frames(p)
    safety = p.session.clock_safety
    if edge == 'invalid_journal':
        safety.path.write_text('invalid synthetic clock journal')
        await safety.async_load()
        assert safety.invalid_record
    if edge == 'missing_profile':
        assert p.session.clock_draft.primary_time_zone is None
    if edge == 'out_of_range_target':
        await set_native(p, 'primary_time_zone_draft', 'select_option', 'option', 'UTC')
    c = await connect_ui(p)
    assert c.usable and c.admission is None
    action = {'invalid_journal': 'read_clock_configuration', 'missing_profile': 'sync_primary_time',
              'out_of_range_target': 'apply_primary_time_draft'}[edge]
    with pytest.raises(HomeAssistantError) as error:
        await press(p, action)
    assert error.value.translation_key == 'clock_action_failed'
    expected = (*CLOCK_QUERIES, b'\x13') if edge == 'invalid_journal' else CLOCK_QUERIES
    assert queries(p) == list(expected) and len(connects(p)) == 1
    assert c.root.done() and c.close_reason == 'read_failed' and not c.manual_handoff


async def test_missing_clock_write_metadata_is_still_decided_by_the_owned_executor(producer):
    p = producer
    observer = await enable(p)
    clock_frames(p)  # Deliberately do not make the GATT metadata writable.
    race = []

    def compete(_):
        c, origin = p.session.interactive_session, observer._task
        manual = p.hass.async_create_task(
            set_native(p, 'time_format_setting', 'select_option', 'option', '24h'), eager_start=True)
        race.append((c, origin, manual, c.operation_caller is not None))
        origin.cancel()

    on_raw_ready(p, compete)
    try:
        p.wire.raw()
        await spin_until(lambda: observer._task is None)
        (c, origin, manual, reserved), = race
        with pytest.raises(HomeAssistantError) as error:
            await asyncio.wait_for(manual, 2)
        assert error.value.translation_key == 'clock_action_failed'
        assert reserved and c.manual_handoff and origin.cancelled()
        assert c.root.done() and c.close_reason == 'read_failed' and c.cleanup_result == 'success'
        assert not queries(p) and len(connects(p)) == 1
    finally:
        await asyncio.gather(p.session.close_interactive(), *(row[2] for row in race), return_exceptions=True)
