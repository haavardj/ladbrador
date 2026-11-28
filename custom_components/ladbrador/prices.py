"""Fetch spot prices from the Tibber or Nord Pool core integrations."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import PRICE_NORDPOOL, PRICE_TIBBER
from .planner import SLOT, PriceSlot

_LOGGER = logging.getLogger(__name__)


async def async_fetch_prices(
    hass: HomeAssistant,
    source: str,
    days: list[datetime],
    *,
    nordpool_entry: str = "",
    nordpool_area: str = "",
    tibber_home: str = "",
) -> list[PriceSlot]:
    """Prices for the given days (each a local midnight). A day that is
    not published yet gives no slots.

    Prices are per kWh in the source's currency. Tibber gives the price
    you pay including taxes; Nord Pool gives the spot price.
    """
    if not days:
        return []
    if source == PRICE_TIBBER:
        end = dt_util.start_of_local_day(max(days) + timedelta(hours=36))
        return await _tibber(hass, min(days), end, tibber_home)
    if source == PRICE_NORDPOOL:
        slots: list[PriceSlot] = []
        for day in days:
            slots += await _nordpool(hass, day, nordpool_entry, nordpool_area)
        return slots
    return []


async def _tibber(
    hass: HomeAssistant, start: datetime, end: datetime, home: str
) -> list[PriceSlot]:
    resp = await hass.services.async_call(
        "tibber",
        "get_prices",
        {
            "start": start.strftime("%Y-%m-%d %H:%M:%S"),
            "end": end.strftime("%Y-%m-%d %H:%M:%S"),
        },
        blocking=True,
        return_response=True,
    )
    homes: dict = (resp or {}).get("prices", {})
    if not homes:
        return []
    rows = homes.get(home) if home else None
    if rows is None:
        if home:
            _LOGGER.warning("Tibber home %r not found; using %r", home, next(iter(homes)))
        rows = next(iter(homes.values()))
    return _rows_to_slots(
        [(dt_util.parse_datetime(r["start_time"]), None, r["price"]) for r in rows],
        scale=1.0,
    )


async def _nordpool(
    hass: HomeAssistant, day: datetime, entry: str, area: str
) -> list[PriceSlot]:
    try:
        resp = await hass.services.async_call(
            "nordpool",
            "get_prices_for_date",
            {
                "config_entry": entry,
                "date": day.date().isoformat(),
                "areas": area,
            },
            blocking=True,
            return_response=True,
        )
    except Exception as err:  # noqa: BLE001 - tomorrow is often not published yet
        _LOGGER.debug("Nord Pool prices for %s not available: %s", day.date(), err)
        return []
    rows = (resp or {}).get(area, [])
    return _rows_to_slots(
        [
            (dt_util.parse_datetime(r["start"]), dt_util.parse_datetime(r["end"]), r["price"])
            for r in rows
        ],
        scale=1 / 1000,  # NOK/MWh -> NOK/kWh
    )


def _rows_to_slots(rows: list, scale: float) -> list[PriceSlot]:
    rows = sorted((r for r in rows if r[0] is not None), key=lambda r: r[0])
    out: list[PriceSlot] = []
    for i, (start, end, price) in enumerate(rows):
        if end is None:
            end = rows[i + 1][0] if i + 1 < len(rows) else start + SLOT
        if price is None:
            continue
        out.append(PriceSlot(start, end, float(price) * scale))
    return out
