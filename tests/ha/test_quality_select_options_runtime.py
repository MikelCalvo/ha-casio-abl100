"""Reviewer missing-boundary regression; fake external wire, real HA state."""
import json
from pathlib import Path
from tests.ha.test_native_alarm_runtime import native

async def test_three_native_selects_publish_required_options(native):
    p=native
    from homeassistant.helpers import entity_registry as er
    expected={"primary_time_zone":["UTC","Europe/Paris","Europe/Madrid"],
              "secondary_time_zone":["UTC","Asia/Tokyo"],
              "time_format_setting":["12h","24h"]}
    selected={e.unique_id.removeprefix(p.watch.unique_id+"_"):e for e in er.async_get(p.hass).entities.values() if e.config_entry_id==p.watch.entry_id}
    observed={}
    for key,options in expected.items():
        s=p.hass.states.get(selected[key].entity_id)
        observed[key]={"state":s.state,"options_present":"options" in s.attributes,
                       "options":s.attributes.get("options"),"attribute_keys":sorted(s.attributes)}
    Path(__file__).resolve().parents[3].joinpath('observed.json').write_text(json.dumps({"selects":observed,"wire_calls":len(p.wire.calls)},indent=2)+"\n")
    assert len(p.wire.calls)==0
    assert {k:v["options"] for k,v in observed.items()}==expected, "Real HA published select options must feed stock state-card-select"
