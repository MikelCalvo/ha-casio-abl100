"""Pinned upstream source-extracted action gate, not a browser or live HA test.

Set CASIO_FRONTEND_SOURCE and TYPESCRIPT_PATH to run; never downloads sources.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess

import pytest

from tests.dashboard.test_auto_time_controls import ROWS
from tests.dashboard.test_clock_controls import rows
from tests.dashboard.test_generator import ENTRY, ROOT, generator

# Additional exact upstream bytes beyond the pre-existing dashboard manifest.
PINS = {
    "src/state-summary/state-card-select.ts": "73385cc73f1e17ace61ae94ace7b0cf2527077e6c1ccb75b79dab202991aab2f",
    "src/data/select.ts": "850e803c48fa7df8f0582e33fd0429b56e3d5df069fe0b839cde266d39c24633",
    "src/dialogs/more-info/ha-more-info-info.ts": "49692b00e826b9446bfa3af9287da2b849581a82619ccaaee8c6277d7d87a3a0",
    "src/dialogs/more-info/const.ts": "364db6208a38fc825ef5a104c528b4579ba05e1e2af3fc0fdfd4b9f4c7989db4",
    "src/state-summary/state-card-content.ts": "402784133dcda5a6fa25d44d75d64cdd0162cdee37ab6a83ed21d0b0ba0a5bde",
    "src/common/entity/state_card_type.ts": "37bfc03afdc61c1a6ef5554fb1dc92ab4be93c1b662593479cb9d6e75fdf542b",
    "src/panels/lovelace/entity-rows/hui-simple-entity-row.ts": "9544418477ce9e614cbaf94d34f5b828e698ad0cfd9190b98f8d205acc501753",
    "src/panels/lovelace/components/hui-generic-entity-row.ts": "d35bc4d818e23d623cad263938e014196f45ebe9c4d5c5578f98c412a76d004d",
}

# Execute the pinned TS bodies with inert UI/transport adapters. Retain the
# upstream branching, confirmation ordering, target selection and service call.
GATE = r"""
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const assert=require('node:assert/strict'),ts=require(process.env.TYPESCRIPT_PATH||'typescript');
const [root,dashboardPath]=process.argv.slice(1);
const read=p=>fs.readFileSync(path.join(root,p),'utf8');
function source(p){return ts.createSourceFile(p,read(p),ts.ScriptTarget.Latest,true,ts.ScriptKind.TS);}
function methods(p,names){const sf=source(p),cls=sf.statements.find(ts.isClassDeclaration);return names.map(name=>{const m=cls.members.find(n=>ts.isMethodDeclaration(n)&&n.name.getText(sf)===name);assert(m,`Missing method ${name}`);return m.getText(sf);}).join('\n');}
function declaration(p,name){const sf=source(p),s=sf.statements.find(n=>ts.isVariableStatement(n)&&n.declarationList.declarations.some(d=>d.name.getText(sf)===name));assert(s);return s.getText(sf).replace(/^export /,'');}
const calls=[],events=[],confirmations=[],pending=[];
const html=(strings,...values)=>({strings:[...strings],values});
const context=vm.createContext({
 html,nothing:null,EMPTY_STATE_OBJ:{},ifDefined:v=>v,styleMap:v=>v,
 actionHandler:v=>v,hasAction:c=>c&&c.action!=='none',
 createEntityNotFoundWarning:()=>{throw Error('Missing entity')},
 isValidEntityId:v=>/^[a-z_]+\.[a-z0-9_]+$/.test(v),
 computeStateName:s=>s.entity_id,UNAVAILABLE:'unavailable',
 fireEvent:(node,type,detail)=>{events.push({type,detail});if(type==='hass-action')pending.push(context.handleAction(node,node.hass,detail.config,detail.action));},
 forwardHaptic:()=>{},showToast:()=>{throw Error('Unexpected toast')},
 showConfirmationDialog:async(node,config)=>{confirmations.push(config);return context.confirmResult;},
 toggleEntity:()=>{throw Error('Selector must not toggle')},
 confirmResult:false,
});
function evaluate(s){return vm.runInContext(ts.transpileModule(s,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.None}}).outputText,context);}
const buttonPath='src/panels/lovelace/cards/hui-button-card.ts';
evaluate(declaration('src/common/const.ts','DOMAINS_TOGGLE'));
evaluate(declaration('src/common/entity/compute_domain.ts','computeDomain'));
evaluate(declaration(buttonPath,'getEntityDefaultButtonAction'));
evaluate(declaration('src/panels/lovelace/common/handle-action.ts','handleAction')+'\nglobalThis.handleAction=handleAction;');
evaluate(declaration('src/data/select.ts','setSelectOption'));
const Button=evaluate(`(class {_computeColor(){return undefined;} ${methods(buttonPath,['setConfig','render','_handleAction'])}})`);
const Select=evaluate(`(class {${methods('src/state-summary/state-card-select.ts',['render','_selectedOptionChanged'])}})`);
const config=JSON.parse(fs.readFileSync(dashboardPath,'utf8'));
const configCards=card=>[card, ...(card.cards||[]).flatMap(configCards)];
const controls=config.views[0].cards.flatMap(configCards).filter(
 c=>c.type==='button'&&c.tap_action.action==='more-info');
assert.equal(controls.length,3); // Compact rows are exercised in real Chrome.
(async()=>{
 let rendered=0,confirmed=0,rejected=0,selected=0;
 for(const card of controls){
  const auto=card.entity.startsWith('select.renamed_casio_auto_');
  const isNumber=card.entity.startsWith('number.');
  const [before,after]=auto?['disabled','enabled']:['old','new'];
  const state={entity_id:card.entity,state:isNumber?'30':before,attributes:{options:[before,after]}};
  const hass={user:{id:'test'},states:{[card.entity]:state},services:{},
   callService:(...a)=>calls.push(a),formatEntityName:()=>card.name,
   formatEntityState:(s,o)=>o||s.state};
  const b=new Button();b.hass=hass;b._stateObj=state;b.setConfig(card);
  assert.equal(b._config.show_icon,false);assert.equal(b._config.show_state,!auto&&!isNumber);
  assert.equal(b._config.tap_action.action,'more-info');
  const view=b.render();assert.equal(view.values.some(v=>v?.strings?.join('').includes('class="state"')),!auto&&!isNumber);
  assert.equal(calls.length,0);assert.equal(events.length,0);rendered++;
  context.confirmResult=false;b._handleAction({detail:{action:'tap'}});await Promise.all(pending.splice(0));
  assert.equal(confirmations.at(-1).text,card.tap_action.confirmation.text);
  assert.equal(events.filter(e=>e.type==='hass-more-info').length,0);assert.equal(calls.length,0);rejected++;
  events.length=0;context.confirmResult=true;b._handleAction({detail:{action:'tap'}});await Promise.all(pending.splice(0));
  assert.equal(events.filter(e=>e.type==='hass-more-info').length,1);
  assert.equal(events.find(e=>e.type==='hass-more-info').detail.entityId,card.entity);
  assert.equal(calls.length,0);confirmed++;events.length=0;
  for(const action of ['hold','double_tap']){b._handleAction({detail:{action}});await Promise.all(pending.splice(0));assert.equal(events.filter(e=>e.type==='hass-more-info').length,0);events.length=0;}
  // Number's native editor is not in this pinned source closure; only its
  // confirmation and more-info path are exercised here.
  if(isNumber)continue;
  const s=new Select();s.hass=hass;s.stateObj=state;
  const renderedSelect=s.render();assert(renderedSelect.strings.join('').includes('@wa-select='));
  assert(renderedSelect.values.includes(s._selectedOptionChanged));assert.equal(calls.length,0);
  for(const option of [undefined,before,'invalid']){await s._selectedOptionChanged({detail:{item:{value:option}}});assert.equal(calls.length,0);}
  await s._selectedOptionChanged({detail:{item:{value:after}}});
  assert.equal(JSON.stringify(calls),JSON.stringify([['select','select_option',{option:after},{entity_id:card.entity}]]));selected++;calls.length=0;
 }
 const contents=read('src/state-summary/state-card-content.ts');
 assert(contents.includes('"state-card-" + stateCardType(this.hass, this.stateObj)'));
 assert(contents.includes('import "./state-card-select"'));
 evaluate(declaration('src/dialogs/more-info/const.ts','DOMAINS_NO_INFO'));
 evaluate(declaration('src/dialogs/more-info/const.ts','DOMAINS_WITH_NEW_MORE_INFO'));
 evaluate(declaration('src/common/const.ts','DOMAINS_WITH_CARD'));
 assert(evaluate('!DOMAINS_NO_INFO.includes("select") && !DOMAINS_WITH_NEW_MORE_INFO.includes("select") && DOMAINS_WITH_CARD.includes("select")'));
 assert(read('src/dialogs/more-info/ha-more-info-info.ts').includes('<state-card-content'));
 assert.deepEqual(config.views.map(v=>v.path),['watch']);
 console.log(JSON.stringify({rendered,confirmed,rejected,selected,frontend:'20260826.7',kind:'source-extracted, inert adapters; NOT browser E2E'}));
})().catch(e=>{console.error(e);process.exitCode=1;});
"""


@pytest.mark.parametrize("language", ["es", "en"])
def test_pinned_stock_button_confirmation_and_native_select_dispatch(tmp_path, language):
    source = os.environ.get("CASIO_FRONTEND_SOURCE")
    if not source:
        pytest.skip("Set CASIO_FRONTEND_SOURCE for pinned upstream source gate")
    assert source is not None
    manifest = json.loads((ROOT / "tests/dashboard/frontend-manifest.json").read_text())
    assert manifest["tag"] == "20260826.7"
    assert manifest["commit"] == "380e9b5a81ada29a1d187b4123c54fb3d6fbcc89"
    for relative, expected in (manifest["files"] | PINS).items():
        assert hashlib.sha256((Path(source) / relative).read_bytes()).hexdigest() == expected
    dashboard = tmp_path / "compact.json"
    dashboard.write_text(json.dumps(generator().build_dashboard(rows(settings=True) + ROWS, ENTRY, language)))
    result = subprocess.run(["node", "-e", GATE, source, str(dashboard)],
                            text=True, capture_output=True, timeout=30, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not result.stderr
    assert json.loads(result.stdout) == {
        "rendered": 3, "confirmed": 3, "rejected": 3, "selected": 3,
        "frontend": "20260826.7", "kind": "source-extracted, inert adapters; NOT browser E2E",
    }
