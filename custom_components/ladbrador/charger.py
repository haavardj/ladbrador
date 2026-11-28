"""Charger adapter for the Easee integration (custom_components/easee)."""

from __future__ import annotations

import logging

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

_LOGGER = logging.getLogger(__name__)

# Easee unique_id is "<charger id>_<key>"
_KEYS = {
    "status": "status",
    "power": "power",
    "current": "current",
    "dynamic_limit": "dynamic_charger_limit",
    "max_limit": "max_charger_limit",
    "reason": "reason_for_no_current",
    "session_energy": "session_energy",
    "smart_charging": "smart_charging",
}

# Statuses that say nothing about the cable: the charger has lost its
# cloud connection, or the Easee integration has no data (yet).
STATUS_UNKNOWN = {"offline", STATE_UNAVAILABLE, STATE_UNKNOWN}


class EaseeCharger:
    """Read Easee entities and send Easee service calls."""

    def __init__(self, hass: HomeAssistant, device_id: str) -> None:
        self.hass = hass
        self.device_id = device_id
        self.entities: dict[str, str] = {}

    def resolve(self) -> list[str]:
        """Find the charger's entities. Returns the keys that are missing."""
        reg = er.async_get(self.hass)
        found: dict[str, str] = {}
        for ent in er.async_entries_for_device(reg, self.device_id, include_disabled_entities=False):
            if ent.platform != "easee":
                continue
            _, _, suffix = ent.unique_id.partition("_")
            for key, wanted in _KEYS.items():
                if suffix == wanted:
                    found[key] = ent.entity_id
        self.entities = found
        return [k for k in ("status", "power", "dynamic_limit") if k not in found]

    def _state(self, key: str):
        ent = self.entities.get(key)
        return self.hass.states.get(ent) if ent else None

    def _float(self, key: str) -> float | None:
        st = self._state(key)
        try:
            return float(st.state) if st else None
        except (TypeError, ValueError):
            return None

    @property
    def status(self) -> str | None:
        st = self._state("status")
        return st.state if st else None

    @property
    def plugged(self) -> bool | None:
        """True if a car is plugged in, False if not, None if unknown.

        Unknown must not be taken as unplugged: the charger keeps
        charging through a cloud dropout or a Home Assistant restart.
        """
        status = self.status
        if status is None or status in STATUS_UNKNOWN:
            return None
        return status != "disconnected"

    @property
    def reason(self) -> str | None:
        st = self._state("reason")
        return st.state if st else None

    @property
    def power_w(self) -> float:
        st = self._state("power")
        val = self._float("power")
        if val is None:
            return 0.0
        unit = st.attributes.get("unit_of_measurement") if st else None
        return val if unit == UnitOfPower.WATT else val * 1000

    @property
    def current_a(self) -> float | None:
        return self._float("current")

    @property
    def dynamic_limit(self) -> int | None:
        val = self._float("dynamic_limit")
        return None if val is None else int(round(val))

    @property
    def max_limit(self) -> int | None:
        val = self._float("max_limit")
        return None if val is None else int(round(val))

    @property
    def smart_charging(self) -> bool | None:
        """State of Easee's smart charging switch. It only turns the
        charger's LEDs blue to show that a smart charger controls it.
        None if the switch is missing or unavailable."""
        st = self._state("smart_charging")
        if st is None or st.state not in ("on", "off"):
            return None
        return st.state == "on"

    async def async_set_smart_charging(self, on: bool) -> None:
        _LOGGER.debug("Easee smart charging switch -> %s", on)
        await self.hass.services.async_call(
            "switch",
            "turn_on" if on else "turn_off",
            {"entity_id": self.entities["smart_charging"]},
            blocking=True,
        )

    @property
    def watched_entities(self) -> list[str]:
        return [self.entities[k] for k in ("status", "power") if k in self.entities]

    async def async_set_current(self, amps: int) -> None:
        _LOGGER.debug("Easee dynamic charger limit -> %s A", amps)
        await self.hass.services.async_call(
            "easee",
            "set_charger_dynamic_limit",
            {"device_id": self.device_id, "current": amps},
            blocking=True,
        )

    async def async_resume(self) -> None:
        _LOGGER.debug("Easee resume")
        await self.hass.services.async_call(
            "easee",
            "action_command",
            {"device_id": self.device_id, "action_command": "resume"},
            blocking=True,
        )
