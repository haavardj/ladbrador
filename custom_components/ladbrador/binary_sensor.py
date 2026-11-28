"""On while the current time slot is in the charging plan."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.util import dt as dt_util

from .entity import LadbradorEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([PlannedNow(entry.runtime_data, "planned_now")])


class PlannedNow(LadbradorEntity, BinarySensorEntity):
    _attr_icon = "mdi:calendar-clock"

    @property
    def is_on(self) -> bool:
        return self.controller.plan.active(dt_util.now())
