"""Synthetic format vectors, not captures or proof of physical effect."""
from dataclasses import FrozenInstanceError, replace
from importlib import import_module, util

import pytest

from custom_components.casio_abl100.protocol import ProtocolError
from custom_components.casio_abl100.settings_write import SettingsPlan

MODULE = 'custom_components.casio_abl100.format_write'
BASIC12 = bytes.fromhex('13 ec fe ff aa bb cc dd ee ff 98 87')
BASIC24 = bytes.fromhex('13 ed fe ff aa bb cc dd ee ff 98 87')
MASK = (0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)


def api():
    assert util.find_spec(MODULE) is not None, 'Preserved format preparation is missing'
    return import_module(MODULE)


@pytest.mark.parametrize('baseline,target,expected', [
    (BASIC12, '24h', BASIC24), (BASIC24, '12h', BASIC12),
])
def test_transitions_change_only_format_bit_in_twelve_byte_envelope(baseline, target, expected):
    a = api()
    plan = a.prepare_time_format(baseline, a.FormatIntent(target))
    assert type(plan) is SettingsPlan
    assert plan.baseline == baseline and plan.expected == plan.frame == expected
    assert plan.edited_masks == MASK
    assert tuple(before ^ after for before, after in zip(baseline, expected)) == MASK
    assert a.compare_time_format_readback(plan, expected) == 'verified'
    assert a.compare_time_format_readback(plan, baseline) == 'mismatch'


@pytest.mark.parametrize('baseline,target', [(BASIC12, '12h'), (BASIC24, '24h')])
def test_explicit_noop_and_absent_intent_are_distinct_masks(baseline, target):
    a = api()
    requested = a.prepare_time_format(baseline, a.FormatIntent(target))
    assert requested.expected == requested.baseline == baseline
    assert requested.frame is None and requested.edited_masks == MASK
    unchanged = a.prepare_time_format(baseline, a.FormatIntent())
    assert unchanged.frame is None and unchanged.expected == baseline
    assert unchanged.edited_masks == (0,) * 12
    opposite = BASIC24 if baseline == BASIC12 else BASIC12
    assert a.compare_time_format_readback(unchanged, opposite) == 'preservation_mismatch'


@pytest.mark.parametrize('position', range(1, 12))
def test_unedited_bit_differences_outrank_requested_mismatch(position):
    a = api()
    plan = a.prepare_time_format(BASIC12, a.FormatIntent('24h'))
    altered = bytearray(plan.expected)
    altered[position] ^= 2 if position == 1 else 0x80
    assert a.compare_time_format_readback(plan, altered) == 'preservation_mismatch'
    altered[1] ^= 1
    assert a.compare_time_format_readback(plan, altered) == 'preservation_mismatch'


@pytest.mark.parametrize('wrapper', [bytes, bytearray, memoryview])
def test_buffer_copies_and_frozen_intent(wrapper):
    a = api()
    original = bytearray(BASIC12)
    plan = a.prepare_time_format(wrapper(original), a.FormatIntent('24h'))
    original[3] = 0
    assert type(plan.baseline) is type(plan.expected) is bytes
    assert plan.baseline == BASIC12 and plan.expected == BASIC24
    with pytest.raises(FrozenInstanceError):
        plan.frame = None
    intent = a.FormatIntent('12h')
    with pytest.raises(FrozenInstanceError):
        intent.time_format = '24h'


@pytest.mark.parametrize('value', [True, False, 12, 24, 24.0, '', '24', '24H', [], {}],
                         ids=['true', 'false', '12', '24', 'float', 'empty', 'digits', 'case', 'list', 'dict'])
def test_format_rejects_coercions(value):
    a = api()
    with pytest.raises(ProtocolError):
        a.prepare_time_format(BASIC12, a.FormatIntent(value))


@pytest.mark.parametrize('raw', [None, [], {}, 'PRIVATE_FORMAT_CANARY', 12, b'', b'\x13',
    BASIC12[:-1], BASIC12 + b'\0', BASIC12 + bytes(5), b'\xff' + BASIC12[1:]],
    ids=['none', 'list', 'dict', 'text', 'number', 'empty', 'short', '11bytes', '13bytes', '17bytes', 'opcode'])
def test_invalid_envelope_rejected_before_noop_without_echo(raw):
    a = api()
    with pytest.raises(ProtocolError) as err:
        a.prepare_time_format(raw, a.FormatIntent())
    assert 'PRIVATE_FORMAT_CANARY' not in str(err.value)


def test_intent_exact_class_and_released_memoryview_are_rejected():
    a = api()
    class IntentChild(a.FormatIntent):
        pass
    class StringChild(str):
        pass
    for intent in ({}, '24h', IntentChild('24h'), a.FormatIntent(StringChild('24h'))):
        with pytest.raises(ProtocolError):
            a.prepare_time_format(BASIC12, intent)
    raw = memoryview(BASIC12)
    raw.release()
    with pytest.raises(ProtocolError):
        a.prepare_time_format(raw, a.FormatIntent('24h'))


@pytest.mark.parametrize('change', [
    {'baseline': bytearray(BASIC12)}, {'expected': bytearray(BASIC24)},
    {'baseline': BASIC12[:-1]}, {'expected': BASIC24 + b'\0'},
    {'baseline': b'\xff' + BASIC12[1:]}, {'expected': b'\xff' + BASIC24[1:]},
    {'edited_masks': list(MASK)}, {'edited_masks': MASK[:-1]},
    {'edited_masks': (0, True) + (0,) * 10}, {'edited_masks': (0, 2) + (0,) * 10},
    {'edited_masks': (1, 1) + (0,) * 10}, {'edited_masks': (0,) * 12},
    {'frame': None}, {'frame': bytearray(BASIC24)}, {'frame': BASIC12},
    {'expected': BASIC24[:4] + b'\0' + BASIC24[5:]},
], ids=['mutable-baseline', 'mutable-expected', 'short-baseline', 'long-expected',
    'baseline-opcode', 'expected-opcode', 'list-masks', 'short-masks', 'bool-mask',
    'wrong-bit', 'opcode-mask', 'unmasked-change', 'missing-frame', 'mutable-frame',
    'wrong-frame', 'opaque-change'])
def test_forged_plans_cannot_bypass_preservation(change):
    a = api()
    plan = a.prepare_time_format(BASIC12, a.FormatIntent('24h'))
    with pytest.raises(ProtocolError):
        a.compare_time_format_readback(replace(plan, **change), BASIC24)


def test_comparator_refuses_wrong_plan_and_malformed_observation():
    a = api()
    plan = a.prepare_time_format(BASIC12, a.FormatIntent('24h'))
    class PlanChild(SettingsPlan):
        pass
    for wrong in (None, {}, PlanChild(plan.baseline, plan.expected, MASK, plan.frame)):
        with pytest.raises(ProtocolError):
            a.compare_time_format_readback(wrong, BASIC24)
    for raw in (None, b'', BASIC24[:-1], BASIC24 + b'\0', b'\xff' + BASIC24[1:]):
        with pytest.raises(ProtocolError):
            a.compare_time_format_readback(plan, raw)
    noop = a.prepare_time_format(BASIC24, a.FormatIntent('24h'))
    with pytest.raises(ProtocolError):
        a.compare_time_format_readback(replace(noop, frame=BASIC24), BASIC24)
