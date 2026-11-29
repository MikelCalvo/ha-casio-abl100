"""Proxy startup recovery through real HA and the existing compiled RAW dispatcher."""
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from aioesphomeapi import APIClient, APIConnectionError
from bluetooth_data_tools import monotonic_time_coarse
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from tests.ha.test_auto_unified_admission_runtime import ProducerWire, producer  # noqa: F401
from tests.ha.test_native_alarm_runtime import WireAPI, native, spin_until  # noqa: F401
from tests.ha.test_unified_sync_runtime import unified  # noqa: F401

pytestmark = pytest.mark.asyncio


def registry_ids(p):
    return {e.unique_id: (e.entity_id, e.device_id) for e in er.async_get(p.hass).entities.values()
            if e.config_entry_id == p.watch.entry_id}


async def tick(p, seconds=2):
    async_fire_time_changed(p.hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await p.hass.async_block_till_done()


@pytest.mark.parametrize('option', ['auto_read_all', 'auto_connect_retained'])
@pytest.mark.parametrize('outage', ['entry_starting', 'api_unready'])
async def test_delayed_proxy_keeps_loaded_entry_and_only_fresh_raw_dispatches(producer, option, outage):
    p = producer
    ids = registry_ids(p)
    if outage == 'entry_starting':
        p.esp._async_set_state(p.hass, ConfigEntryState.SETUP_IN_PROGRESS, None)
    else:
        # Real aioesphomeapi raises its not-connected exception, no socket opened.
        p.runtime.client = APIClient('private-canary.invalid', 6053, None, provide_time=False)
    try:
        p.hass.config_entries.async_update_entry(p.watch, options={option: True})
        await p.hass.async_block_till_done()
        p.session = p.watch.runtime_data
        assert p.watch.state is ConfigEntryState.LOADED
        reader = p.session.auto_reader
        assert reader._raw_binding is None and not p.session.closed
        assert registry_ids(p) == ids
        assert len(p.wire.handlers) == 1 and not p.runtime.disconnect_callbacks
        p.wire.raw()
        await tick(p)
        assert not p.wire.calls and reader._raw_binding is None

        p.esp._async_set_state(p.hass, ConfigEntryState.LOADED, None)
        p.runtime.client = p.api
        await tick(p, 5)
        assert p.watch.runtime_data is p.session and p.watch.state is ConfigEntryState.LOADED
        assert reader._raw_binding is not None and len(p.wire.handlers) == 2
        assert not p.wire.calls, 'Rebinding must never connect or replay a cached opportunity'
        # Use an explicitly later producer clock so the earlier cached burst
        # cannot count as a new opportunity during the real compiled delivery.
        now = reader._last_seen
        if now is not None:
            with patch('custom_components.casio_abl100.auto_read.monotonic_time_coarse', return_value=now+31), patch(
                'custom_components.casio_abl100.native_sync.monotonic_time_coarse', return_value=now+31,
            ):
                p.wire.raw()
                await spin_until(lambda: reader._task is None)
        else:
            p.wire.raw()
            await spin_until(lambda: reader._task is None)
        assert len([x for x in p.wire.calls if p.wire.stage(x) == 'connect']) == 1
        if option == 'auto_connect_retained':
            assert p.session.interactive_session.group_results['steps'] == 'success'
        else:
            assert p.session.sync_group_results['steps'] == 'success'
        assert p.session.record is not None and registry_ids(p) == ids
    finally:
        p.esp._async_set_state(p.hass, ConfigEntryState.LOADED, None)
        p.runtime.client = p.api


async def test_unload_while_waiting_leaves_no_timer_or_wire_callbacks(producer):
    p = producer
    p.runtime.available = False
    try:
        p.hass.config_entries.async_update_entry(p.watch, options={'auto_connect_retained': True})
        await p.hass.async_block_till_done()
        p.session = p.watch.runtime_data
        assert p.watch.state is ConfigEntryState.LOADED
        reader = p.session.auto_reader
        assert reader._raw_binding is None and reader._cancel_timer is not None
        assert await p.hass.config_entries.async_unload(p.watch.entry_id)
        assert reader._cancel_timer is None and reader._stopped
        p.runtime.available = True
        await tick(p, 5)
        p.wire.raw()
        assert len(p.wire.handlers) == 1 and not p.runtime.disconnect_callbacks and not p.wire.calls
    finally:
        p.runtime.available = True


async def test_first_bind_after_wait_suppresses_cached_burst_on_pinned_proxy(producer):
    p = producer
    p.runtime.client = APIClient('synthetic.invalid', 6053, None, provide_time=False)
    try:
        p.hass.config_entries.async_update_entry(p.watch, options={'auto_read_all': True})
        await p.hass.async_block_till_done()
        p.session = p.watch.runtime_data
        assert p.watch.state is ConfigEntryState.LOADED
        reader = p.session.auto_reader
        assert reader._raw_binding is None and reader._proxy_entry is p.esp

        now = monotonic_time_coarse() + 1
        cached = SimpleNamespace(address=p.session.address, connectable=True,
                                 name='ABL-100WE', time=now - 0.5)
        p.runtime.client = p.api
        with (patch('custom_components.casio_abl100.auto_read.monotonic_time_coarse', return_value=now),
              patch('custom_components.casio_abl100.native_sync.monotonic_time_coarse', return_value=now),
              patch('custom_components.casio_abl100.auto_read.bluetooth.async_last_service_info',
                    return_value=cached)):
            await tick(p, 5)
            assert reader._raw_binding is not None and not p.wire.calls
            assert reader._last_seen == cached.time, 'First recovery bind must seed the cached burst barrier'
            p.wire.raw()
            await spin_until(lambda: reader._task is None)
            assert not p.wire.calls, 'A packet from the cached burst must not connect'
    finally:
        p.runtime.client = p.api


@pytest.mark.parametrize('fault', [RuntimeError, APIConnectionError], ids=['runtime', 'api'])
async def test_late_unexpected_attach_error_does_not_retry_or_expose_details(producer, caplog, fault):
    p = producer
    p.runtime.client = APIClient('synthetic.invalid', 6053, None, provide_time=False)
    try:
        p.hass.config_entries.async_update_entry(p.watch, options={'auto_read_all': True})
        await p.hass.async_block_till_done()
        p.session = p.watch.runtime_data
        assert p.watch.state is ConfigEntryState.LOADED
        reader = p.session.auto_reader
        assert reader._raw_binding is None and reader._cancel_timer is not None
        p.runtime.client = p.api
        with patch.object(p.wire, 'add_message_callback',
                          side_effect=fault('PRIVATE_ATTACH_CANARY')) as attach:
            await tick(p, 5)
            await tick(p, 8)
            assert attach.call_count == 1
        assert sum(r.getMessage() == 'Automatic watch observer stopped after an unexpected error'
                   for r in caplog.records) == 1
        assert 'PRIVATE_ATTACH_CANARY' not in caplog.text
        await tick(p, 11)
        p.wire.raw()
        await spin_until(lambda: reader._task is None)
        assert reader._cancel_timer is None and len(p.wire.handlers) == 1
        assert not p.runtime.disconnect_callbacks and not p.wire.calls
    finally:
        p.runtime.client = p.api


async def test_ambiguous_startup_cannot_select_a_surviving_proxy(producer):
    p = producer
    wire = ProducerWire()
    api = WireAPI('other-synthetic.invalid', 6053, None)
    api.wire = wire
    source = 'AA:BB:CC:DD:EE:02'
    other = MockConfigEntry(domain='esphome', title='Other synthetic proxy', data={})
    other.add_to_hass(p.hass)
    other.runtime_data = SimpleNamespace(
        client=api, available=True, api_version=p.runtime.api_version,
        bluetooth_device=replace(p.proxy, mac_address=source),
        device_info=replace(p.runtime.device_info, bluetooth_mac_address=source),
        disconnect_callbacks=set(),
    )
    other._async_set_state(p.hass, ConfigEntryState.LOADED, None)
    try:
        with patch('custom_components.casio_abl100.bluetooth.async_ble_device_from_address',
                   return_value=None):
            p.hass.config_entries.async_update_entry(p.watch, options={'auto_read_all': True})
            await p.hass.async_block_till_done()
            p.session = p.watch.runtime_data
            assert not p.wire.calls and not wire.calls and not wire.handlers
            p.runtime.available = False
            await tick(p, 5)
            wire.raw()
            await spin_until(lambda: p.session.auto_reader._task is None)
            assert not wire.handlers and not wire.calls
            assert p.watch.state is ConfigEntryState.SETUP_ERROR
    finally:
        p.runtime.available = True
        other.runtime_data = None
        other._async_set_state(p.hass, ConfigEntryState.NOT_LOADED, None)


async def test_pending_pinned_proxy_recovers_despite_local_cache_route(producer):
    p = producer
    p.runtime.available = False
    try:
        p.hass.config_entries.async_update_entry(p.watch, options={'auto_read_all': True})
        await p.hass.async_block_till_done()
        p.session = p.watch.runtime_data
        assert p.watch.state is ConfigEntryState.LOADED
        reader = p.session.auto_reader
        assert reader._raw_binding is None and reader._source == p.proxy.mac_address
        local = SimpleNamespace(address=p.session.address, name='ABL-100WE', details={'path': '/synthetic'})
        with patch('custom_components.casio_abl100.bluetooth.async_ble_device_from_address',
                   return_value=local):
            await tick(p, 2)
            p.runtime.available = True
            await tick(p, 5)
            assert reader._raw_binding is not None and reader._proxy_entry is p.esp
            assert len(p.wire.handlers) == 2 and not p.wire.calls
            p.wire.raw()
            await spin_until(lambda: reader._task is None)
            assert not p.wire.calls  # Existing admission rejects the local route.
        now = reader._last_seen + 31
        with (patch('custom_components.casio_abl100.auto_read.monotonic_time_coarse', return_value=now),
              patch('custom_components.casio_abl100.native_sync.monotonic_time_coarse', return_value=now)):
            p.wire.raw()
            await spin_until(lambda: reader._task is None)
        assert p.session.sync_group_results['steps'] == 'success'
    finally:
        p.runtime.available = True
