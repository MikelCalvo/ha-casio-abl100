"""Pure preserved-byte configuration and primary-time encoding.

No transport, current-time read, runtime wiring, or permission to send SET.
"""
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .protocol import ProtocolError
from .settings import parse_zone_settings
from .settings_write import (
    PrimaryDSTIntent,
    SettingsPlan,
    ZoneIntent,
    compare_settings_readback,
    prepare_primary_dst,
    prepare_zone,
)


@dataclass(frozen=True)
class ClockConfigurationIntent:
    primary_offset_minutes: int | None = None
    secondary_offset_minutes: int | None = None
    primary_dst_on: bool | None = None
    primary_dst_auto: bool | None = None


def _offset(value):
    if value is not None and (type(value) is not int or not -720 <= value <= 840
                              or value % 15):
        raise ProtocolError('Invalid clock offset')


def _validate_member(plan, opcode, index=None):
    if (type(plan) is not SettingsPlan or type(plan.baseline) is not bytes
            or type(plan.expected) is not bytes
            or (plan.frame is not None and type(plan.frame) is not bytes)):
        raise ProtocolError('Invalid clock plan')
    # The existing comparator validates envelopes, masks and preservation.
    compare_settings_readback(plan, plan.expected)
    if plan.baseline[0] != opcode or (index is not None and plan.baseline[1] != index):
        raise ProtocolError('Invalid clock plan role')
    allowed = {3: 3} if index is None else {4: 255}
    if any(mask & ~allowed.get(i, 0) for i, mask in enumerate(plan.edited_masks)):
        raise ProtocolError('Invalid clock plan edit')
    if index is not None and plan.edited_masks[4]:
        if plan.edited_masks[4] != 255:
            raise ProtocolError('Invalid clock plan offset mask')
        value = plan.expected[4]
        _offset((value if value < 128 else value - 256) * 15)
    if plan.frame != (plan.expected if plan.expected != plan.baseline else None):
        raise ProtocolError('Invalid clock plan frame')


@dataclass(frozen=True)
class ClockConfigurationPlan:
    """Validated complete group, including unchanged frames; not IO authority."""

    dst: SettingsPlan
    primary: SettingsPlan
    secondary: SettingsPlan

    def __post_init__(self):
        _validate_member(self.dst, 0x1d)
        _validate_member(self.primary, 0x1e, 0)
        _validate_member(self.secondary, 0x1e, 1)
        parse_zone_settings(self.dst.baseline, self.primary.baseline, self.secondary.baseline)
        prepare_primary_dst(self.dst.baseline, PrimaryDSTIntent())
        prepare_zone(self.primary.baseline, 0, ZoneIntent())
        prepare_zone(self.secondary.baseline, 1, ZoneIntent())

    @property
    def frames(self) -> tuple[bytes, ...]:
        """Changed frames only, in 1D, 1E00, 1E01 order."""
        return tuple(p.frame for p in (self.dst, self.primary, self.secondary)
                     if p.frame is not None)


def prepare_clock_configuration(
    dst, primary, secondary, intent: ClockConfigurationIntent,
) -> ClockConfigurationPlan:
    """Validate the entire group even for empty/explicit no-op intentions."""
    if type(intent) is not ClockConfigurationIntent:
        raise ProtocolError('Invalid clock intent')
    _offset(intent.primary_offset_minutes)
    _offset(intent.secondary_offset_minutes)
    parse_zone_settings(dst, primary, secondary)
    return ClockConfigurationPlan(
        prepare_primary_dst(dst, PrimaryDSTIntent(intent.primary_dst_on, intent.primary_dst_auto)),
        prepare_zone(primary, 0, ZoneIntent(standard_offset_minutes=intent.primary_offset_minutes)),
        prepare_zone(secondary, 1, ZoneIntent(standard_offset_minutes=intent.secondary_offset_minutes)),
    )


def compare_clock_configuration(plan: ClockConfigurationPlan, dst, primary, secondary) -> str:
    """Compare every frame; preservation failures outrank intended mismatch.

    Decode observations structurally, without imposing writer value support.
    Malformed data raises even if another frame already differs.
    """
    if type(plan) is not ClockConfigurationPlan:
        raise ProtocolError('Invalid clock plan')
    plan.__post_init__()
    parse_zone_settings(dst, primary, secondary)
    results = tuple(compare_settings_readback(p, raw) for p, raw in zip(
        (plan.dst, plan.primary, plan.secondary), (dst, primary, secondary), strict=True))
    if 'preservation_mismatch' in results:
        return 'preservation_mismatch'
    return 'mismatch' if 'mismatch' in results else 'verified'


PRIMARY_TIME_MIN_YEAR = 2000
PRIMARY_TIME_MAX_YEAR = 2099


def build_primary_time_command(reference: datetime, time_zone: str) -> bytes:
    """Encode one supplied instant in a named zone, with no extra DST shift.

    Exact datetime (not subclass), aware only; exact bounded IANA string.
    ZoneInfo loads timezone rules; there is no device/network/clock access.
    """
    if type(reference) is not datetime or reference.tzinfo is None:
        raise ProtocolError('Invalid clock reference')
    if type(time_zone) is not str or not 1 <= len(time_zone) <= 255:
        raise ProtocolError('Invalid clock time zone')
    try:
        if reference.utcoffset() is None:
            raise ProtocolError('Invalid clock reference')
        local = reference.astimezone(ZoneInfo(time_zone))
    except (ZoneInfoNotFoundError, ValueError, TypeError, OverflowError):
        raise ProtocolError('Invalid clock reference or time zone') from None
    if not PRIMARY_TIME_MIN_YEAR <= local.year <= PRIMARY_TIME_MAX_YEAR:
        raise ProtocolError('Clock calendar outside model range')
    return bytes((0x09, local.year & 255, local.year >> 8, local.month, local.day,
                  local.hour, local.minute, local.second, local.isoweekday(),
                  local.microsecond * 256 // 1_000_000, 1))
