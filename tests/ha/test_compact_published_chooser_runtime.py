"""Actual HA serialized state -> pinned stock TS bodies; external wire only fake.

Source-extracted consumer with inert DOM/confirmation adapters, not browser E2E.
"""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess

from homeassistant.config_entries import ConfigEntryState

from tests.dashboard.test_compact_frontend import GATE, PINS
from tests.dashboard.test_generator import generator, ROOT
from tests.ha.test_compact_time_runtime import AUTO_TIME_KEYS, compact, native
from tests.ha.test_first_native_fault_runtime import AUTOMATIC_IDLE
from tests.ha.test_native_interactive_ui_runtime import connect_ui, entities


async def test_old45_initial_published_contract_is_unchanged(compact):
    p = compact
    mapping = entities(p)
    old = {key: {'entity_id': entry.entity_id, 'unique_id': entry.unique_id,
                 'original_name': entry.original_name,
                 'state': p.hass.states.get(entry.entity_id).state,
                 'attributes': dict(p.hass.states.get(entry.entity_id).attributes)}
           for key, entry in mapping.items() if key not in set(EXPECTED) | AUTO_TIME_KEYS}
    assert len(old) == 45 and len(mapping) == 48 + len(AUTO_TIME_KEYS)
    attrs = old['interactive_connected']['attributes']
    assert {key: attrs.pop(key) for key in AUTOMATIC_IDLE} == AUTOMATIC_IDLE
    digest = hashlib.sha256(json.dumps(old, sort_keys=True, default=str).encode()).hexdigest()
    assert digest == '2300be1a6ac6b142d2f5167463250b69317c76d4507b81f8f8619f42f00f9e4b'
    assert not p.wire.calls

EXPECTED = {
    'primary_time_zone': ['UTC', 'Europe/Paris', 'Europe/Madrid'],
    'secondary_time_zone': ['UTC', 'Asia/Tokyo'],
    'time_format_setting': ['12h', '24h'],
}

# Reuse the hash-checked extractor, never the older manufactured state fixture.
CONSUMER = GATE.split('const config=')[0] + r"""
const input=JSON.parse(fs.readFileSync(dashboardPath,'utf8'));
const panels=input.dashboard.views[0].cards[0].cards.filter(c=>c.type==='horizontal-stack'&&c.cards.some(b=>b.entity?.endsWith('time_format_setting')));
assert.equal(panels.length,1);const controls=panels[0].cards;
(async()=>{
 let rendered=0,opened=0,cancelled=0;const dispatched=[];
 for(const [phase,states] of Object.entries(input.phases)){
  for(const card of controls){
   const state=states[card.entity];assert(state);
   const hass={user:{id:'test'},states,services:{},callService:(...a)=>calls.push(a),
    formatEntityName:()=>card.name,formatEntityState:(s,o)=>o||s.state};
   const s=new Select();s.hass=hass;s.stateObj=state;
   const view=s.render();const text=view.strings.join('');
   assert(text.includes('@wa-select='));
   const index=view.strings.findIndex(v=>v.endsWith('.options='));
   assert(index>=0);assert.equal(JSON.stringify(view.values[index]),
    JSON.stringify(state.attributes.options.map(o=>({value:o,label:o}))));
   const disabled=view.strings.findIndex(v=>v.endsWith('.disabled='));
   assert.equal(view.values[disabled],state.state==='unavailable');rendered++;
   const b=new Button();b.hass=hass;b._stateObj=state;b.setConfig(card);b.render();
   assert.equal(calls.length,0);events.length=0;
   context.confirmResult=false;b._handleAction({detail:{action:'tap'}});
   await Promise.all(pending.splice(0));assert.equal(calls.length,0);
   assert.equal(events.filter(e=>e.type==='hass-more-info').length,0);cancelled++;
   events.length=0;context.confirmResult=true;b._handleAction({detail:{action:'tap'}});
   await Promise.all(pending.splice(0));assert.equal(calls.length,0);
   assert.equal(events.filter(e=>e.type==='hass-more-info').length,1);
   assert.equal(events.find(e=>e.type==='hass-more-info').detail.entityId,card.entity);opened++;
   events.length=0;
   for(const option of [undefined,state.state,'invalid']){
    await s._selectedOptionChanged({detail:{item:{value:option}}});assert.equal(calls.length,0);
   }
   if(phase==='connected'){
    const option=card.entity.endsWith('primary_time_zone')?'Europe/Madrid':
     card.entity.endsWith('time_format_setting')?'24h':'UTC';
    assert(state.attributes.options.includes(option));assert.notEqual(option,state.state);
    await s._selectedOptionChanged({detail:{item:{value:option}}});
    assert.equal(JSON.stringify(calls),JSON.stringify([
     ['select','select_option',{option},{entity_id:state.entity_id}]]));
    dispatched.push(calls[0]);calls.length=0;
   }
  }
 }
 console.log(JSON.stringify({rendered,opened,cancelled,dispatched}));
})().catch(e=>{console.error(e);process.exitCode=1;});
"""


async def test_actual_published_options_and_diagnostics_drive_stock_chooser(compact, tmp_path):
    p = compact
    source = os.environ['CASIO_FRONTEND_SOURCE']
    manifest = json.loads((ROOT / 'tests/dashboard/frontend-manifest.json').read_text())
    assert manifest['tag'] == '20260826.7'
    assert manifest['commit'] == '380e9b5a81ada29a1d187b4123c54fb3d6fbcc89'
    for relative, expected in (manifest['files'] | PINS).items():
        assert hashlib.sha256((Path(source) / relative).read_bytes()).hexdigest() == expected
    mapping = entities(p)
    assert len(mapping) == 48 + len(AUTO_TIME_KEYS)
    registry = [dict(config_entry_id=p.watch.entry_id, platform='casio_abl100',
                     unique_id=e.unique_id, entity_id=e.entity_id, disabled_by=e.disabled_by)
                for e in mapping.values()]
    dashboard = generator().build_dashboard(registry, p.watch.entry_id, 'en')
    phases = {}

    def capture(phase, unavailable=False):
        records = {}
        for key, options in EXPECTED.items():
            record = p.hass.states.get(mapping[key].entity_id).as_dict()
            attrs = record['attributes']
            assert attrs.get('options') == options, 'HA must publish canonical select options'
            expected = p.session.clock_draft.attributes(p.session) | {
                'target_only': False, 'fresh': False, 'last_read': None,
                'value_semantics': ('observed_configuration_not_running_clock'
                    if key == 'time_format_setting' else 'compatible_named_configuration_not_city_identity'),
            }
            assert {k: attrs[k] for k in expected} == expected
            assert record['state'] == ('unavailable' if unavailable else 'unknown')
            records[record['entity_id']] = dict(record)
        phases[phase] = records
        assert not p.wire.clock_sets

    capture('initial')
    assert not p.wire.calls
    await connect_ui(p)
    capture('connected')
    p.session.clock_draft.applying = True
    p.session._notify()
    capture('busy', unavailable=True)
    p.session.clock_draft.applying = False
    # Native ConfigEntry callback publishes real unavailable capabilities.
    p.watch._async_set_state(p.hass, ConfigEntryState.NOT_LOADED, None)
    capture('unavailable', unavailable=True)
    p.watch._async_set_state(p.hass, ConfigEntryState.LOADED, None)
    payload = tmp_path / 'published.json'
    # Keep every producer attribute and timestamp; only JSON-encode datetimes.
    payload.write_text(json.dumps({'dashboard': dashboard, 'phases': phases}, default=str))
    before = list(p.wire.calls)
    result = await asyncio.to_thread(
        subprocess.run, ['node', '-e', CONSUMER, source, str(payload)],
        text=True, capture_output=True, timeout=30, check=False)
    if evidence := os.environ.get('CASIO_Q1_EVIDENCE'):
        retained = Path(evidence)
        (retained / 'published.json').write_bytes(payload.read_bytes())
        (retained / 'consumer.stdout').write_text(result.stdout)
        (retained / 'consumer.stderr').write_text(result.stderr)
        (retained / 'consumer-exit.json').write_text(json.dumps({'exit': result.returncode}))
    assert result.returncode == 0, result.stdout + result.stderr
    assert not result.stderr
    observed = json.loads(result.stdout)
    assert {k: observed[k] for k in ('rendered', 'opened', 'cancelled')} == dict(
        rendered=12, opened=12, cancelled=12)
    assert p.wire.calls == before and not p.wire.clock_sets
    assert len(observed['dispatched']) == 3
    for domain, service, data, target in observed['dispatched']:
        assert domain == 'select' and service == 'select_option'
        await p.hass.services.async_call(domain, service, data | target, blocking=True)
    assert {key: p.hass.states.get(mapping[key].entity_id).state for key in EXPECTED} == {
        'primary_time_zone': 'Europe/Madrid', 'secondary_time_zone': 'UTC',
        'time_format_setting': '24h'}
    assert p.wire.clock_sets
    assert {request.address for request in p.wire.clock_sets} == {
        int(p.watch.unique_id.replace(':', ''), 16)}
    await p.session.close_interactive()
