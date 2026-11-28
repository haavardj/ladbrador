"""Ladbrador: price-aware EV charging under a grid power limit."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.start import async_at_started

from .const import DOMAIN, PLATFORMS
from .controller import LadbradorController

type LadbradorConfigEntry = ConfigEntry[LadbradorController]


async def async_setup_entry(hass: HomeAssistant, entry: LadbradorConfigEntry) -> bool:
    controller = LadbradorController(hass, entry)
    entry.runtime_data = controller
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _start(_hass: HomeAssistant) -> None:
        # Wait for Easee, Tibber and Nord Pool to be loaded.
        await controller.async_start()

    entry.async_on_unload(async_at_started(hass, _start))
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LadbradorConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.async_stop()
    return ok


async def _async_reload(hass: HomeAssistant, entry: LadbradorConfigEntry) -> None:
    """Settings changed. Reload without letting go of the charger: the
    new controller takes over at the current limit, in the same mode."""
    controller = entry.runtime_data
    controller.reloading = True
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = (
        controller.mode,
        controller.mode_before_pause,
    )
    await hass.config_entries.async_reload(entry.entry_id)
