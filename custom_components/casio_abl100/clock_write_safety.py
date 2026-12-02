"""Separate checked clock barrier; contains no desired values or replay intent."""
from .alarm_write_safety import AlarmWriteSafety, _read_record, _atomic_write


class ClockWriteSafety(AlarmWriteSafety):
    def __init__(self, hass, entry):
        super().__init__(hass, entry)
        self.path = self.path.with_name(self.path.name.replace('alarm_safety', 'clock_safety'))
        self.time_effect = 'not_submitted'
        self.visual_pending = False
        self.historical_time_unknown = False
        self.invalid_record = False
        self.auto_time_pending = False
        # A native release is a capability of this running entry and API
        # connection, not a durable assertion about future BLE traffic.
        self.auto_time_release = None

    async def async_load(self):
        try:
            record = await self._io(_read_record, self.path)
            if record is None:
                self.blocked = False
                return
            legacy_keys = {'version', 'binding', 'blocked', 'time_effect',
                           'visual_pending', 'historical_time_unknown'}
            if (type(record) is not dict
                    or set(record) not in (legacy_keys, legacy_keys | {'auto_time_pending'})
                    or ('auto_time_pending' in record
                        and (record['auto_time_pending'] is not True or record['blocked'] is not True))
                    or type(record['version']) is not int or record['version'] != 1
                    or record['binding'] != self.binding
                    or type(record['blocked']) is not bool
                    or type(record['visual_pending']) is not bool
                    or type(record['historical_time_unknown']) is not bool
                    or record['time_effect'] not in ('not_submitted', 'time_effect_unknown', 'att_completed')):
                raise ValueError('Invalid clock safety record')
            self.blocked = record['blocked']
            self.time_effect = record['time_effect']
            self.visual_pending = record['visual_pending']
            self.historical_time_unknown = record['historical_time_unknown']
            self.auto_time_pending = record.get('auto_time_pending', False)
        except Exception:
            self.blocked = self.invalid_record = True
            self.time_effect = 'time_effect_unknown'
            self.visual_pending = self.historical_time_unknown = True

    def _record(self, blocked):
        record = dict(version=1, binding=self.binding, blocked=blocked,
                      time_effect=self.time_effect, visual_pending=self.visual_pending,
                      historical_time_unknown=self.historical_time_unknown)
        if blocked and self.auto_time_pending:
            record['auto_time_pending'] = True
        return record

    async def save(self, blocked, guard=None):
        try:
            await self._io(_atomic_write, self.path, self._record(blocked))
            if guard:
                guard()
        except BaseException:
            self.blocked = True
            # A failed/cancelled clear may have replaced the file. Reblock and
            # join before returning; total storage failure is an honest limit.
            try:
                await self._io(_atomic_write, self.path, self._record(True))
            except BaseException:
                pass
            raise
        self.blocked = blocked
        if not blocked:
            self.auto_time_pending = False

    async def pending(self, guard, *, auto_time=False):
        if self.blocked:
            raise RuntimeError('Clock configuration reconciliation required')
        self.blocked = True
        self.auto_time_pending = auto_time
        if auto_time:
            self.auto_time_release = None
        await self.save(True, guard)

    async def pending_time(self, guard):
        self.time_effect = 'time_effect_unknown'
        self.visual_pending = self.historical_time_unknown = True
        await self.save(True, guard)

    async def complete(self, verified, guard, *, time_completed=False):
        if time_completed:
            self.time_effect = 'att_completed'
            self.visual_pending = True
        await self.save(not verified, guard)

    async def reconcile(self, guard, *, auto_time_read=False):
        if self.invalid_record:
            raise RuntimeError('Invalid clock safety record')
        if self.auto_time_pending and not auto_time_read:
            raise RuntimeError('Attributable auto-time configuration required')
        await self.save(False, guard)
