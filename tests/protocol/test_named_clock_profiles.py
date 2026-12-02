"""Bounded source-backed secondary preparation and intent, not city identity."""
from importlib import import_module
from types import SimpleNamespace
import pytest
from custom_components.casio_abl100.settings import parse_zone_settings
from custom_components.casio_abl100.clock_write import compare_clock_configuration

D = bytes.fromhex('1d a1 b2 02 83 45 67 89 ab cd ef 12 34 56 78')
P = bytes.fromhex('1e 00 a3 b4 04 04 02')
S = bytes.fromhex('1e 01 c5 d6 24 00 00')


def api():
    return import_module('custom_components.casio_abl100.named_clock_profiles')


@pytest.mark.parametrize('profile,offset', [('UTC', 0), ('Asia/Tokyo', 36)])
def test_secondary_only_offset_all_shared_bytes_and_family(profile, offset):
    a = api()
    for opaque in range(256):
        dst = D[:4] + bytes((opaque,)) + D[5:]
        plan = a.prepare_named_secondary(dst, P, S, profile)
        expected = (dst, P, S[:4] + bytes((offset,)) + S[5:])
        assert tuple(p.expected for p in (plan.dst, plan.primary, plan.secondary)) == expected
        assert compare_clock_configuration(plan, *expected) == 'verified'
    for secondary in (S[:5] + b'\4\2', S[:4] + b'\x08' + S[5:]):
        with pytest.raises(ValueError):
            a.prepare_named_secondary(D, P, secondary, profile)


def test_no_offset_inferred_identity_exact_intent_and_drift_invalidation():
    a = api()
    session = SimpleNamespace(zone_snapshot=parse_zone_settings(D, P, S))
    assert a.observed_profile(session.zone_snapshot, primary=True) == 'Europe/Paris'
    assert a.observed_profile(session.zone_snapshot, primary=False) == 'Asia/Tokyo'
    a.associate_zone_intent(session, 'Asia/Tokyo', primary=False)
    association = session._zone_intents[False]
    assert a.observed_profile(session.zone_snapshot, primary=False, association=association) == 'Asia/Tokyo'
    session.zone_snapshot = parse_zone_settings(D, P, S[:4] + b'\0' + S[5:])
    a.invalidate_zone_associations(session)
    assert not session._zone_intents
    for profile in ('Europe/London', True, None):
        with pytest.raises(ValueError):
            a.prepare_named_secondary(D, P, S, profile)
