"""Finite clock operations borrowing the original retained native receiver."""
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo
from homeassistant.util import dt as dt_util
from .alarm_editing import operable
from .clock_editing import ClockOutcome, PROFILES
from .clock_write import (ClockConfigurationIntent, prepare_clock_configuration,
                          compare_clock_configuration, build_primary_time_command,
                          PRIMARY_TIME_MIN_YEAR, PRIMARY_TIME_MAX_YEAR)
from .native_alarm_adapter import FEATURES, PRIMARY, _unique, _uuid
from .sync_transport import _primary
from .settings import parse_zone_settings, parse_basic_settings, parse_auto_time_settings
from .settings_write import AutoTimeIntent, prepare_auto_time
from .format_write import FormatIntent, prepare_time_format, compare_time_format_readback
from .named_clock_profiles import prepare_named_secondary, associate_zone_intent

QUERIES = (b'\x1d\0', b'\x1e\0', b'\x1e\1')
PRIMARY_ACTIONS = ('apply_primary_time_draft', 'sync_primary_time', 'set_primary_zone')
_MODEL_EARLIEST = date(PRIMARY_TIME_MIN_YEAR - 1, 12, 30)
_MODEL_LATEST = date(PRIMARY_TIME_MAX_YEAR + 1, 1, 2)


def _approved_primary_profile(profile):
    return type(profile) is str and profile in PROFILES


def clock_handoff_eligible(request, *, manual_link, automatic_handoff, blocked, invalid_record,
                           auto_time_pending, madrid_rules):
    """Only veto known local failures here; never probe the wire or load TZif.

    Draft presence/shape and selector values were checked at public ingress.
    The owning executor still checks the exact calendar, live time, GATT,
    journal/release proof and the watch's freshly queried configuration.
    """
    action = request.action
    if blocked and action != 'read_clock_configuration':
        return False
    if action == 'set_auto_time':
        return manual_link  # Keep the existing no-RAW SET11 rule on every owner.
    if not automatic_handoff:
        return True
    if action == 'read_clock_configuration':
        # Ordinary uncertain writes can be reconciled by this GET-only read.
        return not invalid_record and not auto_time_pending
    if action in PRIMARY_ACTIONS:
        if not _approved_primary_profile(request.profile):
            return False
        if request.profile == 'Europe/Madrid' and madrid_rules is False:
            return False
        if action == 'apply_primary_time_draft':
            # Source and target UTC offsets are each < 24h in magnitude;
            # their dates can differ by at most two days. The native encoder
            # checks the exact calendar edges after real zone conversion.
            target = request.target
            return target is not None and _MODEL_EARLIEST <= target.date() <= _MODEL_LATEST
        return True
    return action in ('apply_secondary_offset_draft', 'set_secondary_zone', 'set_time_format')


def utcnow():
    return dt_util.utcnow()


@lru_cache(maxsize=1)
def madrid_binding():
    """Compare actual TZif transitions plus future rule, not equal offset aliases.

    System and packaged tzdata both use Python's own TZif loader. Compare the
    initial model state, every explicit transition in range and future rule.
    Fail closed if the runtime cannot provide the finite rule evidence.
    """
    from zoneinfo import _common, _tzpath
    def rules(name):
        path = _tzpath.find_tzfile(name)
        stream = open(path, 'rb') if path else _common.load_tzdata(name)
        with stream:
            indices, transitions, offsets, dst, _abbr, tail = _common.load_data(stream)
        start = datetime(2000, 1, 1, tzinfo=timezone.utc).astimezone(ZoneInfo(name))
        values = tuple((t, offsets[i], dst[i]) for t, i in zip(transitions, indices, strict=True)
                       if 946684800 <= t < 4102444800)
        return (start.utcoffset(), start.dst(), values, tail)
    try:
        return rules('Europe/Madrid') == rules('Europe/Paris')
    except Exception:
        return False


def primary_intent(reference, profile, baseline):
    if not _approved_primary_profile(profile):
        raise ValueError('Approved clock profile required')
    if profile == 'Europe/Madrid' and not madrid_binding():
        raise ValueError('Clock profile rules unavailable')
    command = build_primary_time_command(reference, profile)
    local = reference.astimezone(ZoneInfo(profile))
    active, effective = local.dst(), local.utcoffset()
    if active is None or effective is None or active < timedelta(0):
        raise ValueError('Unsupported clock DST')
    standard = effective - active
    step = timedelta(minutes=15)
    if standard % step or active % step:
        raise ValueError('Unsupported clock offset')
    minutes = standard // timedelta(minutes=1)
    increment, rule = (0, 0) if profile == 'UTC' else (4, 2)
    if baseline[1][5:] != bytes((increment, rule)) or minutes != (0 if profile == 'UTC' else 60):
        raise ValueError('Incompatible clock profile')
    if active not in (timedelta(0), timedelta(minutes=increment * 15)):
        raise ValueError('Incompatible active DST')
    return ClockConfigurationIntent(primary_offset_minutes=minutes,
        primary_dst_on=active > timedelta(0), primary_dst_auto=rule != 0), command


class ClockApplyView:
    def __init__(self, reader, adapter, request):
        self.reader, self.adapter, self.request = reader, adapter, request
        self.index = 0
        if request.action == 'set_time_format':
            self.query_sequence = (b'\x13',) * 2
        elif request.action == 'set_auto_time':
            self.query_sequence = (b'\x11',)
        elif request.action == 'read_clock_configuration':
            self.query_sequence = QUERIES + (b'\x13',)
            if reader.session.clock_safety.auto_time_pending:
                self.query_sequence += (b'\x11',)
        else:
            self.query_sequence = QUERIES * 2
        self.invalid = False
        self._receiver = None
        self.config_result = 'not_attempted'
        self.time_completed = False
        if request.action != 'read_clock_configuration':
            service = _unique(s for s in adapter.metadata.services if _uuid(s.uuid) == FEATURES)
            char = _unique(c for c in service.characteristics if _uuid(c.uuid) == PRIMARY)
            if not char.properties & 0x08 or char.handle != adapter.primary.handle:
                raise ValueError('Clock write capability unavailable')

    def guard(self):
        self.reader.guard()
        self.adapter.guard()
        if (not operable(self.reader.session)
                or self.reader.session.interactive_session is not self.reader.controller
                or self.invalid):
            raise ValueError('Clock operation no longer valid')

    @property
    def receiver(self):
        return self._receiver

    @receiver.setter
    def receiver(self, callback):
        self._receiver = callback
        self.adapter.receiver = self.receive

    def receive(self, value):
        raw = bytes(value)
        if self._receiver is not None:
            self._receiver(raw)
        elif (not raw or raw[0] in (0x13, 0x1d, 0x1e, 0xff)
              or (raw[0] == 0x11 and b'\x11' in self.query_sequence)):
            self.invalid = True

    async def query_primary(self, data):
        self.guard()
        if self.index >= len(self.query_sequence) or data != self.query_sequence[self.index]:
            raise ValueError('Unexpected clock query')
        if data == b'\x11' and self.reader.auto_time_early:
            raise ValueError('Automatic adjustment reply before GET11')
        self.index += 1
        await self.adapter.api.bluetooth_gatt_write(
            self.adapter.address, self.adapter.query.handle, data, False, 10)
        self.guard()

    async def group(self):
        self.guard()
        await self.adapter._ensure_primary_subscription()
        raw = await _primary(self, QUERIES, (15, 7, 7), lambda *frames: tuple(frames))
        snapshot = parse_zone_settings(*raw)
        self.guard()
        session = self.reader.session
        session.zone_snapshot = snapshot
        session.zone_last_sync = dt_util.utcnow()
        session.zones_fresh = True
        session._queue_observation_save('zones')
        self.reader.controller.publish()
        return raw

    async def basic_group(self):
        self.guard()
        await self.adapter._ensure_primary_subscription()
        raw = await _primary(self, (b'\x13',), (12,), lambda frame: frame)
        snapshot = parse_basic_settings(raw)
        self.guard()
        session = self.reader.session
        session.basic_settings_snapshot = snapshot
        session.basic_settings_last_sync = dt_util.utcnow()
        session.basic_settings_fresh = True
        session._queue_observation_save('basic_settings')
        self.reader.controller.publish()
        return raw

    async def auto_time_group(self):
        self.guard()
        if self.reader.auto_time_queried or self.reader.auto_time_early:
            raise ValueError('Unattributable automatic adjustment baseline')
        await self.adapter._ensure_primary_subscription()
        raw = await _primary(self, (b'\x11',), (15,), lambda frame: frame)
        self.guard()
        return raw

    def publish_auto_time(self, snapshot, observed_at):
        session = self.reader.session
        session.auto_time_snapshot = snapshot
        session.auto_time_last_sync = observed_at
        session.auto_time_fresh = True
        session._queue_observation_save('auto_time')
        self.reader.controller.publish()

    async def apply_auto_time(self):
        safety = self.reader.session.clock_safety
        request = self.request
        if not self.reader.auto_time_proxy_supported or not self.reader.controller.auto_time_manual_link:
            raise ValueError('Automatic adjustment requires a supported manual connection')
        baseline = await self.auto_time_group()
        plan = prepare_auto_time(baseline, AutoTimeIntent(
            enabled=request.auto_time_enabled, adjustment_minute=request.auto_time_minute))
        self.publish_auto_time(parse_auto_time_settings(baseline), dt_util.utcnow())
        if plan.frame is None:
            self.config_result = 'configuration_read'
            return self.outcome('unchanged')
        self.reader.session.auto_time_fresh = False
        self.reader.controller.publish()
        self.config_result = 'reconciliation_required'
        await safety.pending(self.guard, auto_time=True)
        await self.submit(plan.frame)
        # Any 11 on this link could be the SET echo. Neither ACK nor subsequent
        # matching bytes on this link can verify the write or retire the fence.
        return self.outcome('att_completed')

    async def apply_format(self):
        safety = self.reader.session.clock_safety
        baseline = await self.basic_group()
        plan = prepare_time_format(baseline, FormatIntent(self.request.time_format))
        if plan.frame is not None:
            await safety.pending(self.guard)
            await self.submit(plan.frame)
        observed = await self.basic_group()
        result = compare_time_format_readback(plan, observed)
        self.config_result = 'configuration_verified' if result == 'verified' else result
        await safety.complete(result == 'verified', self.guard)
        self.guard()
        return self.outcome(('att_completed' if plan.frame is not None else 'unchanged')
                            if result == 'verified' else result)

    async def submit(self, data):
        self.guard()
        await self.adapter.api.bluetooth_gatt_write(
            self.adapter.address, self.adapter.primary.handle, data, True, 10)
        self.guard()

    def outcome(self, result):
        draft = self.reader.session.clock_draft
        return ClockOutcome(result, self.config_result, draft.submitted_count, draft.att_completed_count)

    async def apply(self):
        session, request = self.reader.session, self.request
        safety = session.clock_safety
        try:
            if request.action == "set_time_format":
                return await self.apply_format()
            if request.action == 'set_auto_time':
                return await self.apply_auto_time()
            baseline = await self.group()
            if request.action == 'read_clock_configuration':
                # Complete, writer-supported group only; never verifies09.
                if safety.auto_time_pending and not self.reader.auto_time_reconcilable():
                    self.config_result = 'reconciliation_required'
                    raise ValueError('Confirmed automatic adjustment link boundary required')
                prepare_clock_configuration(*baseline, ClockConfigurationIntent())
                basic = await self.basic_group()
                prepare_time_format(basic, FormatIntent())
                if safety.auto_time_pending:
                    auto_time = await self.auto_time_group()
                    prepare_auto_time(auto_time, AutoTimeIntent())
                    auto_time_snapshot = parse_auto_time_settings(auto_time)
                    observed_at = dt_util.utcnow()
                    await safety.reconcile(self.guard, auto_time_read=True)
                    self.publish_auto_time(auto_time_snapshot, observed_at)
                else:
                    await safety.reconcile(self.guard)
                self.config_result = 'configuration_read'
                return self.outcome('configuration_read')
            primary = request.action in PRIMARY_ACTIONS
            named = request.action in ('set_primary_zone', 'set_secondary_zone')
            if request.action == 'set_secondary_zone':
                plan = prepare_named_secondary(*baseline, request.profile)
            elif primary:
                reference = utcnow() if request.action in ('sync_primary_time', 'set_primary_zone') else request.target
                intent, preliminary = primary_intent(reference, request.profile, baseline)
            else:
                intent = ClockConfigurationIntent(secondary_offset_minutes=request.offset)
            if request.action != 'set_secondary_zone':
                plan = prepare_clock_configuration(*baseline, intent)
            frames = ((plan.dst.expected, plan.primary.expected, plan.secondary.expected)
                      if primary else plan.frames)
            if frames:
                await safety.pending(self.guard)
                self.guard()
                for frame in frames:
                    await self.submit(frame)
            if primary:
                if request.action in ('sync_primary_time', 'set_primary_zone'):
                    # Persist possible09 before taking T1: no awaited storage
                    # between the fresh reference and native invocation.
                    await safety.pending_time(self.guard)
                    refreshed, command = primary_intent(utcnow(), request.profile, baseline)
                    stable = refreshed == intent
                    if not stable:
                        self.config_result = 'boundary_changed'
                        raise ValueError('Clock configuration boundary changed')
                else:
                    command = preliminary
                    await safety.pending_time(self.guard)
                await self.submit(command)
                await safety.save(True, self.guard)
            observed = await self.group()
            result = compare_clock_configuration(plan, *observed)
            self.config_result = 'configuration_verified' if result == 'verified' else result
            await safety.complete(result == 'verified', self.guard, time_completed=primary)
            self.guard()
            if named and result == 'verified':
                associate_zone_intent(session, request.profile, primary=primary)
            return self.outcome(('att_completed' if frames else 'unchanged') if result == 'verified' else result)
        except BaseException:
            if self.config_result == 'not_attempted':
                self.config_result = 'unknown' if session.clock_draft.submitted_count else 'not_attempted'
            if self.time_completed:
                # Safety-only finalization: original joined executor, blocked
                # journal, no operational guard/authority or device work.
                safety.blocked = True
                try:
                    await safety.save(True)
                except BaseException:
                    # Preserve the primary failure; total storage loss remains
                    # blocked in memory but cannot guarantee durable evidence.
                    pass
            raise
        finally:
            self._receiver = None
            self.adapter.receiver = None


def finish_clock(session, request, outcome):
    draft = session.clock_draft
    draft.outcome = outcome
    if (request.action in ('apply_primary_time_draft', 'sync_primary_time', 'apply_secondary_offset_draft')
            and outcome.result in ('att_completed', 'unchanged')):
        draft.clear(request.revision, request.action)
    session._schedule_alarm_delivery()
