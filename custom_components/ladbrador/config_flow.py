"""Config and options flow for Ladbrador."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector as sel

from .const import (
    CONF_BATTERY_KWH,
    CONF_CHARGER_DEVICE,
    CONF_EFFICIENCY,
    CONF_CHARGE_LIMIT,
    CONF_FALLBACK_KWH,
    CONF_FIXED_PRICE,
    CONF_GRID_FEE_DAY,
    CONF_GRID_FEE_NIGHT,
    CONF_GRID_POWER,
    CONF_LEARN_ENERGY,
    CONF_MARGIN,
    CONF_MAX_AMPS,
    CONF_MIN_AMPS,
    CONF_NORDPOOL_AREA,
    CONF_NORDPOOL_ENTRY,
    CONF_PERIOD_MINUTES,
    CONF_PHASES,
    CONF_PRICE_REGIME,
    CONF_PRICE_SOURCE,
    CONF_RESERVE_MINUTES,
    CONF_SOC_SENSOR,
    CONF_SUBSIDY_THRESHOLD,
    CONF_TIE_BAND,
    CONF_TIBBER_HOME,
    CONF_VOLTS,
    DEFAULTS,
    DOMAIN,
    PRICE_NORDPOOL,
    PRICE_REGIMES,
    PRICE_SOURCES,
    PRICE_TIBBER,
    REGIME_FIXED,
    REGIME_NORGESPRIS,
    REGIME_SPOT,
)


def _num(
    min_: float, max_: float, step: float | str, unit: str | None = None
) -> sel.NumberSelector:
    cfg = sel.NumberSelectorConfig(min=min_, max=max_, step=step, mode=sel.NumberSelectorMode.BOX)
    if unit:
        cfg["unit_of_measurement"] = unit
    return sel.NumberSelector(cfg)


def _opt(key: str, values: dict) -> vol.Optional:
    """Optional field pre-filled with the current value, but clearable."""
    return vol.Optional(key, description={"suggested_value": values.get(key)})


def meter_schema(v: dict) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_GRID_POWER, default=v.get(CONF_GRID_POWER, vol.UNDEFINED)): sel.EntitySelector(
                sel.EntitySelectorConfig(domain="sensor", device_class="power")
            ),
            vol.Required(CONF_PRICE_REGIME, default=v.get(CONF_PRICE_REGIME, DEFAULTS[CONF_PRICE_REGIME])): sel.SelectSelector(
                sel.SelectSelectorConfig(options=PRICE_REGIMES, translation_key="price_regime")
            ),
            vol.Required(CONF_PRICE_SOURCE, default=v.get(CONF_PRICE_SOURCE, DEFAULTS[CONF_PRICE_SOURCE])): sel.SelectSelector(
                sel.SelectSelectorConfig(options=PRICE_SOURCES, translation_key="price_source")
            ),
        }
    )


def _regime(v: dict) -> str:
    return v.get(CONF_PRICE_REGIME, DEFAULTS[CONF_PRICE_REGIME])


def _uses_spot(v: dict) -> bool:
    """Spot prices are needed for spot contracts, and for fixed price
    because strømstønad follows the spot price. Not for Norgespris."""
    return _regime(v) != REGIME_NORGESPRIS


def price_schema(v: dict, nordpool: list[ConfigEntry]) -> vol.Schema:
    """`nordpool` lists the Nord Pool config entries.

    A plain select of those entries is used, not ConfigEntrySelector:
    the frontend (2026.9) cannot render a required config_entry field
    without a default and shows an empty form.
    """
    fields: dict = {}
    if _regime(v) != REGIME_SPOT:
        price = v.get(CONF_FIXED_PRICE, DEFAULTS[CONF_FIXED_PRICE])
        fields[vol.Required(CONF_FIXED_PRICE, default=price)] = _num(0, 10, "any")
    if _regime(v) == REGIME_FIXED:
        threshold = v.get(CONF_SUBSIDY_THRESHOLD, DEFAULTS[CONF_SUBSIDY_THRESHOLD])
        fields[vol.Required(CONF_SUBSIDY_THRESHOLD, default=threshold)] = _num(0, 10, "any")
    if _uses_spot(v) and v.get(CONF_PRICE_SOURCE) == PRICE_NORDPOOL and nordpool:
        ids = [e.entry_id for e in nordpool]
        entry_id = v.get(CONF_NORDPOOL_ENTRY)
        if entry_id not in ids:
            entry_id = ids[0]
        fields[vol.Required(CONF_NORDPOOL_ENTRY, default=entry_id)] = sel.SelectSelector(
            sel.SelectSelectorConfig(
                options=[sel.SelectOptionDict(value=e.entry_id, label=e.title) for e in nordpool]
            )
        )
        entry = next(e for e in nordpool if e.entry_id == entry_id)
        areas = list(entry.data.get("areas") or [])
        area = v.get(CONF_NORDPOOL_AREA) or (areas[0] if areas else DEFAULTS[CONF_NORDPOOL_AREA])
        if areas:
            fields[vol.Required(CONF_NORDPOOL_AREA, default=area if area in areas else areas[0])] = (
                sel.SelectSelector(sel.SelectSelectorConfig(options=areas))
            )
        else:
            fields[vol.Required(CONF_NORDPOOL_AREA, default=area)] = sel.TextSelector()
    if _regime(v) == REGIME_SPOT and v.get(CONF_PRICE_SOURCE) == PRICE_TIBBER:
        fields[_opt(CONF_TIBBER_HOME, v)] = sel.TextSelector()
    for key in (CONF_GRID_FEE_DAY, CONF_GRID_FEE_NIGHT):
        fields[vol.Required(key, default=v.get(key, DEFAULTS[key]))] = _num(0, 10, "any")
    # Planner tie-break: one block instead of a split when it costs at most
    # this much more per kWh, and time kept free before departure.
    fields[vol.Required(CONF_TIE_BAND, default=v.get(CONF_TIE_BAND, DEFAULTS[CONF_TIE_BAND]))] = (
        _num(0, 1, "any")
    )
    fields[vol.Required(
        CONF_RESERVE_MINUTES, default=v.get(CONF_RESERVE_MINUTES, DEFAULTS[CONF_RESERVE_MINUTES])
    )] = _num(0, 180, 15, "min")
    return vol.Schema(fields)


def car_schema(v: dict) -> vol.Schema:
    return vol.Schema(
        {
            _opt(CONF_SOC_SENSOR, v): sel.EntitySelector(
                sel.EntitySelectorConfig(domain="sensor", device_class="battery")
            ),
            _opt(CONF_CHARGE_LIMIT, v): sel.EntitySelector(
                sel.EntitySelectorConfig(domain=["number", "sensor", "input_number"])
            ),
            vol.Required(CONF_BATTERY_KWH, default=v.get(CONF_BATTERY_KWH, DEFAULTS[CONF_BATTERY_KWH])): _num(5, 200, 0.5, "kWh"),
            vol.Required(CONF_EFFICIENCY, default=v.get(CONF_EFFICIENCY, DEFAULTS[CONF_EFFICIENCY])): _num(0.5, 1, 0.01),
            vol.Required(CONF_LEARN_ENERGY, default=v.get(CONF_LEARN_ENERGY, DEFAULTS[CONF_LEARN_ENERGY])): sel.BooleanSelector(),
            vol.Required(CONF_FALLBACK_KWH, default=v.get(CONF_FALLBACK_KWH, DEFAULTS[CONF_FALLBACK_KWH])): _num(1, 200, 1, "kWh"),
        }
    )


def electrical_schema(v: dict) -> vol.Schema:
    def d(key):
        return v.get(key, DEFAULTS[key])

    return vol.Schema(
        {
            vol.Required(CONF_PHASES, default=str(d(CONF_PHASES))): sel.SelectSelector(
                sel.SelectSelectorConfig(options=["1", "3"])
            ),
            vol.Required(CONF_VOLTS, default=d(CONF_VOLTS)): _num(100, 400, 1, "V"),
            vol.Required(CONF_MIN_AMPS, default=d(CONF_MIN_AMPS)): _num(6, 16, 1, "A"),
            vol.Required(CONF_MAX_AMPS, default=d(CONF_MAX_AMPS)): _num(6, 80, 1, "A"),
            vol.Required(CONF_PERIOD_MINUTES, default=str(d(CONF_PERIOD_MINUTES))): sel.SelectSelector(
                sel.SelectSelectorConfig(options=["60", "15"])
            ),
            vol.Required(CONF_MARGIN, default=d(CONF_MARGIN)): _num(0.8, 1, 0.01),
        }
    )


def _clean(data: dict) -> dict:
    out = dict(data)
    for key in (CONF_PHASES, CONF_PERIOD_MINUTES, CONF_MIN_AMPS, CONF_MAX_AMPS, CONF_RESERVE_MINUTES):
        if key in out:
            out[key] = int(out[key])
    return out


class _Steps:
    """Shared steps: meter -> prices -> car -> electrical."""

    values: dict[str, Any]

    def _finish(self, user_input: dict) -> ConfigFlowResult:
        raise NotImplementedError

    def _update(self, schema: vol.Schema, user_input: dict) -> None:
        # Optional fields left empty must clear the stored value.
        for key in schema.schema:
            name = str(key)
            if isinstance(key, vol.Optional) and name not in user_input:
                self.values.pop(name, None)
        self.values.update(_clean(user_input))

    def _nordpool_entries(self) -> list[ConfigEntry]:
        return self.hass.config_entries.async_entries("nordpool")

    async def async_step_meter(self, user_input=None) -> ConfigFlowResult:
        schema = meter_schema(self.values)
        errors: dict[str, str] = {}
        if user_input is not None:
            source = user_input.get(CONF_PRICE_SOURCE)
            if _regime(user_input) == REGIME_FIXED and source == PRICE_TIBBER:
                # Strømstønad follows the raw spot price. Tibber's price
                # includes its markup and taxes.
                errors["base"] = "fixed_needs_nordpool"
            elif _uses_spot(user_input) and source == PRICE_NORDPOOL and not self._nordpool_entries():
                errors["base"] = "no_nordpool"
            else:
                self._update(schema, user_input)
                return await self.async_step_prices()
        return self.async_show_form(step_id="meter", data_schema=schema, errors=errors)

    async def async_step_prices(self, user_input=None) -> ConfigFlowResult:
        schema = price_schema(self.values, self._nordpool_entries())
        if user_input is not None:
            self._update(schema, user_input)
            return await self.async_step_car()
        return self.async_show_form(step_id="prices", data_schema=schema)

    async def async_step_car(self, user_input=None) -> ConfigFlowResult:
        schema = car_schema(self.values)
        if user_input is not None:
            self._update(schema, user_input)
            return await self.async_step_electrical()
        return self.async_show_form(step_id="car", data_schema=schema)

    async def async_step_electrical(self, user_input=None) -> ConfigFlowResult:
        schema = electrical_schema(self.values)
        errors: dict[str, str] = {}
        if user_input is not None:
            if int(user_input[CONF_MIN_AMPS]) > int(user_input[CONF_MAX_AMPS]):
                errors["base"] = "min_above_max"
            else:
                self._update(schema, user_input)
                return self._finish(self.values)
        return self.async_show_form(step_id="electrical", data_schema=schema, errors=errors)


class LadbradorConfigFlow(_Steps, ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self.values = {}

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        schema = vol.Schema(
            {
                vol.Required("name", default="Elbil"): sel.TextSelector(),
                vol.Required(CONF_CHARGER_DEVICE): sel.DeviceSelector(
                    sel.DeviceSelectorConfig(
                        integration="easee", entity=sel.EntityFilterSelectorConfig(domain="switch")
                    )
                ),
            }
        )
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_CHARGER_DEVICE])
            self._abort_if_unique_id_configured()
            self.values.update(user_input)
            return await self.async_step_meter()
        return self.async_show_form(step_id="user", data_schema=schema)

    def _finish(self, user_input: dict) -> ConfigFlowResult:
        data = dict(user_input)
        name = data.pop("name")
        return self.async_create_entry(title=name, data=data)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return LadbradorOptionsFlow()


class LadbradorOptionsFlow(_Steps, OptionsFlow):
    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        self.values = {**self.config_entry.data, **self.config_entry.options}
        return await self.async_step_meter()

    def _finish(self, user_input: dict) -> ConfigFlowResult:
        opts = {k: v for k, v in user_input.items() if k != CONF_CHARGER_DEVICE}
        return self.async_create_entry(data=opts)
