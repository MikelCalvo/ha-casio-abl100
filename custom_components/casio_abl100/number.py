"""Secondary standard offset only; preserve configured DST."""
import math
from homeassistant.components.number import NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.exceptions import HomeAssistantError
from .clock_editing import ClockEntity


class SecondaryOffsetDraft(ClockEntity, NumberEntity):
    _attr_native_min_value = -720
    _attr_native_max_value = 840
    _attr_native_step = 15
    _attr_native_unit_of_measurement = 'min'
    _attr_mode = NumberMode.BOX

    def __init__(self, session):
        super().__init__(session, 'secondary_standard_offset_draft')
        self.entity_description = NumberEntityDescription(key='secondary_standard_offset_draft', translation_key='secondary_standard_offset_draft')

    @property
    def native_value(self):
        return self.session.clock_draft.secondary_offset

    async def async_set_native_value(self, value):
        if type(value) not in (int, float) or not math.isfinite(value) or value != int(value):
            raise HomeAssistantError('Integral quarter-hour offset required')
        self.session.stage_secondary_offset(int(value))
        self.async_write_ha_state()


class AutoTimeAdjustmentMinute(ClockEntity, NumberEntity):
    _attr_native_min_value = 0
    _attr_native_max_value = 59
    _attr_native_step = 1
    _attr_native_unit_of_measurement = 'min'
    _attr_mode = NumberMode.BOX

    def __init__(self, session):
        key = 'auto_time_adjustment_minute'
        super().__init__(session, key)
        self.entity_description = NumberEntityDescription(key=key, translation_key=key)

    @property
    def capability_attributes(self):
        return {**NumberEntity.capability_attributes.fget(self), **super().capability_attributes}

    @property
    def native_value(self):
        value = self.session.auto_time_snapshot
        return value.adjustment_minute if value is not None else None

    @property
    def extra_state_attributes(self):
        stamp = self.session.auto_time_last_sync
        return {**super().extra_state_attributes, 'target_only': False,
                'fresh': self.session.auto_time_fresh,
                'last_read': stamp.isoformat() if stamp else None}

    async def async_set_native_value(self, value):
        if (type(value) not in (int, float) or not math.isfinite(value)
                or not 0 <= value <= 59 or value != int(value)):
            self.session._veto_retained_retry()
            raise HomeAssistantError('Integral automatic adjustment minute required')
        await self.session.set_auto_time_minute(int(value))
        self.async_write_ha_state()


async def async_setup_entry(hass, entry, async_add_entities):
    session = entry.runtime_data
    async_add_entities([SecondaryOffsetDraft(session), AutoTimeAdjustmentMinute(session)])
