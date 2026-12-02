"""Offline source-derived clock vectors; never physical acceptance evidence."""
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timedelta, timezone
import importlib
from pathlib import Path

import pytest

from custom_components.casio_abl100.protocol import ProtocolError
from custom_components.casio_abl100.settings_write import SettingsPlan

PATH = Path(__file__).parents[2] / 'custom_components/casio_abl100/clock_write.py'
DST = bytes.fromhex('1d 00 01 02 43 54 65 76 87 98 a9 ba cb dc ed')
PRIMARY = bytes.fromhex('1e 00 a2 b3 04 04 05')
SECONDARY = bytes.fromhex('1e 01 c2 d3 ea 02 ff')
GROUP = (DST, PRIMARY, SECONDARY)
UTC = timezone.utc


def api():
    assert PATH.is_file(), 'Pure clock configuration API missing'
    return importlib.import_module('custom_components.casio_abl100.clock_write')


def changed(raw, position, value):
    data = bytearray(raw)
    data[position] = value
    return bytes(data)


def test_api_exists():
    a = api()
    assert all(hasattr(a, name) for name in (
        'ClockConfigurationIntent', 'ClockConfigurationPlan',
        'prepare_clock_configuration', 'compare_clock_configuration',
        'build_primary_time_command'))


def test_sparse_configuration_preserves_every_unedited_byte_and_order():
    a = api()
    plan = a.prepare_clock_configuration(*GROUP, a.ClockConfigurationIntent(
        primary_offset_minutes=-345, secondary_offset_minutes=840,
        primary_dst_on=True, primary_dst_auto=False))
    assert type(plan) is a.ClockConfigurationPlan
    assert all(type(p) is SettingsPlan for p in (plan.dst, plan.primary, plan.secondary))
    assert plan.dst.expected == changed(DST, 3, 1)
    assert plan.primary.expected == changed(PRIMARY, 4, 0xe9)
    assert plan.secondary.expected == changed(SECONDARY, 4, 56)
    assert plan.frames == (plan.dst.expected, plan.primary.expected, plan.secondary.expected)
    assert plan.dst.edited_masks == tuple(3 if i == 3 else 0 for i in range(15))
    assert plan.primary.edited_masks == (0, 0, 0, 0, 255, 0, 0)
    assert a.compare_clock_configuration(plan, *plan.frames) == 'verified'


def test_empty_and_explicit_noop_validate_and_have_no_frames():
    a = api()
    for intent in (a.ClockConfigurationIntent(), a.ClockConfigurationIntent(
            primary_offset_minutes=60, secondary_offset_minutes=-330,
            primary_dst_on=False, primary_dst_auto=True)):
        plan = a.prepare_clock_configuration(*GROUP, intent)
        assert plan.frames == ()
        assert a.compare_clock_configuration(plan, *GROUP) == 'verified'
    plan = a.prepare_clock_configuration(*GROUP, a.ClockConfigurationIntent(secondary_offset_minutes=0))
    assert plan.frames == (changed(SECONDARY, 4, 0),)


@pytest.mark.parametrize('slot', [0, 1, 2])
@pytest.mark.parametrize('bad', [None, [], {}, 'PRIVATE_CLOCK_CANARY', b'', b'\xff'],
                         ids=['none', 'list', 'dict', 'private', 'empty', 'short'])
def test_malformed_group_even_for_empty_intent_is_private(slot, bad):
    a = api(); group = list(GROUP); group[slot] = bad
    with pytest.raises(ProtocolError) as error:
        a.prepare_clock_configuration(*group, a.ClockConfigurationIntent())
    assert 'PRIVATE_CLOCK_CANARY' not in str(error.value)


@pytest.mark.parametrize('slot,position,value', [(0, 0, 0x11), (0, 3, 0x80),
    (1, 1, 1), (2, 1, 0), (1, 0, 0x1d)])
def test_wrong_envelope_index_or_unsupported_dst_blocks_noop(slot, position, value):
    a = api(); group = list(GROUP); group[slot] = changed(group[slot], position, value)
    with pytest.raises(ProtocolError):
        a.prepare_clock_configuration(*group, a.ClockConfigurationIntent())


@pytest.mark.parametrize('field', ['primary_offset_minutes', 'secondary_offset_minutes'])
@pytest.mark.parametrize('value', [True, 1.0, '60', -735, 855, 1, 10**1000],
                         ids=['bool', 'float', 'text', 'low', 'high', 'step', 'huge'])
def test_offset_strict_product_constraints(field, value):
    a = api()
    with pytest.raises(ProtocolError):
        a.prepare_clock_configuration(*GROUP, a.ClockConfigurationIntent(**{field: value}))


@pytest.mark.parametrize('offset', [-720, -345, 0, 345, 840])
def test_offset_inclusive_endpoints_and_quarter_hours(offset):
    a = api()
    plan = a.prepare_clock_configuration(*GROUP, a.ClockConfigurationIntent(
        primary_offset_minutes=offset, secondary_offset_minutes=offset))
    assert plan.primary.expected[4] == plan.secondary.expected[4] == (offset // 15) & 255


@pytest.mark.parametrize('field', ['primary_dst_on', 'primary_dst_auto'])
@pytest.mark.parametrize('value', [0, 1, 'true', [], {}], ids=['zero', 'one', 'text', 'list', 'dict'])
def test_dst_boolean_no_coercion(field, value):
    a = api()
    with pytest.raises(ProtocolError):
        a.prepare_clock_configuration(*GROUP, a.ClockConfigurationIntent(**{field: value}))


def test_exact_intent_type_and_immutable_copied_buffers():
    a = api()
    class Derived(a.ClockConfigurationIntent):
        pass
    for intent in ({}, None, Derived()):
        with pytest.raises(ProtocolError):
            a.prepare_clock_configuration(*GROUP, intent)
    buffers = [bytearray(raw) for raw in GROUP]
    plan = a.prepare_clock_configuration(*(memoryview(raw) for raw in buffers), a.ClockConfigurationIntent())
    for raw in buffers:
        raw[2] ^= 255
    assert tuple(p.baseline for p in (plan.dst, plan.primary, plan.secondary)) == GROUP
    with pytest.raises(FrozenInstanceError):
        plan.primary = None
    with pytest.raises(FrozenInstanceError):
        plan.primary.expected = b''
    with pytest.raises(FrozenInstanceError):
        a.ClockConfigurationIntent().primary_dst_on = True


@pytest.mark.parametrize('slot', [0, 1, 2])
def test_comparator_checks_unchanged_frames_and_global_priority(slot):
    a = api()
    plan = a.prepare_clock_configuration(*GROUP, a.ClockConfigurationIntent(primary_offset_minutes=0))
    group = [plan.dst.expected, plan.primary.expected, plan.secondary.expected]
    group[1] = changed(group[1], 4, 1)
    assert a.compare_clock_configuration(plan, *group) == 'mismatch'
    group[slot] = changed(group[slot], 2, group[slot][2] ^ 1)
    assert a.compare_clock_configuration(plan, *group) == 'preservation_mismatch'


def test_valid_but_writer_unsupported_observation_remains_observable():
    a = api()
    plan = a.prepare_clock_configuration(*GROUP, a.ClockConfigurationIntent(primary_offset_minutes=0))
    assert a.compare_clock_configuration(plan, DST, changed(PRIMARY, 4, 127), SECONDARY) == 'mismatch'
    assert a.compare_clock_configuration(plan, changed(DST, 3, 0x80), PRIMARY, SECONDARY) == 'preservation_mismatch'
    with pytest.raises(ProtocolError):
        a.compare_clock_configuration(plan, DST, PRIMARY, changed(SECONDARY, 1, 0))
    with pytest.raises(ProtocolError):
        a.compare_clock_configuration({}, *GROUP)


@pytest.mark.parametrize('field,value', [('baseline', bytearray(PRIMARY)),
    ('expected', bytearray(PRIMARY)), ('edited_masks', [0] * 7),
    ('frame', bytearray(PRIMARY)), ('frame', PRIMARY),
    ('expected', changed(PRIMARY, 2, 0)), ('edited_masks', (0, 0, 255, 0, 0, 0, 0))],
    ids=['mutable-baseline', 'mutable-expected', 'mutable-masks', 'mutable-frame',
         'spurious-frame', 'opaque-edit', 'opaque-mask'])
def test_only_validated_group_result_models(field, value):
    a = api(); plan = a.prepare_clock_configuration(*GROUP, a.ClockConfigurationIntent())
    with pytest.raises(ProtocolError):
        replace(plan, primary=replace(plan.primary, **{field: value}))


def test_group_plan_rejects_wrong_member_roles_and_non_product_edits():
    a = api(); plan = a.prepare_clock_configuration(*GROUP, a.ClockConfigurationIntent())
    with pytest.raises(ProtocolError):
        replace(plan, primary=plan.secondary)
    with pytest.raises(ProtocolError):
        replace(plan, dst=None)
    from custom_components.casio_abl100.settings_write import prepare_zone, ZoneIntent
    for intent in (ZoneIntent(rule_code=7), ZoneIntent(configured_dst_increment_minutes=60),
                   ZoneIntent(standard_offset_minutes=855)):
        with pytest.raises(ProtocolError):
            replace(plan, primary=prepare_zone(PRIMARY, 0, intent))


@pytest.mark.parametrize('instant,zone,expected', [
    (datetime(2024, 2, 29, 23, 58, 59, 999999, UTC), 'UTC', '09 e8 07 02 1d 17 3a 3b 04 ff 01'),
    (datetime(2026, 1, 1, 0, 15, tzinfo=UTC), 'America/New_York', '09 e9 07 0c 1f 13 0f 00 03 00 01'),
    (datetime(2025, 12, 31, 23, 30, tzinfo=UTC), 'Asia/Kathmandu', '09 ea 07 01 01 05 0f 00 04 00 01'),
    (datetime(2026, 3, 29, 0, 59, tzinfo=UTC), 'Europe/Madrid', '09 ea 07 03 1d 01 3b 00 07 00 01'),
    (datetime(2026, 3, 29, 1, 0, tzinfo=UTC), 'Europe/Madrid', '09 ea 07 03 1d 03 00 00 07 00 01'),
    (datetime(2026, 10, 25, 0, 30, tzinfo=UTC), 'Europe/Madrid', '09 ea 07 0a 19 02 1e 00 07 00 01'),
    (datetime(2026, 10, 25, 1, 30, tzinfo=UTC), 'Europe/Madrid', '09 ea 07 0a 19 02 1e 00 07 00 01'),
])
def test_primary_time_binary_source_vectors(instant, zone, expected):
    a = api()
    result = a.build_primary_time_command(instant, zone)
    assert type(result) is bytes and result == bytes.fromhex(expected)


@pytest.mark.parametrize('microsecond,fraction', [(0, 0), (3906, 0), (3907, 1), (500000, 128), (999999, 255)])
def test_fraction_floor_encoding(microsecond, fraction):
    a = api()
    assert a.build_primary_time_command(datetime(2000, 1, 3, microsecond=microsecond, tzinfo=UTC), 'UTC')[9] == fraction


@pytest.mark.parametrize('reference', [None, 'PRIVATE_CLOCK_CANARY', date(2026, 1, 1),
    datetime(2026, 1, 1)], ids=['none', 'private', 'date', 'naive'])
def test_reference_requires_exact_aware_datetime(reference):
    a = api()
    with pytest.raises(ProtocolError) as error:
        a.build_primary_time_command(reference, 'UTC')
    assert 'PRIVATE_CLOCK_CANARY' not in str(error.value)


def test_datetime_subclass_is_rejected_and_non_utc_reference_is_converted():
    a = api()
    class Derived(datetime):
        pass
    with pytest.raises(ProtocolError):
        a.build_primary_time_command(Derived(2026, 1, 1, tzinfo=UTC), 'UTC')
    reference = datetime(2026, 1, 1, 1, tzinfo=timezone(timedelta(hours=1)))
    assert a.build_primary_time_command(reference, 'UTC')[5:8] == b'\0\0\0'


@pytest.mark.parametrize('zone', [None, 1, '', 'X' * 256, '/etc/passwd', '../UTC', 'PRIVATE_CLOCK_CANARY'],
                         ids=['none', 'int', 'empty', 'long', 'absolute', 'relative', 'private'])
def test_explicit_bounded_valid_zone_no_private_echo(zone):
    a = api()
    with pytest.raises(ProtocolError) as error:
        a.build_primary_time_command(datetime(2026, 1, 1, tzinfo=UTC), zone)
    assert 'PRIVATE_CLOCK_CANARY' not in str(error.value)
    assert error.value.__cause__ is None


@pytest.mark.parametrize('reference,zone', [
    (datetime(2000, 1, 1, tzinfo=UTC), 'America/New_York'),
    (datetime(2099, 12, 31, 23, 59, tzinfo=UTC), 'Asia/Tokyo'),
    (datetime(1999, 1, 1, tzinfo=UTC), 'UTC'),
    (datetime(2100, 1, 1, tzinfo=UTC), 'UTC')])
def test_calendar_range_is_checked_after_local_conversion(reference, zone):
    a = api()
    with pytest.raises(ProtocolError):
        a.build_primary_time_command(reference, zone)


def test_target_local_calendar_endpoints_allowed_from_outside_utc_range():
    a = api()
    assert a.build_primary_time_command(datetime(1999, 12, 31, 23, tzinfo=UTC), 'Europe/Madrid')[1:5] == bytes.fromhex('d0 07 01 01')
    assert a.build_primary_time_command(datetime(2100, 1, 1, tzinfo=UTC), 'America/New_York')[1:5] == bytes.fromhex('33 08 0c 1f')
