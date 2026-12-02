"""Bounded supported configuration display and explicit in-memory aliases.

No offset tuple identifies a city. Primary execution retains primary_intent's
existing family/alias guard. Secondary display/DST effect remains untested.
"""
from .clock_editing import PROFILES
from .clock_write import ClockConfigurationIntent, prepare_clock_configuration

PRIMARY_PROFILES = PROFILES
SECONDARY_PROFILES = ('UTC', 'Asia/Tokyo')
_OFFSETS = {'UTC': 0, 'Asia/Tokyo': 540}


def prepare_named_secondary(dst, primary, secondary, profile):
    if type(profile) is not str or profile not in SECONDARY_PROFILES:
        raise ValueError('Unsupported secondary profile')
    # Complete group validated below even for a no-op. O/D/R admission uses the
    # fresh raw slot, never cached public values or an inferred active-DST bit.
    if (len(secondary) != 7 or secondary[4] not in (0, 36)
            or secondary[5:] != b'\0\0'):
        raise ValueError('Incompatible secondary source family')
    return prepare_clock_configuration(dst, primary, secondary,
        ClockConfigurationIntent(secondary_offset_minutes=_OFFSETS[profile]))


def signature(snapshot, *, primary):
    """Stable typed semantics shared by fresh and restored observations."""
    if snapshot is None:
        return None
    zone = getattr(snapshot, 'home' if primary else 'secondary', None)
    fields = tuple(getattr(zone, name, None) for name in
        ('index', 'standard_utc_offset_minutes', 'configured_dst_increment_minutes', 'dst_rule_code'))
    if any(type(value) is not int for value in fields) or fields[0] != (0 if primary else 1):
        return None
    if primary:
        flags = (getattr(snapshot, 'primary_dst_on', None),
                 getattr(snapshot, 'primary_dst_auto', None))
        if any(type(value) is not bool for value in flags):
            return None
        return fields + flags
    return fields


def _compatible_profile(value, *, primary):
    if value is None:
        return None
    if not primary:
        return {(1, 0, 0, 0): 'UTC', (1, 540, 0, 0): 'Asia/Tokyo'}.get(value)
    if value == (0, 0, 0, 0, False, False):
        return 'UTC'
    if value[:4] == (0, 60, 60, 2):
        return 'Europe/Paris'
    return None


def _valid_association(value, association, *, primary):
    if value is None or type(association) is not tuple or len(association) != 2:
        return False
    profile, bound = association
    canonical = _compatible_profile(value, primary=primary)
    return (type(profile) is str and bound == value and canonical is not None
            and (profile == canonical or
                 (primary and canonical == 'Europe/Paris' and profile == 'Europe/Madrid')))


def observed_profile(snapshot, *, primary, association=None):
    """Explicit exact alias first, otherwise a compatible configuration, not city."""
    value = signature(snapshot, primary=primary)
    if _valid_association(value, association, primary=primary):
        return association[0]
    return _compatible_profile(value, primary=primary)


def profile_source(snapshot, *, primary, association=None):
    """Describe provenance without creating intent or changing observations."""
    value = signature(snapshot, primary=primary)
    if _valid_association(value, association, primary=primary):
        return 'explicit_association'
    if _compatible_profile(value, primary=primary) is not None:
        return 'observed_compatible_configuration'
    return 'no_supported_match'


def invalidate_zone_associations(session):
    associations = getattr(session, '_zone_intents', {})
    for primary, association in tuple(associations.items()):
        if not _valid_association(signature(session.zone_snapshot, primary=primary),
                                  association, primary=primary):
            del associations[primary]


def associate_zone_intent(session, profile, *, primary):
    associations = getattr(session, '_zone_intents', None)
    if associations is None:
        associations = session._zone_intents = {}
    associations[primary] = (profile, signature(session.zone_snapshot, primary=primary))
