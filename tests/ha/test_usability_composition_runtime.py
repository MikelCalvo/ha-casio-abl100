"""Offline full-stack composition; only external native wire is synthetic."""
LEGACY_CLOCK_KEYS = {'primary_time_draft', 'primary_time_zone_draft', 'secondary_standard_offset_draft',
              'sync_primary_time', 'apply_primary_time_draft', 'apply_secondary_offset_draft',
              'discard_clock_draft', 'read_clock_configuration'}
COMPACT_TIME_KEYS = {'primary_time_zone', 'secondary_time_zone', 'time_format_setting'}
AUTO_TIME_KEYS = {'auto_time_setting', 'auto_time_adjustment_minute'}
CLOCK_KEYS = LEGACY_CLOCK_KEYS | COMPACT_TIME_KEYS | AUTO_TIME_KEYS


import asyncio
import importlib.util
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from aioesphomeapi.api_pb2 import (
    BluetoothDeviceConnectionResponse,
    BluetoothGATTWriteRequest,
)
from bluetooth_data_tools import monotonic_time_coarse
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.casio_abl100 import DOMAIN
from tests.ha.test_native_alarm_runtime import (
    native as native,
    spin_until,
    SOURCE,
    TARGET,
)
from tests.ha.test_unified_sync_runtime import unified as unified, QUERIES, drive
from tests.ha.test_auto_unified_admission_runtime import producer as producer


def dashboard_api():
    path = Path(__file__).parents[2] / "tools/generate_dashboard.py"
    assert path.is_file(), "Composed dashboard generator absent"
    spec = importlib.util.spec_from_file_location("composed_dashboard_generator", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def refs(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "entity" and isinstance(child, str):
                yield child
            elif key == "entities" and isinstance(child, list):
                for row in child:
                    if isinstance(row, str):
                        yield row
                    else:
                        yield from refs(row)
            else:
                yield from refs(child)
    elif isinstance(value, list):
        for child in value:
            yield from refs(child)
    elif isinstance(value, str):
        yield from re.findall(r"(?:states|state_attr|is_state)\('([a-z0-9_]+\.[a-z0-9_]+)'", value)


@pytest.fixture
async def other_watch(producer):  # noqa: F811 - imported pytest fixture
    """A real second entry exposes accidental cross-watch panel selection."""
    p = producer
    other = MockConfigEntry(
        domain=DOMAIN,
        title="Other watch",
        unique_id="AA:BB:CC:DD:EE:01",
        data={"address": "AA:BB:CC:DD:EE:01"},
    )
    other.add_to_hass(p.hass)
    with patch(
        "custom_components.casio_abl100.bluetooth.async_ble_device_from_address",
        side_effect=lambda _hass, address, **kw: SimpleNamespace(
            address=address, name="ABL-100WE", details={"source": SOURCE}
        ),
    ):
        assert await p.hass.config_entries.async_setup(other.entry_id)
        await p.hass.async_block_till_done()
    try:
        yield other
    finally:
        assert await p.hass.config_entries.async_unload(other.entry_id)


@pytest.mark.parametrize("language", ["es", "en"])
async def test_retained_read_archive_dashboard_release_and_reload_compose(
    producer,  # noqa: F811 - imported pytest fixture
    other_watch,
    language,
):
    p = producer
    form = await p.hass.config_entries.options.async_init(p.watch.entry_id)
    result = await p.hass.config_entries.options.async_configure(
        form["flow_id"],
        {
            "auto_read_steps": False,
            "auto_read_all": False,
            "auto_connect_retained": True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await p.hass.async_block_till_done()
    p.session = p.watch.runtime_data
    observer = p.session.auto_reader
    assert observer is not None and observer.mode == "retained", (
        "Retained option not composed"
    )
    now = [monotonic_time_coarse() + 1]
    with (
        patch(
            "custom_components.casio_abl100.auto_read.monotonic_time_coarse",
            side_effect=lambda: now[0],
        ),
        patch(
            "custom_components.casio_abl100.native_sync.monotonic_time_coarse",
            side_effect=lambda: now[0],
        ),
    ):
        p.wire.raw()
        await spin_until(lambda: observer._task is None)
        controller = p.session.interactive_session
        assert controller is not None and not controller.usable
        assert controller.phase == "closed" and controller.close_reason == "completed"
        assert controller.operation_result == "success" and controller.cleanup_result == "success"
        assert controller.idle_expires_at is controller.session_expires_at is None
        assert controller.root.done() and not p.session.tasks and not p.session.lock.locked()
        assert len([x for x in p.wire.calls if p.wire.stage(x) == "disconnect"]) == 1
        requests = [x for x in p.wire.calls if isinstance(x, BluetoothGATTWriteRequest)]
        assert [bytes(x.data) for x in requests] == list(QUERIES)
        assert len([x for x in p.wire.calls if p.wire.stage(x) == "connect"]) == 1
        # DRSP START is acknowledged ATT traffic, not a settings SET. GET
        # requests use response=False; request bytes above are the full allowlist.
        assert [x.response for x in requests] == [False, False, True] + [False] * 6
        await p.hass.async_block_till_done()
        registry = er.async_get(p.hass)
        entries = [
            e
            for e in registry.entities.values()
            if e.config_entry_id == p.watch.entry_id
        ]
        assert len(entries) == 37 + len(CLOCK_KEYS)
        for index, entry in enumerate(sorted(entries, key=lambda e: e.unique_id)):
            registry.async_update_entity(
                entry.entity_id, new_entity_id=f"{entry.domain}.composed_watch_{index}"
            )
        await p.hass.async_block_till_done()
        selected = [
            e
            for e in registry.entities.values()
            if e.config_entry_id == p.watch.entry_id
        ]
        steps = next(
            e.entity_id for e in selected if e.unique_id.endswith("_steps_today")
        )
        attributes = p.hass.states.get(steps).as_dict()["attributes"]
        assert (
            attributes["archived_day_count"] == 8
            and attributes["archive_restored"] is False
        )
        archived = dict(attributes["archived_daily_steps"])
        rows = [e.as_partial_dict for e in registry.entities.values()]
        panel = dashboard_api().build_dashboard(
            rows, p.watch.entry_id, language=language
        )
        used = set(refs(panel))
        link_id = next(e.entity_id for e in selected if e.unique_id.endswith('_interactive_connected'))
        listening_switch = next(e.entity_id for e in selected if e.unique_id.endswith('_watch_connection'))
        assert used < {e.entity_id for e in selected}
        assert link_id in used and steps in used and listening_switch not in used
        heading = panel['views'][0]['cards'][0]['cards'][0]['content']
        await p.hass.async_block_till_done()
        rendered = Template(heading, p.hass).async_render()
        if language == 'es':
            assert 'Escuchando al reloj' in rendered and 'Último intento automático: Completado' in rendered
        else:
            assert 'Listening for your watch' in rendered and 'Last automatic attempt: Completed' in rendered
        foreign = {
            e.entity_id
            for e in registry.entities.values()
            if e.config_entry_id == other_watch.entry_id
        }
        assert len(foreign) == 37 + len(CLOCK_KEYS) and not set(refs(panel)) & foreign
        for entity_id in refs(panel):
            assert p.hass.states.get(entity_id) is not None
        refresh = next(
            e.entity_id for e in selected if e.unique_id.endswith("_read_interactive")
        )
        before_refresh = len(p.wire.calls)
        await p.hass.services.async_call(
            "button", "press", {"entity_id": refresh}, blocking=True
        )
        assert controller is p.session.interactive_session and not controller.usable
        assert len(p.wire.calls) == before_refresh  # A closed automatic link is not reused.
        now[0] += 1
        p.wire.raw()  # Queued old closing burst never recaptures the watch.
        await asyncio.sleep(0)
        assert len([x for x in p.wire.calls if p.wire.stage(x) == "connect"]) == 1
        now[0] += 31
        p.wire.raw()  # A genuinely later quiet-separated window is admitted.
        await spin_until(lambda: observer._task is None)
        successor = p.session.interactive_session
        assert successor is not None and successor is not controller
        assert successor.phase == "closed" and successor.close_reason == "completed"
        assert successor.operation_result == successor.cleanup_result == "success"
        assert len([x for x in p.wire.calls if p.wire.stage(x) == "connect"]) == 2
        assert len([x for x in p.wire.calls if p.wire.stage(x) == "disconnect"]) == 2
        assert [bytes(x.data) for x in p.wire.calls if isinstance(x, BluetoothGATTWriteRequest)] == list(QUERIES) * 2
        await p.hass.async_block_till_done()
        archived = dict(p.hass.states.get(steps).attributes["archived_daily_steps"])
        original_last_sync = p.session.last_sync
        assert original_last_sync is not None
        # Test manual ownership separately: a real Connect/button can open a
        # link; its explicit Refresh remains possible and does not auto-close it.
        connect = next(e.entity_id for e in selected if e.unique_id.endswith("_connect_interactive"))
        connecting = asyncio.create_task(p.hass.services.async_call(
            "button", "press", {"entity_id": connect}, blocking=True
        ))
        now[0] += 1
        await drive(connecting, p)
        manual = p.session.interactive_session
        assert manual is not None and manual is not successor and manual.usable and manual.admission is None
        await p.hass.services.async_call("button", "press", {"entity_id": refresh}, blocking=True)
        assert manual.usable and p.session.interactive_session is manual
        assert [bytes(x.data) for x in p.wire.calls if isinstance(x, BluetoothGATTWriteRequest)] == list(QUERIES) * 3
        p.wire.emit(BluetoothDeviceConnectionResponse(address=TARGET, connected=False))
        await manual._join()
        assert manual.phase == "closed" and manual.close_reason == "link_lost"
        assert manual.cleanup_result == "success"
        await p.hass.async_block_till_done()
        original_last_sync = p.session.last_sync
        assert original_last_sync is not None
        archived = dict(p.hass.states.get(steps).attributes["archived_daily_steps"])
    # An unresolved safety record is separate from disposable drafts and archive
    # storage. An options reload must neither clear it nor trigger native IO.
    safety = p.session.alarm_safety
    await safety.async_pending()
    saved_barrier = safety.path.read_bytes()
    wire_calls = list(p.wire.calls)
    form = await p.hass.config_entries.options.async_init(p.watch.entry_id)
    await p.hass.config_entries.options.async_configure(
        form["flow_id"],
        {
            "auto_read_steps": False,
            "auto_read_all": False,
            "auto_connect_retained": False,
        },
    )
    await p.hass.async_block_till_done()
    p.session = p.watch.runtime_data
    assert p.session.auto_reader is None and p.session.interactive_session is None
    assert (
        not p.session.alarm_draft.pending and p.session.alarm_draft.needs_reconciliation
    )
    assert (
        p.session.alarm_safety.blocked
        and p.session.alarm_safety.path.read_bytes() == saved_barrier
    )
    assert p.wire.calls == wire_calls
    assert p.session.last_sync == original_last_sync
    assert not p.session.tasks and not p.session.lock.locked()
    assert not p.runtime.disconnect_callbacks
    p.bleak.assert_not_called()
    state = p.hass.states.get(steps).as_dict()
    assert state["attributes"]["archive_restored"] is True
    assert state["attributes"]["archived_daily_steps"] == archived
    assert state["attributes"]["fresh"] is False
    assert {
        e.entity_id
        for e in registry.entities.values()
        if e.config_entry_id == p.watch.entry_id
    } == {e.entity_id for e in selected}
