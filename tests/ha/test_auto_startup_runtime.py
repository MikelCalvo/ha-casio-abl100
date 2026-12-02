"""Exercise Casio setup/reload through HA, with only synthetic external I/O."""
import asyncio
from threading import Event, get_ident
from zoneinfo import _tzpath

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.entity_platform import async_get_platforms

from custom_components.casio_abl100 import native_clock_edit
from tests.ha.test_auto_unified_admission_runtime import native, producer, unified


OFF = dict(auto_read_steps=False, auto_read_all=False, auto_connect_retained=False, observe_windows=False)
RETAINED = dict(OFF, auto_connect_retained=True)
ALL = dict(OFF, auto_read_all=True)
OBSERVE = dict(OFF, observe_windows=True)
STEPS_ENTITY = 'sensor.casio_abl_100we_steps_today'


async def set_options(p, values):
    options = p.hass.config_entries.options
    form = await options.async_init(p.watch.entry_id)
    result = await options.async_configure(form['flow_id'], values)
    assert result['type'] is FlowResultType.CREATE_ENTRY
    assert dict(p.watch.options) == values


@pytest.fixture
async def held_proof(monkeypatch):
    """Hold the real proof in the TZif provider, not the executor wrapper."""
    loop = asyncio.get_running_loop()
    loop_thread = get_ident()
    entered, returned = asyncio.Event(), asyncio.Event()
    release = Event()
    real_find = _tzpath.find_tzfile
    provider_threads = []
    unavailable = False

    def find(key):
        if key != 'Europe/Madrid':
            return real_find(key)
        provider_threads.append(get_ident())
        loop.call_soon_threadsafe(entered.set)
        if provider_threads[-1] == loop_thread or not release.wait(5):
            raise OSError('Unexpected TZif provider scheduling')
        if unavailable:
            raise OSError('Synthetic unavailable TZif')
        # Use identical real transition files for the positive case, so
        # the result does not depend on host distribution TZif packaging.
        return real_find('Europe/Paris')

    def make_unavailable():
        nonlocal unavailable
        unavailable = True

    madrid_binding = native_clock_edit.madrid_binding

    def prove():
        try:
            return madrid_binding()
        finally:
            loop.call_soon_threadsafe(returned.set)

    madrid_binding.cache_clear()
    monkeypatch.setattr(native_clock_edit, 'madrid_binding', prove)
    monkeypatch.setattr(_tzpath, 'find_tzfile', find)
    try:
        yield entered, release, returned, make_unavailable
    finally:
        release.set()
        if entered.is_set():
            await asyncio.wait_for(returned.wait(), 2)
        madrid_binding.cache_clear()
        assert provider_threads and loop_thread not in provider_threads


def assert_passive(p, scanners, manager):
    assert set(p.wire.handlers) == scanners
    assert not p.runtime.disconnect_callbacks
    p.wire.raw()  # Real installed native dispatch; only the transport is synthetic.
    assert not p.wire.calls and not manager.tasks


def live_entities(p):
    # HA deliberately retains restored State rows after unload; that does not
    # mean an entity instance from the aborted generation is still live.
    return {entity_id for platform in async_get_platforms(p.hass, p.watch.domain)
            if platform.config_entry is p.watch for entity_id in platform.entities}


@pytest.mark.parametrize('edge', ('true-proof', 'false-proof', 'off', 'off-then-all', 'off-then-retained'))
async def test_retained_reload_commits_latest_options(producer, held_proof, edge):
    p = producer
    entered, release, _, unavailable = held_proof
    if edge == 'false-proof':
        unavailable()
    prior = p.session
    scanners = set(p.wire.handlers)
    assert len(scanners) == 1 and STEPS_ENTITY in live_entities(p)
    await set_options(p, RETAINED)
    try:
        await asyncio.wait_for(entered.wait(), 2)
        manager = p.session = p.watch.runtime_data
        assert prior.closed and manager is not prior and not manager.closed
        assert p.watch.state is ConfigEntryState.SETUP_IN_PROGRESS
        assert manager.auto_reader is None and not p.watch.update_listeners
        assert_passive(p, scanners, manager)
        if edge.startswith('off'):
            await set_options(p, OFF)
            if edge == 'off-then-all':
                await set_options(p, ALL)
            elif edge == 'off-then-retained':
                await set_options(p, RETAINED)
        unpublished = not live_entities(p)
    finally:
        release.set()
        await p.hass.async_block_till_done()

    assert p.watch.state is ConfigEntryState.LOADED and p.watch.runtime_data is manager
    assert STEPS_ENTITY in live_entities(p)
    assert len(p.watch.update_listeners) == 1
    reader = manager.auto_reader
    if edge == 'off':
        assert reader is None
        assert_passive(p, scanners, manager)
    else:
        assert reader is not None and reader._ready and not reader._stopped
        assert reader.mode == ('all' if edge == 'off-then-all' else 'retained')
        if reader.mode == 'retained':
            assert manager._madrid_handoff_rules is (edge != 'false-proof')
        (raw,) = [callback for callback, _ in set(p.wire.handlers) - scanners]
        (disconnect,) = p.runtime.disconnect_callbacks
        assert reader._cancel_timer is not None and not p.wire.calls

        await set_options(p, OFF)
        await p.hass.async_block_till_done()
        p.session = p.watch.runtime_data
        assert manager.closed and p.session is not manager and p.session.auto_reader is None
        assert reader._stopped and reader._cancel_timer is None
        raw(None)  # Simulate delivery from the old API callback snapshot.
        disconnect()
        reader._maintain_raw(None)
        assert_passive(p, scanners, manager)
    assert unpublished, 'HA entities were published while the prerequisite was held'


async def test_cancelled_reload_does_not_publish_when_provider_returns(producer, held_proof):
    p = producer
    entered, release, provider_returned, _ = held_proof
    scanners = set(p.wire.handlers)
    prior = p.session
    # Seed the actual entry options without starting a competing update listener;
    # this test owns and cancels the real reload call below.
    await p.hass.config_entries.async_unload(p.watch.entry_id)
    await set_options(p, RETAINED)
    task = p.hass.async_create_task(p.hass.config_entries.async_reload(p.watch.entry_id))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        manager = p.session = p.watch.runtime_data
        assert prior.closed and manager is not prior and not manager.closed
        assert p.watch.state is ConfigEntryState.SETUP_IN_PROGRESS and not task.done()
        assert manager.auto_reader is None
        assert_passive(p, scanners, manager)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(asyncio.shield(task), 2)
        assert not release.is_set()
        assert p.watch.state is ConfigEntryState.SETUP_ERROR and not p.watch.update_listeners
        assert manager.closed and manager.auto_reader is None and not manager.listeners
        release.set()
        await asyncio.wait_for(provider_returned.wait(), 2)
        await p.hass.async_block_till_done()
        assert p.watch.state is ConfigEntryState.SETUP_ERROR and not p.watch.update_listeners
        assert manager.closed and manager.auto_reader is None and not manager.listeners
        assert not live_entities(p)
        assert_passive(p, scanners, manager)
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)


async def test_real_ha_stop_during_held_proof_rolls_back_setup(producer, held_proof):
    p = producer
    hass = p.hass
    entered, release, _, _ = held_proof
    scanners = set(p.wire.handlers)
    await hass.config_entries.async_unload(p.watch.entry_id)
    await set_options(p, RETAINED)
    task = hass.async_create_task(hass.config_entries.async_reload(p.watch.entry_id))
    result_during_stop = []
    try:
        await asyncio.wait_for(entered.wait(), 2)
        manager = p.session = p.watch.runtime_data
        assert p.watch.state is ConfigEntryState.SETUP_IN_PROGRESS and not manager.closed
        assert manager.auto_reader is None and not p.watch.update_listeners
        assert not release.is_set() and not task.done()
        assert_passive(p, scanners, manager)

        async def release_during_stop(_event):
            # Keep HA in STOP while the setup task consumes the proof. A core
            # final-write cancellation must not mask stale publication here.
            result_during_stop.append(hass.is_stopping)
            release.set()
            result_during_stop.append(await asyncio.wait_for(asyncio.shield(task), 2))

        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, release_during_stop)
        await asyncio.wait_for(hass.async_stop(), 4)
        assert hass.state is CoreState.stopped
        assert result_during_stop == [True, False]
        assert p.watch.state is ConfigEntryState.SETUP_ERROR
        assert manager.closed and manager.auto_reader is None and not manager.listeners
        assert not p.watch.update_listeners and not live_entities(p)
        assert_passive(p, scanners, manager)
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize('last_options', ('retained', 'observe', 'invalid', 'invalid-observe'))
async def test_effective_options_revalidated_after_real_platform_forward(producer, monkeypatch, last_options):
    p = producer
    forward = p.hass.config_entries.async_forward_entry_setups
    scanners = set(p.wire.handlers)
    prior = p.session
    after_forward = []

    async def update_after_forward(entry, platforms):
        await forward(entry, platforms)
        if entry is not p.watch or after_forward:
            return
        assert not entry.update_listeners
        if last_options in ('retained', 'observe'):
            await set_options(p, RETAINED if last_options == 'retained' else OBSERVE)
        else:
            # Invalid persisted options do not pass OptionsFlow; inject via
            # HA's entry update API to test the setup validator itself.
            invalid = (dict(ALL, auto_connect_retained=True) if last_options == 'invalid'
                       else dict(OBSERVE, auto_connect_retained=True))
            assert p.hass.config_entries.async_update_entry(entry, options=invalid)
        after_forward.append(entry.runtime_data)

    monkeypatch.setattr(p.hass.config_entries, 'async_forward_entry_setups', update_after_forward)
    result = await p.hass.config_entries.async_reload(p.watch.entry_id)
    await p.hass.async_block_till_done()
    manager = p.session = p.watch.runtime_data
    assert after_forward == [manager] and prior.closed and manager is not prior
    if last_options in ('retained', 'observe'):
        assert result and p.watch.state is ConfigEntryState.LOADED
        assert manager._madrid_handoff_rules in (True, False)
        reader = manager.auto_reader
        assert reader is not None and reader.mode == last_options
        assert reader._ready and not p.wire.calls
        assert len(p.wire.handlers) == len(scanners) + 1 and len(p.runtime.disconnect_callbacks) == 1
        if last_options == 'observe':
            p.wire.raw()
            assert reader.window_observation()['raw_record_count'] == 1
            assert reader._task is None and not p.wire.calls
    else:
        assert not result and p.watch.state is ConfigEntryState.SETUP_ERROR
        assert manager.closed and manager.auto_reader is None and not manager.listeners
        assert not p.watch.update_listeners and not live_entities(p)
        assert_passive(p, scanners, manager)
