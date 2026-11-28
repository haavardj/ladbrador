"""Mode select: smart, charge now, pause, off."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN, MODE_NOW, MODE_PAUSE, MODE_SMART, MODES
from .entity import LadbradorEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([ModeSelect(entry.runtime_data, "mode")])


class ModeSelect(LadbradorEntity, SelectEntity, RestoreEntity):
    _attr_options = MODES
    _attr_icon = "mdi:ev-station"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # After a reload (settings changed) the mode carries over as it was.
        kept = self.hass.data.get(DOMAIN, {}).pop(self.controller.entry.entry_id, None)
        if kept and kept[0] in MODES:
            self.controller.mode, self.controller.mode_before_pause = kept
            return
        last = await self.async_get_last_state()
        if last and last.state in MODES:
            # One-shot modes do not survive a restart.
            self.controller.mode = (
                MODE_SMART if last.state in (MODE_NOW, MODE_PAUSE) else last.state
            )

    @property
    def current_option(self) -> str:
        return self.controller.mode

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        # For a "resume" button: select this option to go back to the
        # mode that Pause interrupted.
        return {"mode_before_pause": self.controller.mode_before_pause}

    async def async_select_option(self, option: str) -> None:
        await self.controller.async_set_mode(option)
