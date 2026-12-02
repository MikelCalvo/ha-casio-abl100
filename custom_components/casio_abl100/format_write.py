"""Pure ABL twelve-byte format-only plans, never transport authority.

Historical ABL traffic establishes a masked 12-byte submission and ATT response,
not its missing following format-only GET or a physical display observation.
"""
from dataclasses import dataclass

from .protocol import ProtocolError
from .settings_write import SettingsPlan


@dataclass(frozen=True)
class FormatIntent:
    time_format: str | None = None


def _frame(raw):
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise ProtocolError('Invalid format buffer')
    try:
        data = bytes(raw)
    except (TypeError, ValueError):
        raise ProtocolError('Invalid format buffer') from None
    if len(data) != 12 or data[0] != 0x13:
        raise ProtocolError('Invalid format envelope')
    return data


def prepare_time_format(raw, intent: FormatIntent) -> SettingsPlan:
    """Copy every byte, optionally changing byte1 bit01; never pad to17."""
    baseline = _frame(raw)
    if type(intent) is not FormatIntent:
        raise ProtocolError('Invalid format intent')
    value = intent.time_format
    if value is not None and (type(value) is not str or value not in ('12h', '24h')):
        raise ProtocolError('Invalid time format')
    desired = bytearray(baseline)
    masks = [0] * 12
    if value is not None:
        desired[1] = (desired[1] & 0xfe) | (1 if value == '24h' else 0)
        masks[1] = 1
    expected = bytes(desired)
    return SettingsPlan(baseline, expected, tuple(masks),
                        expected if expected != baseline else None)


def compare_time_format_readback(plan: SettingsPlan, raw) -> str:
    """Compare the complete envelope; no freshness or physical-effect claim."""
    if (type(plan) is not SettingsPlan or type(plan.baseline) is not bytes
            or type(plan.expected) is not bytes
            or (plan.frame is not None and type(plan.frame) is not bytes)):
        raise ProtocolError('Invalid format plan')
    baseline, expected = _frame(plan.baseline), _frame(plan.expected)
    masks = plan.edited_masks
    if (type(masks) is not tuple or len(masks) != 12
            or any(type(mask) is not int or mask not in (0, 1)
                   or (index != 1 and mask != 0) for index, mask in enumerate(masks))
            or any((before ^ after) & ~mask for before, after, mask
                   in zip(baseline, expected, masks, strict=True))
            or plan.frame != (expected if expected != baseline else None)):
        raise ProtocolError('Invalid format plan')
    observed = _frame(raw)
    if any((before ^ after) & ~mask for before, after, mask
           in zip(expected, observed, masks, strict=True)):
        return 'preservation_mismatch'
    return 'verified' if observed == expected else 'mismatch'
