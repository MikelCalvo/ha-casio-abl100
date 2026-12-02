"""Complete typed configuration matching, never city or current DST inference."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
import pytest
from custom_components.casio_abl100.named_clock_profiles import (
    associate_zone_intent, invalidate_zone_associations, observed_profile, signature,
)
from custom_components.casio_abl100.settings import ZoneConfiguration


def snapshot(home=(0, 60, 60, 2), secondary=(1, 540, 0, 0), on=True, auto=True):
    # Shape shared with restored _Zones: no primary_dst_flags raw field.
    return SimpleNamespace(home=ZoneConfiguration(*home), secondary=ZoneConfiguration(*secondary),
                           primary_dst_on=on, primary_dst_auto=auto)


@pytest.mark.parametrize('on,auto', [(False, False), (False, True), (True, False), (True, True)])
def test_primary_paris_complete_family_known_flags_not_wall_clock(on, auto):
    assert observed_profile(snapshot(on=on, auto=auto), primary=True) == 'Europe/Paris'


@pytest.mark.parametrize('primary,zone,expected', [
    (True, (0, 0, 0, 0), 'UTC'), (True, (0, 60, 60, 2), 'Europe/Paris'),
    (False, (1, 0, 0, 0), 'UTC'), (False, (1, 540, 0, 0), 'Asia/Tokyo'),
])
def test_supported_semantic_slots(primary, zone, expected):
    value = snapshot(on=False, auto=False)
    setattr(value, 'home' if primary else 'secondary', ZoneConfiguration(*zone))
    before = deepcopy(value)
    assert observed_profile(value, primary=primary) == expected
    assert value == before


@pytest.mark.parametrize('primary', [True, False])
@pytest.mark.parametrize('field', ['index', 'standard_utc_offset_minutes',
                                   'configured_dst_increment_minutes', 'dst_rule_code'])
@pytest.mark.parametrize('bad', [None, False, True, 0.0, '0'])
def test_malformed_semantic_types_are_unknown(primary, field, bad):
    value = snapshot()
    key = 'home' if primary else 'secondary'
    setattr(value, key, replace(getattr(value, key), **{field: bad}))
    assert observed_profile(value, primary=primary) is None


@pytest.mark.parametrize('primary,zone', [
    (True, (1, 60, 60, 2)), (True, (0, 60, 0, 2)), (True, (0, 60, 60, 0)),
    (True, (0, 120, 60, 2)), (False, (0, 540, 0, 0)),
    (False, (1, 540, 60, 0)), (False, (1, 540, 0, 2)), (False, (1, 60, 0, 0)),
])
def test_unsupported_complete_tuple_unknown(primary, zone):
    value = snapshot()
    setattr(value, 'home' if primary else 'secondary', ZoneConfiguration(*zone))
    assert observed_profile(value, primary=primary) is None


@pytest.mark.parametrize('field', ['primary_dst_on', 'primary_dst_auto'])
@pytest.mark.parametrize('bad', [None, 0, 1, 'false'])
def test_unknown_or_malformed_primary_flags_unknown_but_secondary_independent(field, bad):
    value = snapshot()
    setattr(value, field, bad)
    assert observed_profile(value, primary=True) is None
    assert observed_profile(value, primary=False) == 'Asia/Tokyo'


@pytest.mark.parametrize('on,auto', [(True, False), (False, True), (True, True)])
def test_utc_contradictory_active_or_auto_unknown(on, auto):
    assert observed_profile(snapshot(home=(0, 0, 0, 0), on=on, auto=auto), primary=True) is None


def test_absent_or_incomplete_snapshot_unknown():
    for value in (None, SimpleNamespace()):
        assert observed_profile(value, primary=True) is None
        assert observed_profile(value, primary=False) is None


def test_explicit_madrid_priority_stable_semantics_and_drift_does_not_resurrect():
    session = SimpleNamespace(zone_snapshot=snapshot())
    associate_zone_intent(session, 'Europe/Madrid', primary=True)
    association = session._zone_intents[True]
    assert observed_profile(session.zone_snapshot, primary=True, association=association) == 'Europe/Madrid'
    restored = deepcopy(session.zone_snapshot)
    assert signature(restored, primary=True) == association[1]
    assert observed_profile(restored, primary=True, association=association) == 'Europe/Madrid'
    session.zone_snapshot = snapshot(home=(0, 0, 0, 0), on=False, auto=False)
    assert observed_profile(session.zone_snapshot, primary=True, association=association) == 'UTC'
    invalidate_zone_associations(session)
    assert not session._zone_intents
    session.zone_snapshot = restored
    assert observed_profile(restored, primary=True) == 'Europe/Paris'


@pytest.mark.parametrize('association', [('Bogus', None), ('UTC', None), (), (True, None)])
def test_invalid_association_cannot_invent_option(association):
    assert observed_profile(snapshot(), primary=True, association=association) == 'Europe/Paris'
