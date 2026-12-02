"""Observe real cold-start code-file and TZif reads, without adding delay."""
import builtins
from importlib.machinery import SourceFileLoader
from pathlib import Path
import sys
from threading import get_ident
from time import perf_counter

from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant_custom_component.common import MockConfigEntry


async def test_manual_off_cold_start_does_not_read_native_clock_code_on_loop(hass, enable_custom_integrations, monkeypatch):
    stem = 'custom_components.casio_abl100'
    assert stem+'.native_clock_edit' not in sys.modules
    main = get_ident()
    imported = []
    tzif = []
    orig_data, orig_open = SourceFileLoader.get_data, builtins.open

    def data(loader, path):
        start = perf_counter()
        result = orig_data(loader, path)
        if loader.name.startswith(stem+'.'):
            imported.append((loader.name.split('.')[-1], Path(path).suffix, get_ident() == main, len(result), round(1000*(perf_counter()-start),3)))
        return result

    def open_file(path, *args, **kwargs):
        result = orig_open(path, *args, **kwargs)
        if isinstance(path, str) and path.endswith(('Europe/Madrid', 'Europe/Paris')):
            tzif.append((Path(path).name, get_ident() == main))
        return result

    monkeypatch.setattr(SourceFileLoader, 'get_data', data)
    monkeypatch.setattr(builtins, 'open', open_file)
    entry = MockConfigEntry(domain='casio_abl100', title='Synthetic cold',
        data={'address': '00:01:02:03:04:05'}, unique_id='00:01:02:03:04:05',
        options=dict(auto_read_steps=False, auto_read_all=False, auto_connect_retained=False))
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED and entry.runtime_data.auto_reader is None
    clock = [event for event in imported if event[0] in ('native_clock_edit','clock_write','named_clock_profiles','settings_write','format_write')]
    print(f'PEER-COLD {clock=} {tzif=}')
    assert not any(is_loop for _name, is_loop in tzif), 'TZif bytes read on HA loop'
    # The baseline also loads some shared dependencies through platform
    # initialization. Isolate the native editor/writer unique to the new path.
    assert not any(event[2] for event in clock if event[0] in ('native_clock_edit','format_write')), 'New unconditional cold-start native clock module file read on HA loop while all modes OFF'
