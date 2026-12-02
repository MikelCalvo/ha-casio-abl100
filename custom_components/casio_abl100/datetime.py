"""Native aware target, rendered in HA frontend's configured time zone."""
from homeassistant.components.datetime import DateTimeEntity, DateTimeEntityDescription
from .clock_editing import ClockEntity


class PrimaryTimeDraft(ClockEntity, DateTimeEntity):
    def __init__(self, session):
        super().__init__(session, 'primary_time_draft')
        self.entity_description = DateTimeEntityDescription(key='primary_time_draft', translation_key='primary_time_draft')

    @property
    def native_value(self):
        return self.session.clock_draft.primary_time

    async def async_set_value(self, value):
        self.session.stage_primary_time(value)
        self.async_write_ha_state()


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([PrimaryTimeDraft(entry.runtime_data)])
