"""Departure time: the car must be charged by then."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import LadbradorEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([DepartureTime(entry.runtime_data, "departure")])


class DepartureTime(LadbradorEntity, TimeEntity, RestoreEntity):
    _attr_icon = "mdi:clock-end"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last:
            try:
                self.controller.departure = time.fromisoformat(last.state)
            except ValueError:
                pass

    @property
    def native_value(self) -> time:
        return self.controller.departure

    async def async_set_value(self, value: time) -> None:
        await self.controller.async_set_departure(value)
