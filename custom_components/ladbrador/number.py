"""Target state of charge and the per-period energy limit."""

from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import PERCENTAGE, UnitOfEnergy

from .entity import LadbradorEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    c = entry.runtime_data
    async_add_entities([TargetSoc(c, "target_soc"), PeriodLimit(c, "period_limit")])


class _RestoredNumber(LadbradorEntity, RestoreNumber):
    _attr_mode = NumberMode.BOX

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last and last.native_value is not None:
            self._store(float(last.native_value))

    def _store(self, value: float) -> None:
        raise NotImplementedError


class TargetSoc(_RestoredNumber):
    _attr_icon = "mdi:battery-charging-80"
    _attr_native_min_value = 10
    _attr_native_max_value = 100
    _attr_native_step = 5
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER

    def _store(self, value: float) -> None:
        self.controller.target_soc = value

    @property
    def native_value(self) -> float:
        return self.controller.target_soc

    async def async_set_native_value(self, value: float) -> None:
        await self.controller.async_set_target_soc(value)


class PeriodLimit(_RestoredNumber):
    _attr_icon = "mdi:transmission-tower"
    _attr_native_min_value = 1
    _attr_native_max_value = 50
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR

    def _store(self, value: float) -> None:
        self.controller.period_limit_kwh = value

    @property
    def native_value(self) -> float:
        return self.controller.period_limit_kwh

    async def async_set_native_value(self, value: float) -> None:
        await self.controller.async_set_period_limit(value)
