"""Memory-only targets and bounded clock outcomes, never watch observations."""
from dataclasses import dataclass
from datetime import datetime

from homeassistant.const import EntityCategory

from .alarm_editing import DraftEntity, operable

PROFILES = ('UTC', 'Europe/Paris', 'Europe/Madrid')
ACTIONS = ('sync_primary_time', 'apply_primary_time_draft', 'apply_secondary_offset_draft',
           'discard_clock_draft', 'read_clock_configuration')


@dataclass(frozen=True)
class ClockRequest:
    action: str
    revision: int
    target: datetime | None
    profile: str | None
    offset: int | None
    time_format: str | None = None
    auto_time_enabled: bool | None = None
    auto_time_minute: int | None = None


@dataclass(frozen=True)
class ClockOutcome:
    result: str
    config_result: str = 'not_attempted'
    submitted_count: int = 0
    att_completed_count: int = 0


class ClockDraft:
    def __init__(self, zone=None):
        self.primary_time = None
        self.primary_time_zone = zone if zone in PROFILES else None
        self.secondary_offset = None
        self.revision = 0
        self.applying = False
        self.outcome = ClockOutcome('never')
        self.submitted_count = 0
        self.att_completed_count = 0

    def stage(self, field, value):
        if field == 'primary_time':
            if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
                raise ValueError('Aware target instant required')
        elif field == 'primary_time_zone':
            if type(value) is not str or value not in PROFILES:
                raise ValueError('Approved time zone required')
        elif type(value) is not int or not -720 <= value <= 840 or value % 15:
            raise ValueError('Integral quarter-hour offset required')
        setattr(self, field, value)
        self.revision += 1

    def clear(self, revision=None, action=None):
        if revision is not None and revision != self.revision:
            return
        if action is None or action == 'apply_primary_time_draft':
            self.primary_time = None
        if action is None or action == 'apply_secondary_offset_draft':
            self.secondary_offset = None
        self.revision += 1

    def attributes(self, session):
        safety = session.clock_safety
        return dict(operation_result=self.outcome.result, config_result=self.outcome.config_result,
            submitted_count=self.submitted_count, att_completed_count=self.att_completed_count,
            draft_revision=self.revision, applying=self.applying,
            draft_pending=self.primary_time is not None or self.secondary_offset is not None,
            needs_reconciliation=safety.blocked if safety else True,
            time_effect=safety.time_effect if safety else 'not_submitted',
            visual_check_pending=safety.visual_pending if safety else False,
            historical_time_unknown=safety.historical_time_unknown if safety else False,
            target_only=True, draft_persistence='memory_only')


class ClockEntity(DraftEntity):
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def available(self):
        return operable(self.session) and not self.session.clock_draft.applying

    @property
    def extra_state_attributes(self):
        return self.session.clock_draft.attributes(self.session)
