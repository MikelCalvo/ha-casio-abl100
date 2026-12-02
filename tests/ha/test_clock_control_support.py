"""Synthetic clock memory behind the real native API; no device IO."""
import asyncio
from aioesphomeapi.api_pb2 import BluetoothGATTWriteRequest
from tests.ha.test_native_alarm_editing_runtime import MemoryWire

LEGACY_CLOCK_KEYS = {
    'primary_time_draft', 'primary_time_zone_draft', 'secondary_standard_offset_draft',
    'sync_primary_time', 'apply_primary_time_draft', 'apply_secondary_offset_draft',
    'discard_clock_draft', 'read_clock_configuration',
}
COMPACT_TIME_KEYS = {'primary_time_zone', 'secondary_time_zone', 'time_format_setting'}
AUTO_TIME_KEYS = {'auto_time_setting', 'auto_time_adjustment_minute'}
CLOCK_KEYS = LEGACY_CLOCK_KEYS | COMPACT_TIME_KEYS | AUTO_TIME_KEYS
QUERIES = (b'\x1d\0', b'\x1e\0', b'\x1e\1')
DST = bytes.fromhex('1d a1 b2 02 83 45 67 89 ab cd ef 12 34 56 78')
HOME = bytes.fromhex('1e 00 a3 b4 04 04 02')
SECONDARY = bytes.fromhex('1e 01 c5 d6 fc 04 02')


class ClockWire(MemoryWire):
    def __init__(self):
        super().__init__()
        self.clock_memories = {}
        self.clock_sets = []
        self.clock_gets = []
        self.clock_mutate = None
        self.clock_duplicate = False
        self.clock_noise = None
        self.hold_clock = None
        self.clock_pending = []

    def clock_memory(self, address):
        return self.clock_memories.setdefault(address, dict(zip(QUERIES, (DST, HOME, SECONDARY))))

    def stage(self, request):
        if isinstance(request, BluetoothGATTWriteRequest) and request.handle == 61 and request.data[0] in (9, 0x1d, 0x1e):
            return 'clockset' + bytes(request.data[:2]).hex() if request.data[0] == 0x1e else 'clockset' + bytes(request.data[:1]).hex()
        return super().stage(request)

    def send_message(self, request):
        if isinstance(request, BluetoothGATTWriteRequest):
            raw = bytes(request.data)
            if request.handle == 61 and raw[0] in (9, 0x1d, 0x1e):
                self.calls.append(request)
                stage = self.stage(request)
                if self.before:
                    self.before(stage, request)
                if self.failure_stage == stage:
                    raise self.failure
                self.clock_sets.append(request)
                if raw[0] != 9:
                    key = b'\x1d\0' if raw[0] == 0x1d else raw[:2]
                    self.clock_memory(request.address)[key] = raw
                if self.clock_noise:
                    self.notify(request.address, 61, self.clock_noise)
                if self.hold_clock == stage:
                    self.entered.set()
                    self.clock_pending.append(request)
                else:
                    for response in self.responses(request):
                        self.emit(response)
                if self.after:
                    self.after(stage, request)
                return
            if request.handle != 61 and raw in QUERIES:
                self.calls.append(request)
                self.clock_gets.append(request)
                if self.failure_stage == self.stage(request):
                    raise self.failure
                frame = self.clock_memory(request.address)[raw]
                if self.clock_mutate and len(self.clock_gets) > 3:
                    frame = self.clock_mutate(raw, frame)
                self.notify(request.address, 61, frame)
                if self.clock_duplicate:
                    asyncio.get_running_loop().call_soon(self.notify, request.address, 61, frame)
                return
        super().send_message(request)

    def release_clock(self):
        self.hold_clock = None
        for request in self.clock_pending:
            for response in self.responses(request):
                self.emit(response)
        self.clock_pending.clear()


async def set_native(p, key, service, field, value):
    from tests.ha.test_native_interactive_ui_runtime import entities
    entity = entities(p)[key]
    await p.hass.services.async_call(entity.domain, service,
        {'entity_id': entity.entity_id, field: value}, blocking=True)


def attrs(p, key='apply_primary_time_draft'):
    from tests.ha.test_native_interactive_ui_runtime import entities
    return p.hass.states.get(entities(p)[key].entity_id).as_dict()['attributes']
