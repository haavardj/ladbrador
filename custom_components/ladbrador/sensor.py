"""Sensors that show what Ladbrador plans and does."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfElectricCurrent, UnitOfEnergy
from homeassistant.util import dt as dt_util

from .const import CONF_PERIOD_MINUTES, STATUSES
from .controller import LadbradorController
from .entity import LadbradorEntity


@dataclass(frozen=True, kw_only=True)
class LadbradorSensorDescription(SensorEntityDescription):
    value: Callable[[LadbradorController], Any]


SENSORS = [
    LadbradorSensorDescription(
        key="status",
        device_class=SensorDeviceClass.ENUM,
        options=STATUSES,
        icon="mdi:car-electric",
        value=lambda c: c.status,
    ),
    LadbradorSensorDescription(
        key="energy_needed",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda c: round(c.energy_needed_kwh, 2),
    ),
    LadbradorSensorDescription(
        key="next_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:clock-start",
        value=lambda c: c.plan.next_start(dt_util.now()),
    ),
    LadbradorSensorDescription(
        key="planned_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:clock-check",
        value=lambda c: c.plan.end,
    ),
    LadbradorSensorDescription(
        key="planned_cost",
        icon="mdi:cash",
        suggested_display_precision=2,
        value=lambda c: None if c.plan.cost is None else round(c.plan.cost, 2),
    ),
    LadbradorSensorDescription(
        key="charger_limit",
        device_class=SensorDeviceClass.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda c: c.setpoint,
    ),
    LadbradorSensorDescription(
        key="period_energy",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda c: round(c.period_used_kwh, 2),
    ),
]


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    c = entry.runtime_data
    async_add_entities(LadbradorSensor(c, d) for d in SENSORS)


class LadbradorSensor(LadbradorEntity, SensorEntity):
    entity_description: LadbradorSensorDescription
    # The price list changes twice a day and is long; keep it out of the
    # recorder. The plan itself is recorded, for looking back at sessions.
    _unrecorded_attributes = frozenset({"prices"})

    def __init__(self, controller: LadbradorController, desc: LadbradorSensorDescription) -> None:
        super().__init__(controller, desc.key)
        self.entity_description = desc
        if desc.key == "planned_cost":
            self._attr_native_unit_of_measurement = controller.currency

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self.controller)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.key != "status":
            return None
        c = self.controller
        return {
            "mode": c.mode,
            "desired_current": c.desired,
            "house_power": round(c.house_w),
            "watts_per_amp": round(c.watts_per_amp),
            "charge_limit": c.charge_limit(),
            "kwh_per_percent": round(c.kwh_per_percent, 3),
            "kwh_per_percent_learned": _round(c.energy_per_percent.learned, 3),
            "learned_sessions": len(c.energy_per_percent.samples),
            "plan_feasible": c.plan.feasible,
            "plan_uses_unknown_prices": c.plan.uses_unknown_prices,
            "plan_energy": round(c.plan.energy_planned_kwh, 2),
            "prices_until": c.prices[-1].end.isoformat() if c.prices else None,
            "plan": _blocks(c),
            "prices": _prices(c),
            "last_error": c.last_error,
        }


def _round(x: float | None, digits: int) -> float | None:
    return None if x is None else round(x, digits)


def _blocks(c: LadbradorController) -> list[dict[str, Any]]:
    """Plan slots merged into contiguous blocks (keeps attributes small)."""
    out: list[dict[str, Any]] = []
    for s in c.plan.slots:
        cost = None if s.price is None else s.price * s.kwh
        if out and out[-1]["_end"] == s.start:
            b = out[-1]
            b["_end"] = s.end
            b["kwh"] += s.kwh
            b["_cost"] = None if b["_cost"] is None or cost is None else b["_cost"] + cost
        else:
            out.append({"_start": s.start, "_end": s.end, "kwh": s.kwh, "_cost": cost})
    return [
        {
            "start": dt_util.as_local(b["_start"]).isoformat(),
            "end": dt_util.as_local(b["_end"]).isoformat(),
            "kwh": round(b["kwh"], 2),
            "avg_price": None if b["_cost"] is None or not b["kwh"] else round(b["_cost"] / b["kwh"], 4),
        }
        for b in out
    ]


def _prices(c: LadbradorController) -> list[dict[str, Any]]:
    """The prices the plan ranks by (energy price plus grid fee, after
    strømstøtte), one per metering period, from the start of today. For
    showing the plan against the prices, as a chart."""
    period_s = int(c.cfg[CONF_PERIOD_MINUTES]) * 60
    today = dt_util.start_of_local_day().timestamp()
    out: list[dict[str, Any]] = []
    last_period = None
    for s in c.prices:
        ts = s.start.timestamp()
        if s.price is None or ts < today:
            continue
        period = ts // period_s
        if period == last_period:
            continue
        last_period = period
        out.append({"start": dt_util.as_local(s.start).isoformat(), "price": round(s.price, 4)})
    return out
