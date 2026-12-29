"""Real HA registries + generator; only external native IO is synthetic.

Run separately from the repository's stub-based suites. This is NOT visual E2E.
"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.casio_abl100 import DOMAIN

# Import fixtures exactly; no reimplementation of integration or HA behavior.
from tests.ha.test_native_alarm_runtime import SOURCE, native as native
from tests.ha.test_unified_sync_runtime import unified as unified, drive, assert_clean
from tests.dashboard.test_generator import (
    DOMAINS,
    generator,
    references,
    attribute_rows,
    cli,
)

from tests.dashboard.test_clock_controls import DOMAINS as CLOCK_DOMAINS, SETTING_DOMAINS

CLOCK_KEYS = set(CLOCK_DOMAINS)
AUTO_TIME_DOMAINS = {'auto_time_setting': 'select', 'auto_time_adjustment_minute': 'number'}
SETTING_KEYS = set(SETTING_DOMAINS) | set(AUTO_TIME_DOMAINS)


async def test_fresh_setup_offers_only_connect_for_a_free_link(unified):
    """Actual idle producer state offers Connect, not Refresh or Close."""
    from tests.dashboard.test_connection_actions import visible_buttons

    p = unified
    registry = er.async_get(p.hass)
    selected = [
        entry for entry in registry.entities.values()
        if entry.config_entry_id == p.watch.entry_id
    ]
    keys = {
        entry.unique_id.removeprefix(p.watch.unique_id + "_"): entry
        for entry in selected
    }
    link = p.hass.states.get(keys["interactive_connected"].entity_id)
    connect = p.hass.states.get(keys["connect_interactive"].entity_id)
    assert link.state == "unknown" and link.attributes["phase"] == "idle"
    assert connect.state != "unavailable"
    rows = [entry.as_partial_dict for entry in registry.entities.values()]
    wire_count = len(p.wire.calls)
    panel = generator().build_dashboard(rows, p.watch.entry_id, language="es")
    states = {entry.entity_id: {'state': s.state, **s.attributes} for entry in selected
              if (s := p.hass.states.get(entry.entity_id)) is not None}
    daily = panel["views"][0]
    controls = visible_buttons(daily["cards"][0], states)
    connection = {keys[key].entity_id for key in ('connect_interactive', 'close_interactive', 'read_interactive')}
    assert {b['entity'] for b in controls} & connection == {connect.entity_id}
    assert keys['watch_connection'].entity_id not in set(references(daily))
    assert len(p.wire.calls) == wire_count
    assert_clean(p)


async def test_manual_connect_button_updates_generated_heading(unified):
    from homeassistant.helpers.template import Template
    from tests.ha.test_native_alarm_runtime import spin_until

    p = unified
    registry = er.async_get(p.hass)
    rows = [entry.as_partial_dict for entry in registry.entities.values()]
    keys = {entry.unique_id.removeprefix(p.watch.unique_id + "_"): entry.entity_id
            for entry in registry.entities.values() if entry.config_entry_id == p.watch.entry_id}
    panel = generator().build_dashboard(rows, p.watch.entry_id, language="es")
    template = Template(panel["views"][0]["cards"][0]["cards"][0]["content"], p.hass)

    def link():
        return p.hass.states.get(keys["interactive_connected"])

    def heading():
        return template.async_render().splitlines()[2]

    def press(key):
        return p.hass.services.async_call("button", "press", {"entity_id": keys[key]}, blocking=True)

    idle = heading()
    p.wire.hold_at = "services"
    task = asyncio.create_task(press("connect_interactive"))
    try:
        await spin_until(lambda: task.done() or link().attributes["phase"] == "waiting")
        assert not task.done() and not p.wire.calls
        waiting = heading()
        p.wire.raw()
        await spin_until(lambda: task.done() or (
            p.wire.entered.is_set() and link().attributes["phase"] == "connecting"))
        assert not task.done() and p.wire.entered.is_set()
        assert p.session.interactive_session.link_state == "connected"
        assert link().attributes["phase"] == "connecting" and link().attributes["usable"] is False
        connecting = heading()
        p.wire.release.set()
        await asyncio.wait_for(task, 5)
        assert link().attributes["usable"] is True
        ready = heading()
    finally:
        p.wire.release.set()
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        if p.session.interactive_session is not None and p.session.interactive_session.active:
            await asyncio.wait_for(press("close_interactive"), 5)
    assert_clean(p)
    assert heading() == idle
    assert (waiting, connecting, ready) == (
        "**Esperando al reloj** · Abre CNCT en el reloj.",
        "**Conectando…**",
        "**Conectado** · El reloj está listo.",
    )


async def test_activity_heading_distinguishes_restored_steps_from_a_new_read(unified):
    from homeassistant.helpers.template import Template

    p = unified
    registry = er.async_get(p.hass)
    rows = [entry.as_partial_dict for entry in registry.entities.values()]
    keys = {entry.unique_id.removeprefix(p.watch.unique_id + "_"): entry.entity_id
            for entry in registry.entities.values() if entry.config_entry_id == p.watch.entry_id}
    panel = generator().build_dashboard(rows, p.watch.entry_id, language="es")
    template = Template(panel["views"][0]["cards"][0]["cards"][0]["content"], p.hass)
    label = "Pasos: último dato conocido · pendiente de actualizar."
    step_id = keys["steps_today"]

    async def read():
        task = asyncio.create_task(p.hass.services.async_call(
            "button", "press", {"entity_id": keys["read_all"]}, blocking=True))
        await drive(task, p)
        await p.hass.async_block_till_done()
        assert p.session.sync_result == "success"
        assert p.hass.states.get(step_id).attributes["fresh"] is True

    await read()
    initial = p.hass.states.get(step_id).state
    assert initial == "1485"
    assert label not in template.async_render()
    wire_calls = tuple(p.wire.calls)
    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    p.session = p.watch.runtime_data
    await p.hass.async_block_till_done()
    restored = p.hass.states.get(step_id)
    assert (restored.state, restored.attributes["fresh"]) == (initial, False)
    assert tuple(p.wire.calls) == wire_calls
    stale_heading = template.async_render()
    await read()
    assert p.hass.states.get(step_id).state == initial
    assert label not in template.async_render()
    assert_clean(p)
    assert label in stale_heading


@pytest.mark.parametrize("language", ["es", "en"])
async def test_real_registry_renames_two_entries_retained_identity_and_public_attributes(
    unified,  # noqa: F811 - imported pytest fixture dependency
    language,
    tmp_path,
):
    p = unified
    registry = er.async_get(p.hass)

    def selected():
        return [
            e
            for e in registry.entities.values()
            if e.config_entry_id == p.watch.entry_id
        ]

    original_domains = {**DOMAINS, "watch_connection": "switch", **CLOCK_DOMAINS}
    assert len(original_domains) == 45 and len(SETTING_DOMAINS) == 3
    expected_domains = original_domains | SETTING_DOMAINS | AUTO_TIME_DOMAINS
    assert len(selected()) == len(original_domains) + len(SETTING_KEYS)
    keys = {e.unique_id.removeprefix(p.watch.unique_id + "_"): e for e in selected()}
    assert set(keys) == set(expected_domains)
    assert {key: e.domain for key, e in keys.items()} == expected_domains

    # Populate real public state through HA service and installed native client.
    task = asyncio.create_task(
        p.hass.services.async_call(
            "button", "press", {"entity_id": keys["read_all"].entity_id}, blocking=True
        )
    )
    await drive(task, p)
    await p.hass.async_block_till_done()
    assert p.session.sync_result == "success"

    other = MockConfigEntry(
        domain=DOMAIN,
        title="Other watch",
        unique_id="AA:BB:CC:DD:EE:01",
        data={"address": "AA:BB:CC:DD:EE:01"},
    )
    other.add_to_hass(p.hass)  # after initial domain setup: no duplicate setup
    with patch(
        "custom_components.casio_abl100.bluetooth.async_ble_device_from_address",
        side_effect=lambda _hass, address, **kw: SimpleNamespace(
            address=address, name="ABL-100WE", details={"source": SOURCE}
        ),
    ):
        assert await p.hass.config_entries.async_setup(other.entry_id)
        await p.hass.async_block_till_done()

        for index, entry in enumerate(sorted(selected(), key=lambda e: e.unique_id)):
            registry.async_update_entity(
                entry.entity_id, new_entity_id=f"{entry.domain}.my_watch_{index}"
            )
        await p.hass.async_block_till_done()
        before_ids = {e.entity_id for e in selected()}
        # Reconfigure preserves immutable identity; transport is deliberately different.
        p.hass.config.language = language
        p.hass.config_entries.async_update_entry(
            p.watch, data={"address": "AA:BB:CC:DD:EE:02"}
        )
        assert await p.hass.config_entries.async_reload(p.watch.entry_id)
        p.session = p.watch.runtime_data
        await p.hass.async_block_till_done()
        assert p.session.address != p.session.identity
        assert {e.entity_id for e in selected()} == before_ids

        # Changing transport invalidates cached observations by design. Obtain a
        # fresh synthetic native read at the new address before checking fields.
        keys = {
            e.unique_id.removeprefix(p.watch.unique_id + "_"): e for e in selected()
        }
        task = asyncio.create_task(
            p.hass.services.async_call(
                "button",
                "press",
                {"entity_id": keys["read_all"].entity_id},
                blocking=True,
            )
        )
        for _ in range(1000):
            if task.done():
                break
            p.wire.raw(int(p.session.address.replace(":", ""), 16))
            await asyncio.sleep(0)
        try:
            assert task.done(), "Synthetic read did not finish"
            await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        await p.hass.async_block_till_done()
        assert p.session.sync_result == "success"
        assert await p.hass.config_entries.async_reload(p.watch.entry_id)
        p.session = p.watch.runtime_data
        await p.hass.async_block_till_done()

        # HA's actual WebSocket/list row formatter, not invented registry dictionaries.
        rows = json.loads(
            json.dumps([entry.as_partial_dict for entry in registry.entities.values()])
        )
        wire_count = len(p.wire.calls)
        dashboard = generator().build_dashboard(
            rows, p.watch.entry_id, language=language
        )
        assert len(p.wire.calls) == wire_count
        source = tmp_path / "registry.json"
        await p.hass.async_add_executor_job(source.write_text, json.dumps(rows))
        result = await p.hass.async_add_executor_job(
            cli, source, "--entry-id", p.watch.entry_id, "--language", language
        )
        assert result.returncode == 0 and not result.stderr
        assert json.loads(result.stdout) == dashboard
        assert set(references(dashboard)) < before_ids
        assert {e.entity_id for e in selected()} == before_ids and len(before_ids) == 50
        foreign_ids = {
            e.entity_id
            for e in registry.entities.values()
            if e.config_entry_id == other.entry_id
        }
        assert len(foreign_ids) == len(expected_domains)
        assert not set(references(dashboard)) & foreign_ids
        from tests.dashboard.test_streamlined import walk
        daily = dashboard["views"][0]
        daily_refs = set(references(daily))
        assert {keys[k].entity_id for k in CLOCK_KEYS} & daily_refs == {keys["read_clock_configuration"].entity_id}
        setting_buttons = [n for n in walk(daily) if n.get("type") == "button"
                           and n.get("entity") in {keys[k].entity_id for k in SETTING_KEYS}]
        assert len(setting_buttons) == 3 + len(AUTO_TIME_DOMAINS)
        assert {n["entity"] for n in setting_buttons} == {keys[k].entity_id for k in SETTING_KEYS}
        assert all(n.get("show_state", False) == (n["entity"] not in {keys[k].entity_id for k in AUTO_TIME_DOMAINS})
                   and n["tap_action"]["action"] == "more-info"
                   and n["tap_action"]["confirmation"]["text"] for n in setting_buttons)
        from homeassistant.helpers.template import Template
        observed = keys['automatic_time_adjustment'].entity_id
        summary = next(n['content'] for n in walk(daily) if observed in n.get('content', ''))
        status = Template(summary, p.hass).async_render()
        if p.hass.states.get(observed).state in ('enabled', 'disabled'):
            assert ('sin confirmar' if language == 'es' else 'unconfirmed') in status
        assert not attribute_rows(dashboard)
        assert len(p.wire.calls) == wire_count
        assert all(
            p.hass.states.get(entity_id) is not None
            for entity_id in references(dashboard)
        )

        assert not p.hass.states.get(
            next(
                e.entity_id for e in selected() if e.unique_id.endswith("_steps_today")
            )
        ).attributes["fresh"]
        assert await p.hass.config_entries.async_unload(other.entry_id)
    assert_clean(p)
