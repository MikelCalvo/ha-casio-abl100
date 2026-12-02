"""SPEC-owned public HA probes: only external exchange and paths synthetic."""
import asyncio
from datetime import datetime,timezone
from types import SimpleNamespace
from uuid import UUID
from unittest.mock import patch
import threading
import pytest
from aioesphomeapi.api_pb2 import (BluetoothDeviceRequest,BluetoothDeviceConnectionResponse,
 BluetoothGATTGetServicesRequest,BluetoothGATTGetServicesResponse,BluetoothGATTGetServicesDoneResponse,
 BluetoothGATTNotifyRequest,BluetoothGATTNotifyResponse,BluetoothGATTWriteDescriptorRequest,
 BluetoothGATTWriteRequest,BluetoothGATTWriteResponse,BluetoothGATTNotifyDataResponse,
 BluetoothLERawAdvertisementsResponse)
from tests.ha.test_native_alarm_runtime import native, TARGET
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

Q=(b'\x1d\0',b'\x1e\0',b'\x1e\1')
D=bytes.fromhex('1d a1 b2 02 83 45 67 89 ab cd ef 12 34 56 78')
H=bytes.fromhex('1e 00 a3 b4 04 04 02')
S=bytes.fromhex('1e 01 c5 d6 fc 04 02')
T=datetime(2026,1,15,12,34,56,500000,tzinfo=timezone.utc)

class Wire:
    """Independent producer with actual request-provided reply predicates."""
    def __init__(self):
        self.handlers=set(); self.calls=[]; self.sets=[]; self.gets=[]
        self.memory=dict(zip(Q,(D,H,S))); self.noise_on=None
        self.hold_on=None; self.entered=asyncio.Event(); self.release=asyncio.Event()
    def add_message_callback(self,cb,types):
        key=(cb,types); self.handlers.add(key)
        return lambda:self.handlers.discard(key)
    def emit(self,msg):
        for cb,types in tuple(self.handlers):
            if type(msg) in types:cb(msg)
    def notify(self,data):
        self.emit(BluetoothGATTNotifyDataResponse(address=TARGET,handle=61,data=data))
    def raw(self):
        msg=BluetoothLERawAdvertisementsResponse(); msg.advertisements.add(address=TARGET,address_type=1); self.emit(msg)
    def send_message_callback_response(self,req,cb,types):
        remove=self.add_message_callback(cb,types); self.send_message(req); return remove
    def send_message(self,req):
        self.calls.append(req)
        if isinstance(req,BluetoothDeviceRequest):
            self.emit(BluetoothDeviceConnectionResponse(address=req.address,connected=int(req.request_type)!=1,mtu=512))
        elif isinstance(req,BluetoothGATTWriteRequest):
            raw=bytes(req.data)
            if req.handle==61:
                assert req.response is True
                self.sets.append(raw)
                if raw[0]!=9:self.memory[Q[0] if raw[0]==0x1d else raw[:2]]=raw
                if self.noise_on==raw[0]:self.notify(b'\xff')
            else:
                assert not req.response and raw in Q
                self.gets.append(raw); self.notify(self.memory[raw])
    def replies(self,req):
        if isinstance(req,BluetoothDeviceRequest):return [BluetoothDeviceConnectionResponse(address=req.address,connected=int(req.request_type)!=1,mtu=512)]
        if isinstance(req,BluetoothGATTGetServicesRequest):
            msg=BluetoothGATTGetServicesResponse(address=req.address)
            words=lambda s:[UUID(s).int>>64,UUID(s).int&((1<<64)-1)]
            service=msg.services.add(uuid=words('26eb000d-b012-49a8-b1f8-394fb2032b0f'),handle=50)
            for suffix,handle,props in [('002c',51,4),('002d',61,24)]:
                char=service.characteristics.add(uuid=words('26eb'+suffix+'-b012-49a8-b1f8-394fb2032b0f'),handle=handle,properties=props)
                if handle==61:char.descriptors.add(uuid=words('00002902-0000-1000-8000-00805f9b34fb'),handle=62)
            return [msg,BluetoothGATTGetServicesDoneResponse(address=req.address)]
        if isinstance(req,BluetoothGATTNotifyRequest):return [BluetoothGATTNotifyResponse(address=req.address,handle=req.handle)]
        return [BluetoothGATTWriteResponse(address=req.address,handle=req.handle)]
    async def send_messages_await_response_complex(self,requests,append,stop,types,timeout):
        future=asyncio.get_running_loop().create_future(); retained=[]
        def receive(msg):
            if append(msg):retained.append(msg)
            if stop(msg) and not future.done():future.set_result(retained)
        remove=self.add_message_callback(receive,types)
        try:
            for req in requests:
                self.send_message(req)
                if isinstance(req,BluetoothGATTWriteRequest) and req.data[0]==self.hold_on:
                    self.entered.set(); await self.release.wait()
                if not isinstance(req,BluetoothDeviceRequest):
                    for reply in self.replies(req):self.emit(reply)
            return await asyncio.wait_for(future,timeout)
        finally:remove()

@pytest.fixture
async def p(native):
    native.wire=native.api.wire=Wire()
    yield native

def ids(p):return {e.unique_id.removeprefix(p.watch.unique_id+'_'):e.entity_id for e in er.async_get(p.hass).entities.values() if e.config_entry_id==p.watch.entry_id}
async def press(p,key):await p.hass.services.async_call('button','press',{'entity_id':ids(p)[key]},blocking=True)
async def spin(predicate):
    async with asyncio.timeout(5):
        while not predicate():await asyncio.sleep(.001)
async def connect(p):
    task=asyncio.create_task(press(p,'connect_interactive'))
    async with asyncio.timeout(5):
        while not task.done():p.wire.raw(); await asyncio.sleep(.001)
    await task
async def stage(p):
    await p.hass.services.async_call('select','select_option',{'entity_id':ids(p)['primary_time_zone_draft'],'option':'Europe/Madrid'},blocking=True)
    await p.hass.services.async_call('datetime','set_value',{'entity_id':ids(p)['primary_time_draft'],'datetime':T.isoformat()},blocking=True)
async def state(p):
    await p.hass.async_block_till_done()
    return p.hass.states.get(ids(p)['apply_primary_time_draft']).as_dict()['attributes']

async def test_independent_primary_positive(p):
    await stage(p); await connect(p); await press(p,'apply_primary_time_draft')
    assert p.wire.sets==[D,H,S,bytes.fromhex('09 ea 07 01 0f 0d 22 38 04 80 01')]
    assert p.wire.gets==list(Q)*2
    a=await state(p)
    assert (a['operation_result'],a['config_result'],a['submitted_count'],a['att_completed_count'])==('att_completed','configuration_verified',4,4)
    await p.session.close_interactive()
    assert not p.wire.handlers and not p.session.tasks

async def test_ff_during_final09_ack_keeps_acknowledged_time_effect(p):
    await stage(p); await connect(p); p.wire.noise_on=9
    with pytest.raises(HomeAssistantError):await press(p,'apply_primary_time_draft')
    a=await state(p)
    assert a['att_completed_count']==4
    assert a['time_effect']=='att_completed',a


# C1 implementer-owned extensions; the positive and FF oracle above are copied
# unchanged from SPEC 674166dc02e977ee485c482c88f897d93e9f952c2c30ed043f1de170e4ca1b12.
import json

class FaultWire(Wire):
    def __init__(self):
        super().__init__()
        self.after09 = None
        self.lose09 = False

    async def send_messages_await_response_complex(self, requests, *args):
        final09 = any(isinstance(r, BluetoothGATTWriteRequest) and r.handle == 61
                      and bytes(r.data)[0] == 9 for r in requests)
        if final09 and self.lose09:
            for request in requests:
                self.send_message(request)
            raise TimeoutError('Synthetic missing ATT09')
        result = await super().send_messages_await_response_complex(requests, *args)
        if final09 and self.after09 is not None:
            self.after09()
        return result


@pytest.mark.parametrize('fault', ['ff', 'generation', 'persistence', 'lost_ack', 'zero_att'])
async def test_public_ack_fact_persisted_without_continuation(p, fault):
    p.wire = p.api.wire = FaultWire()
    await stage(p)
    await connect(p)
    original_client = p.runtime.client
    fired = []
    if fault == 'ff':
        p.wire.noise_on = 9
    if fault == 'generation':
        def replace_generation():
            fired.append('generation')
            p.runtime.client = SimpleNamespace(_get_connection=lambda: (_ for _ in ()).throw(
                AssertionError('successor touched')))
        p.wire.after09 = replace_generation
    if fault == 'lost_ack':
        p.wire.lose09 = True
    import custom_components.casio_abl100.clock_write_safety as storage
    original_write = storage._atomic_write
    def write(path, record):
        eligible = (record['time_effect'] == 'att_completed' if fault == 'persistence'
                    else not p.wire.sets)
        if fault in ('persistence', 'zero_att') and eligible and not fired:
            fired.append('persistence')
            raise OSError('Synthetic one-shot persistence failure')
        return original_write(path, record)
    try:
        with patch.object(storage, '_atomic_write', new=write):
            with pytest.raises(HomeAssistantError):
                await press(p, 'apply_primary_time_draft')
        a = await state(p)
        known = fault not in ('lost_ack', 'zero_att')
        effect = 'att_completed' if known else ('not_submitted' if fault == 'zero_att'
                                               else 'time_effect_unknown')
        count = 0 if fault == 'zero_att' else 4
        completed = 4 if known else (0 if fault == 'zero_att' else 3)
        assert a['time_effect'] == effect
        assert (a['submitted_count'], a['att_completed_count']) == (count, completed)
        assert a['operation_result'] == ('failed_before_write' if fault == 'zero_att' else 'unknown')
        assert a['config_result'] != 'configuration_verified'
        assert p.session.clock_draft.primary_time == T
        assert p.wire.sets == ([] if fault == 'zero_att' else
            [D, H, S, bytes.fromhex('09 ea 07 01 0f 0d 22 38 04 80 01')])
        assert p.wire.gets == list(Q)
        safety = p.session.clock_safety
        record = json.loads(safety.path.read_text())
        assert record['blocked'] is True and safety.blocked
        assert record['time_effect'] == effect
        if fault != 'zero_att':
            assert a['visual_check_pending'] and record['visual_pending'] is True
        assert safety._pending is None
        assert not p.wire.handlers and not p.session.tasks
        if fault in ('generation', 'persistence', 'zero_att'):
            assert len(fired) == 1
    finally:
        p.runtime.client = original_client
    assert await p.hass.config_entries.async_reload(p.watch.entry_id)
    p.session = p.watch.runtime_data
    safety = p.session.clock_safety
    assert safety.blocked and safety.time_effect == effect
    assert not p.wire.handlers and not p.session.tasks
    assert len(p.wire.sets) == count and p.wire.gets == list(Q)
