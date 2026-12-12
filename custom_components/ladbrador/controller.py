"""The charging controller: plans by price, regulates by power."""

from __future__ import annotations

import dataclasses
import logging
import time as monotonic_time
from collections.abc import Callable
from datetime import datetime, time, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, UnitOfPower
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .capacity import EnergyPerPercent, SessionTrace
from .charger import EaseeCharger
from .const import (
    COMMAND_RETRY_MAX,
    COMMAND_RETRY_MIN,
    CONF_BATTERY_KWH,
    CONF_CHARGER_DEVICE,
    CONF_EFFICIENCY,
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
    CONF_CHARGE_LIMIT,
    CONF_SOC_SENSOR,
    CONF_RESERVE_MINUTES,
    CONF_SUBSIDY_THRESHOLD,
    CONF_TIE_BAND,
    CONF_TIBBER_HOME,
    CONF_VOLTS,
    CONTROL_INTERVAL,
    DEFAULTS,
    FULL_RAISE_DELAY,
    DEFAULT_DEPARTURE,
    DEFAULT_PERIOD_LIMIT_KWH,
    DOMAIN,
    METER_STALE_AFTER,
    MODE_NOW,
    MODE_OFF,
    MODE_PAUSE,
    MODE_SMART,
    PRICE_NONE,
    PRICE_NORDPOOL,
    REGIME_FIXED,
    REGIME_SPOT,
    RESUME_AFTER,
    RESUME_MIN_INTERVAL,
    RESYNC_AFTER,
    SETTLE_DOWN,
    SETTLE_JUMP_W,
    SETTLE_MAX,
    SETTLE_UP,
    SMART_SWITCH_RETRY,
    SOC_LAG,
    ST_CHARGING,
    ST_DISCONNECTED,
    ST_DONE,
    ST_ERROR,
    ST_LIMITED,
    ST_NOT_CONTROLLED,
    ST_NO_PRICES,
    ST_PAUSED,
    ST_PEAK_PAUSE,
    ST_STALE_METER,
    ST_WAITING,
    SUBSIDY_RATE,
    TOMORROW_PRICES_FROM,
)
from .meter import PeriodMeter
from .planner import (
    Plan,
    PriceSlot,
    average_per_period,
    flat_prices,
    make_plan,
    next_departure,
    subsidised_fixed_prices,
)
from .prices import async_fetch_prices
from .regulator import RegulatorConfig, allowed_charger_watts, desired_amps, next_setpoint

_LOGGER = logging.getLogger(__name__)


class LadbradorController:
    """One controller per config entry (one charger)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        # The options flow stores a full copy of the settings, so options
        # replace data (a field cleared in options must stay cleared).
        cfg = {**DEFAULTS, **(entry.options or entry.data)}
        cfg[CONF_CHARGER_DEVICE] = entry.data[CONF_CHARGER_DEVICE]
        self.cfg = cfg
        self.charger = EaseeCharger(hass, cfg[CONF_CHARGER_DEVICE])
        self.reg = RegulatorConfig(
            min_amps=int(cfg[CONF_MIN_AMPS]),
            max_amps=int(cfg[CONF_MAX_AMPS]),
            margin=float(cfg[CONF_MARGIN]),
        )
        self.period = timedelta(minutes=int(cfg[CONF_PERIOD_MINUTES]))

        # User settings (set by entities, restored on start)
        self.mode: str = MODE_SMART
        # The mode Pause interrupted: where "resume" should go back to.
        self.mode_before_pause: str = MODE_SMART
        self.departure: time = time.fromisoformat(DEFAULT_DEPARTURE)
        self.period_limit_kwh: float = DEFAULT_PERIOD_LIMIT_KWH

        # Runtime state
        self.prices: list[PriceSlot] = []
        # Spot prices as fetched, from yesterday onwards
        self._spot: list[PriceSlot] = []
        self._warned_no_prices = False
        self.plan: Plan = Plan()
        self.status: str = ST_DISCONNECTED
        self.setpoint: int | None = None
        self.desired: int = 0
        self.period_used_kwh: float = 0.0
        self.house_w: float = 0.0
        self.house_avg_w: float | None = None
        self.watts_per_amp: float = float(cfg[CONF_VOLTS]) * int(cfg[CONF_PHASES])
        self.energy_needed_kwh: float = 0.0
        self.last_error: str | None = None

        self._mono = monotonic_time.monotonic  # replaced in tests
        never = float("-inf")
        self._last_change = never
        self._last_command = never
        self._last_resume = never
        self._last_smart_switch = never
        # Failed charger commands: count, and when the next try is allowed
        self._failures = 0
        self._last_attempt = never
        self._retry_at = never
        # Paused because the period's budget ran out (not by the plan or
        # the user): restart cautiously, see next_setpoint.
        self._budget_paused = False
        # Charger and grid readings may be out of step, see _settle.
        self._settle_from: float | None = None
        self._settle_until = never
        self._last_charger_w: float | None = None
        self._last_charging = never
        # Set before a reload (settings changed): keep the charger as it is
        self.reloading = False
        self._stuck_since: float | None = None
        self._connected = False
        self.meter = PeriodMeter(self.period)
        self._last_meter_update: datetime | None = None
        self._soc_value: float | None = None
        # The car's charge limit as last read. Without one, the plan is
        # for a full battery.
        self._charge_limit = 100.0
        self._kwh_since_soc = 0.0
        # Grid kWh per battery percent, learned from charging sessions
        configured = float(cfg[CONF_BATTERY_KWH]) / float(cfg[CONF_EFFICIENCY]) / 100
        self.energy_per_percent = EnergyPerPercent(configured, cfg.get(CONF_SOC_SENSOR))
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.energy_per_percent")
        self._trace = SessionTrace()
        self._session_kwh = 0.0
        # When the car stopped charging by itself in this session. After
        # that it draws power only for heating the cabin or a top-up, and
        # is never refused current (only held under the energy limit).
        self._car_stopped_at: float | None = None
        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[CALLBACK_TYPE] = []
        self._busy = False
        self._last_snapshot: tuple | None = None
        self._last_event_control = 0.0
        # True so that a charger left at a low limit is restored at start
        self._controlling = True

    # ------------------------------------------------------------ lifecycle

    async def async_start(self) -> None:
        missing = self.charger.resolve()
        if missing:
            _LOGGER.error("Easee entities not found: %s", ", ".join(missing))
        self.energy_per_percent.load(await self._store.async_load())
        await self._async_seed_meter()
        watch = [self.cfg[CONF_GRID_POWER], *self.charger.watched_entities]
        if self.cfg.get(CONF_SOC_SENSOR):
            watch.append(self.cfg[CONF_SOC_SENSOR])
        if self.cfg.get(CONF_CHARGE_LIMIT):
            watch.append(self.cfg[CONF_CHARGE_LIMIT])
        self._unsubs += [
            async_track_state_change_event(self.hass, watch, self._on_state),
            async_track_time_interval(
                self.hass, self._on_tick, timedelta(seconds=CONTROL_INTERVAL)
            ),
            async_track_time_change(self.hass, self._on_slot, minute=[0, 15, 30, 45], second=5),
            # First try for tomorrow's prices; _on_slot retries each quarter.
            async_track_time_change(
                self.hass,
                self._on_slot,
                hour=TOMORROW_PRICES_FROM[0],
                minute=TOMORROW_PRICES_FROM[1],
                second=30,
            ),
        ]
        await self.async_refresh_prices()

    async def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self.reloading:
            # The new controller takes over at the current setpoint.
            return
        await self._release()
        await self._sync_smart_switch(False, force=True)

    @callback
    def async_add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(update)
        return lambda: self._listeners.remove(update)

    def _snapshot(self) -> tuple:
        return (
            self.mode,
            self.mode_before_pause,
            self.departure,
            self._charge_limit,
            self.period_limit_kwh,
            self.status,
            self.setpoint,
            self.desired,
            round(self.period_used_kwh, 1),
            round(self.energy_needed_kwh, 1),
            tuple((s.start, round(s.kwh, 2)) for s in self.plan.slots),
            self.last_error,
        )

    def _notify(self, always: bool = False) -> None:
        snap = self._snapshot()
        if not always and snap == self._last_snapshot:
            return
        self._last_snapshot = snap
        for update in list(self._listeners):
            update()

    # ------------------------------------------------------------ settings

    async def async_set_mode(self, mode: str) -> None:
        if mode == MODE_PAUSE and self.mode != MODE_PAUSE:
            self.mode_before_pause = self.mode
        self.mode = mode
        self._last_change = float("-inf")  # act on a user's choice at once
        if mode == MODE_OFF:
            await self._release()
        self.replan()
        await self._control(force=True)

    async def async_set_departure(self, value: time) -> None:
        self.departure = value
        self.replan()
        await self._control(force=True)

    async def async_set_period_limit(self, value: float) -> None:
        self.period_limit_kwh = value
        self.replan()
        await self._control(force=True)

    # ------------------------------------------------------------ events

    @callback
    def _on_state(self, event: Event) -> None:
        if event.data["entity_id"] == self.cfg[CONF_GRID_POWER]:
            # Count every meter reading, at the time it was taken.
            new_state = event.data.get("new_state")
            if new_state is not None:
                self.meter.add(new_state.last_changed, self._grid_watts(new_state))
        if event.data["entity_id"] == self.cfg.get(CONF_CHARGE_LIMIT):
            before = self._charge_limit
            if self.charge_limit() != before:
                # A new limit in the car: plan again rather than keep
                # the car topped up.
                self._car_stopped_at = None
                self.replan()
                self.hass.async_create_task(self._control(force=True))
            return
        if event.data["entity_id"] == self.cfg.get(CONF_SOC_SENSOR):
            new = _as_float(event.data.get("new_state"))
            old = _as_float(event.data.get("old_state"))
            if new is not None and old is not None and new != old:
                # After the car stops by itself, energy goes to the cabin,
                # so only the late readings of the charging itself count.
                stopped = self._car_stopped_at
                fresh = stopped is None or self._mono() - stopped < SOC_LAG
                if self._connected and self._charged_lately() and fresh:
                    self._trace.step(old, new, self._session_kwh)
            if new is not None and new != self._soc_value:
                before = self.energy_needed_kwh
                self._soc_value = new
                self._kwh_since_soc = 0.0
                after = self.compute_energy_needed()
                if self._connected and self._charged_lately() and after > before:
                    # The car's battery reading lags behind the charging
                    # (it once reported +1 % after 3.5 kWh). Keep the need
                    # where it was rather than plan to charge more.
                    self._kwh_since_soc = after - before
                self.replan()
            self.hass.async_create_task(self._control(force=True))
            return
        # The meter updates every few seconds; react at most every 5 s.
        mono = self._mono()
        if mono - self._last_event_control < 5:
            return
        self._last_event_control = mono
        self.hass.async_create_task(self._control())

    async def _on_tick(self, _now: datetime) -> None:
        await self._control()

    async def _on_slot(self, _now: datetime) -> None:
        await self.async_refresh_prices()

    @property
    def _regime(self) -> str:
        return self.cfg.get(CONF_PRICE_REGIME, REGIME_SPOT)

    @property
    def _price_free(self) -> bool:
        """Spot contract without a price source: charge at once."""
        return self._regime == REGIME_SPOT and self.cfg[CONF_PRICE_SOURCE] == PRICE_NONE

    @property
    def _needs_spot(self) -> bool:
        """Spot contracts plan by spot price. Fixed price needs the raw
        spot price for strømstønad, which only Nord Pool gives."""
        source = self.cfg[CONF_PRICE_SOURCE]
        if self._regime == REGIME_SPOT:
            return source != PRICE_NONE
        return self._regime == REGIME_FIXED and source == PRICE_NORDPOOL

    @property
    def currency(self) -> str:
        """Currency of the planned cost."""
        if self._needs_spot and self.cfg[CONF_PRICE_SOURCE] == PRICE_NORDPOOL:
            entry = self.hass.config_entries.async_get_entry(self.cfg.get(CONF_NORDPOOL_ENTRY, ""))
            if entry and entry.data.get("currency"):
                return entry.data["currency"]
        return self.hass.config.currency

    def _spot_covers(self, day: datetime) -> bool:
        end = dt_util.start_of_local_day(day + timedelta(hours=36))
        return any(day <= p.start < end for p in self._spot)

    async def _async_fetch_spot(self, now: datetime) -> None:
        """Fetch the days that are missing. Today's prices never change,
        so they are fetched once. Tomorrow's are asked for from a few
        minutes past 13:00, then every 15 minutes until they arrive."""
        today = dt_util.start_of_local_day(now)
        tomorrow = dt_util.start_of_local_day(today + timedelta(hours=36))
        local = dt_util.as_local(now)
        days = []
        if not self._spot_covers(today):
            days.append(today)
        if not self._spot_covers(tomorrow) and (local.hour, local.minute) >= TOMORROW_PRICES_FROM:
            days.append(tomorrow)
        if not days:
            return
        source = self.cfg[CONF_PRICE_SOURCE]
        try:
            new = await async_fetch_prices(
                self.hass,
                source,
                days,
                nordpool_entry=self.cfg.get(CONF_NORDPOOL_ENTRY, ""),
                nordpool_area=self.cfg.get(CONF_NORDPOOL_AREA, ""),
                tibber_home=self.cfg.get(CONF_TIBBER_HOME, ""),
            )
        except Exception as err:  # noqa: BLE001
            new = []
            _LOGGER.debug("Could not fetch prices from %s: %s", source, err)
        # Keep yesterday: its prices are the estimate for hours that are
        # not published yet.
        keep_from = today - timedelta(days=1)
        fetched = {p.start for p in new}
        merged = [p for p in self._spot if p.start >= keep_from and p.start not in fetched]
        self._spot = sorted(merged + [p for p in new if p.start >= keep_from], key=lambda p: p.start)
        if self._spot_covers(today):
            self._warned_no_prices = False
        elif not self._warned_no_prices:
            self._warned_no_prices = True
            _LOGGER.warning("No prices for today from %s; trying again every 15 minutes", source)

    def _build_prices(self, now: datetime) -> None:
        """The prices to plan with: energy price plus grid fee."""
        if self._regime == REGIME_SPOT:
            prices = average_per_period(self._spot, int(self.cfg[CONF_PERIOD_MINUTES]))
        else:
            # Norgespris or fixed price: the same energy price every hour.
            # With a fixed price, strømstønad makes hours with a high spot
            # price cheaper. Norgespris covers, and strømstønad is paid
            # for, 5,000 kWh a month; few households get near it.
            start = dt_util.start_of_local_day(now)
            end = dt_util.start_of_local_day(start + timedelta(hours=60))
            fixed = float(self.cfg[CONF_FIXED_PRICE])
            if self._needs_spot:
                # Strømstønad is computed from each hour's spot price.
                spot = average_per_period(self._spot, 60)
                threshold = float(self.cfg.get(CONF_SUBSIDY_THRESHOLD, DEFAULTS[CONF_SUBSIDY_THRESHOLD]))
                prices = subsidised_fixed_prices(spot, start, end, fixed, threshold, SUBSIDY_RATE)
            else:
                prices = flat_prices(start, end, fixed)
        self.prices = [self._with_grid_fee(p) for p in prices]

    async def async_refresh_prices(self) -> None:
        now = dt_util.now()
        if self._needs_spot:
            await self._async_fetch_spot(now)
        self._build_prices(now)
        self.replan()
        await self._control(force=True)

    def _with_grid_fee(self, p: PriceSlot) -> PriceSlot:
        local = dt_util.as_local(p.start)
        day = 6 <= local.hour < 22
        fee = float(self.cfg[CONF_GRID_FEE_DAY] if day else self.cfg[CONF_GRID_FEE_NIGHT])
        return PriceSlot(p.start, p.end, None if p.price is None else p.price + fee)

    # ------------------------------------------------------------ planning

    def soc(self) -> float | None:
        ent = self.cfg.get(CONF_SOC_SENSOR)
        if not ent:
            return None
        return _as_float(self.hass.states.get(ent))

    def charge_limit(self) -> float:
        """The car's charge limit in percent. The last reading stays
        when the car does not answer."""
        ent = self.cfg.get(CONF_CHARGE_LIMIT)
        value = _as_float(self.hass.states.get(ent)) if ent else None
        if value is not None:
            self._charge_limit = value
        return self._charge_limit

    @property
    def kwh_per_percent(self) -> float:
        """Grid kWh per battery percent: learned if allowed and known,
        otherwise from the configured capacity and efficiency."""
        learned = self.energy_per_percent.learned
        if learned is not None and self.cfg.get(CONF_LEARN_ENERGY, True):
            return learned
        return self.energy_per_percent.configured

    def compute_energy_needed(self) -> float:
        """kWh from the grid still needed to reach the car's charge limit.

        This is an estimate for the plan. Only the car knows when it is
        done: a cold battery takes more energy than the estimate (12 Dec
        2026: 0.92 kWh per percent, 0.76 learned). Until the car stops by
        itself, the need stays at one percent's energy or more, so the
        plan always has a slot left and the charging goes on.
        """
        soc = self.soc()
        if soc is None:
            need = float(self.cfg[CONF_FALLBACK_KWH])
        else:
            need = max(0.0, self.charge_limit() - soc) * self.kwh_per_percent
        need = max(0.0, need - self._kwh_since_soc)
        if self._connected and self._car_stopped_at is None:
            need = max(need, self.kwh_per_percent)
        return need

    def _end_session(self) -> None:
        """Learn from the session that ended, then forget it."""
        value = self._trace.kwh_per_percent()
        if self.energy_per_percent.add(value):
            _LOGGER.debug("Session: %.3f kWh per percent; learned %s", value,
                          self.energy_per_percent.learned)
            self._store.async_delay_save(self.energy_per_percent.dump, 10)
        elif value is not None:
            _LOGGER.info("Session ignored: %.3f kWh per percent is far from the configured %.3f",
                         value, self.energy_per_percent.configured)
        self._trace = SessionTrace()
        self._session_kwh = 0.0

    def charge_power_kw(self) -> float:
        """Charging power to plan with: charger max, less what the
        period limit leaves after the usual house load."""
        charger_kw = self._max_amps() * self.watts_per_amp / 1000
        limit_kw = self.period_limit_kwh / (self.period.total_seconds() / 3600) * self.reg.margin
        house_kw = (self.house_avg_w if self.house_avg_w is not None else self.house_w) / 1000
        min_kw = self.reg.min_amps * self.watts_per_amp / 1000
        return max(min_kw, min(charger_kw, limit_kw - house_kw))

    def _max_amps(self) -> int:
        """The configured maximum, but never above the charger's own."""
        cap = self.charger.max_limit
        return min(self.reg.max_amps, cap) if cap else self.reg.max_amps

    def _cap(self, amps: int) -> int:
        top = self._max_amps()
        if amps <= top:
            return amps
        return top if top >= self.reg.min_amps else 0

    @callback
    def replan(self) -> None:
        now = dt_util.now()
        self.energy_needed_kwh = self.compute_energy_needed()
        if not self._connected or self.mode != MODE_SMART:
            # Only Smart follows a plan. In the other modes there is no
            # next start or planned end to show.
            self.plan = Plan()
        else:
            dep = next_departure(now, self.departure.hour, self.departure.minute)
            self.plan = make_plan(
                now,
                dep,
                self.energy_needed_kwh,
                self.prices,
                self.charge_power_kw(),
                tie_band=float(self.cfg[CONF_TIE_BAND]),
                reserve=timedelta(minutes=int(self.cfg[CONF_RESERVE_MINUTES])),
                charging=self._charged_lately(),
            )
        self._notify()

    # ------------------------------------------------------------ control

    async def _control(self, force: bool = False) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            await self._control_inner()
        except Exception as err:  # noqa: BLE001
            self.last_error = _describe(err)
            self.status = ST_ERROR
            _LOGGER.warning("Charging control failed: %s", self.last_error)
        finally:
            self._busy = False
            self._notify(always=force)

    async def _control_inner(self) -> None:
        now = dt_util.now()
        mono = self._mono()
        self._update_meter(now)
        if self.charger.status == "charging":
            self._last_charging = mono
        self._learn_watts_per_amp()
        # Follows the energy delivered since the last battery reading.
        self.energy_needed_kwh = self.compute_energy_needed()

        # Unknown charger status (cloud dropout, restart): assume the cable
        # is where it was, and keep regulating a session that was running.
        plugged = self.charger.plugged
        connected = self._connected if plugged is None else plugged
        if connected != self._connected:
            self._connected = connected
            if connected:
                # New session: nothing delivered yet.
                self._kwh_since_soc = 0.0
                self._last_charging = float("-inf")
                self._trace = SessionTrace()
                self._session_kwh = 0.0
                self._car_stopped_at = None
                self.replan()
            else:
                self._end_session()
                # Session over: one-shot modes go back to smart.
                if self.mode in (MODE_NOW, MODE_PAUSE):
                    self.mode = MODE_SMART
                self.mode_before_pause = MODE_SMART
                self.plan = Plan()

        # Blue LEDs while Ladbrador controls the charger, as under Tibber.
        await self._sync_smart_switch(self.mode != MODE_OFF)

        if self.mode == MODE_OFF:
            self.status = ST_NOT_CONTROLLED
            return

        if not connected:
            self.status = ST_DISCONNECTED
            # Leave the charger at full current so it charges normally
            # if Home Assistant is down at the next plug-in. Only when the
            # charger says the car is unplugged, not when it says nothing.
            if plugged is False:
                await self._release()
            return

        self._controlling = True
        if self.setpoint is None:
            self.setpoint = self.charger.dynamic_limit or 0

        # Do we want to charge now? The plan says when. The car says when
        # it is done: the battery level and the energy count do not.
        if self.charger.status == "completed" and self._car_stopped_at is None:
            self._car_stopped_at = mono
        # Full, or was full: heating the cabin before departure makes the
        # charger report charging again (7 Dec 2026). Refusing current
        # then makes the car heat from its battery and flag an error.
        car_full = self.charger.status == "completed" or self._car_stopped_at is not None
        price_free = self._price_free
        no_prices = not self.prices and not price_free
        if self.mode == MODE_PAUSE:
            want, base_status = False, ST_PAUSED
        elif car_full:
            # The car stopped by itself. Keep current available (under the
            # energy limit) so it can heat the cabin from the grid before
            # departure; it draws nothing otherwise.
            want, base_status = True, ST_DONE
        elif self.mode == MODE_NOW:
            want, base_status = True, ST_CHARGING
        elif no_prices or price_free:
            want = True
            base_status = ST_NO_PRICES if no_prices else ST_CHARGING
        else:
            want = self.plan.active(now) or (
                not self.plan.slots and self.energy_needed_kwh > 0
            )
            base_status = ST_CHARGING if want else ST_WAITING

        # How much may we draw?
        stale = self._meter_stale(now)
        hard_target: int | None = None
        if not want:
            target = 0
        else:
            seconds_left = (self._period_end() - now).total_seconds()
            args = (self.period_limit_kwh, self.period_used_kwh, seconds_left, self.house_w)
            watts = allowed_charger_watts(*args, self.reg.margin)
            target = self._cap(desired_amps(watts, self.watts_per_amp, self.reg))
            # Amps that end the period exactly at the limit: above this,
            # waiting out the down delay would break the limit.
            hard_target = self._cap(
                desired_amps(allowed_charger_watts(*args, 1.0), self.watts_per_amp, self.reg)
            )
            if stale:
                # No fresh readings: the count runs on the last known load.
                # Charge at the minimum current at most, pause if that
                # count says the budget is spent, and lower at once.
                target = min(target, self.reg.min_amps)
                hard_target = target
        self.desired = target

        since = mono - self._last_change
        if not want:
            new = 0
            self._budget_paused = False
        else:
            reg = self.reg
            if car_full:
                # Nothing to charge: keep current available for the cabin,
                # but raise it only now and then.
                reg = dataclasses.replace(
                    reg, up_delay=FULL_RAISE_DELAY, small_up_delay=float("inf")
                )
            new = next_setpoint(
                self.setpoint, target, since, reg, hard_target, cautious=self._budget_paused
            )
            if new == 0 and self.setpoint:
                self._budget_paused = True
            elif new:
                self._budget_paused = False

        # Someone else changed the limit (Easee app)? Re-send ours.
        actual = self.charger.dynamic_limit
        resync = (
            actual is not None
            and actual != self.setpoint
            and mono - self._last_command > RESYNC_AFTER
        )
        pending = new != self.setpoint or resync
        if not pending:
            self._failures = 0
        elif self._may_send(mono, lowering=new < self.setpoint):
            _LOGGER.debug(
                "Set %s A (was %s, actual %s): want=%s target=%s mode=%s status=%s "
                "plan_active=%s slots=%d prices=%d used=%.2f house=%.0f",
                new, self.setpoint, actual, want, target, self.mode,
                self.charger.status, self.plan.active(now), len(self.plan.slots),
                len(self.prices), self.period_used_kwh, self.house_w,
            )
            if await self._send_current(new, mono):
                if new != self.setpoint:
                    self._last_change = mono
                    self._settle(mono, SETTLE_DOWN if new < self.setpoint else SETTLE_UP)
                self._last_command = mono
                self.setpoint = new

        await self._maybe_resume(mono)

        charging = want and base_status in (ST_CHARGING, ST_NO_PRICES)
        if charging and stale:
            self.status = ST_STALE_METER
        elif charging and target == 0:
            self.status = ST_PEAK_PAUSE
        elif charging and self.setpoint < self._max_amps() and base_status == ST_CHARGING:
            # By the current that is set: the target moves with the house
            # load, and the status would flicker with it.
            self.status = ST_LIMITED
        else:
            self.status = base_status
        if self._failures:
            # The charger does not take commands; last_error says why.
            self.status = ST_ERROR
        else:
            self.last_error = None

    def _may_send(self, mono: float, lowering: bool) -> bool:
        """After a failed command, wait before the next try. Lowering the
        current protects the energy limit, so it waits the shortest."""
        if not self._failures:
            return True
        if lowering:
            return mono - self._last_attempt >= COMMAND_RETRY_MIN
        return mono >= self._retry_at

    async def _send_current(self, amps: int, mono: float) -> bool:
        self._last_attempt = mono
        try:
            await self.charger.async_set_current(amps)
        except Exception as err:  # noqa: BLE001 - Easee cloud or integration down
            self._failures += 1
            delay = min(COMMAND_RETRY_MAX, COMMAND_RETRY_MIN * 2 ** (self._failures - 1))
            self._retry_at = mono + delay
            self.last_error = _describe(err)
            log = _LOGGER.warning if self._failures == 1 else _LOGGER.debug
            log(
                "Could not set the charger limit to %s A (try %d): %s",
                amps, self._failures, self.last_error,
            )
            return False
        self._failures = 0
        return True

    async def _maybe_resume(self, mono: float) -> None:
        """Easee sometimes stays in awaiting_start after the limit is
        raised again; nudge it with resume."""
        waiting = (
            self.setpoint
            and self.setpoint >= self.reg.min_amps
            and self.charger.status == "awaiting_start"
        )
        if not waiting:
            self._stuck_since = None
            return
        if self._stuck_since is None:
            self._stuck_since = mono
            return
        if mono - self._stuck_since < RESUME_AFTER or mono - self._last_resume < RESUME_MIN_INTERVAL:
            return
        self._last_resume = mono
        await self.charger.async_resume()
        # resume sets the limit to max; put ours back
        await self.charger.async_set_current(self.setpoint)
        self._last_command = mono

    async def _sync_smart_switch(self, on: bool, force: bool = False) -> None:
        """Set Easee's smart charging switch (LED colour only). The
        switch state comes from the Easee cloud and can lag, so try at
        most every SMART_SWITCH_RETRY seconds."""
        state = self.charger.smart_charging
        if state is None or state == on:
            return
        mono = self._mono()
        if not force and mono - self._last_smart_switch < SMART_SWITCH_RETRY:
            return
        self._last_smart_switch = mono
        try:
            await self.charger.async_set_smart_charging(on)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Could not set Easee smart charging switch: %s", _describe(err))

    async def _release(self) -> None:
        """Hand the charger back at full current."""
        if not self._controlling:
            return
        self._controlling = False
        full = self.charger.max_limit or self.reg.max_amps
        if self.charger.dynamic_limit != full:
            try:
                await self.charger.async_set_current(full)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Could not restore charger limit: %s", _describe(err))
        self.setpoint = None

    # ------------------------------------------------------------ metering

    def _period_end(self) -> datetime:
        return dt_util.utc_from_timestamp(self.meter.start_ts + self.meter.period_s)

    async def _async_seed_meter(self) -> None:
        """Count this period from the recorder's history of the grid
        sensor, so a restart mid-period does not lose energy."""
        now = dt_util.now()
        start = dt_util.utc_from_timestamp(
            now.timestamp() - now.timestamp() % self.meter.period_s
        )
        entity = self.cfg[CONF_GRID_POWER]
        try:
            from homeassistant.components.recorder import get_instance, history

            states = await get_instance(self.hass).async_add_executor_job(
                lambda: history.state_changes_during_period(
                    self.hass, start, None, entity, no_attributes=True,
                    include_start_time_state=True,
                )
            )
            scale = self._grid_scale()
            samples = [
                (st.last_changed, None if (v := _as_float(st)) is None else v * scale)
                for st in states.get(entity, [])
            ]
            self.meter.seed(samples, now)
        except Exception as err:  # noqa: BLE001 - recorder off or not ready
            _LOGGER.info("No history for %s (%s); estimating this period", entity, err)
        self.meter.add(now, self._grid_watts())
        # Still a gap at the start (no history)? Assume the current load.
        self.meter.fill_missing_start()
        _LOGGER.debug(
            "Meter seeded: %.3f kWh since %s", self.meter.used_kwh(now), start
        )

    def _grid_scale(self) -> float:
        st = self.hass.states.get(self.cfg[CONF_GRID_POWER])
        unit = st.attributes.get("unit_of_measurement") if st else None
        return 1000.0 if unit == UnitOfPower.KILO_WATT else 1.0

    def _grid_watts(self, state=None) -> float | None:
        if state is None:
            state = self.hass.states.get(self.cfg[CONF_GRID_POWER])
        val = _as_float(state)
        return None if val is None else val * self._grid_scale()

    def _update_meter(self, now: datetime) -> None:
        grid_w = self._grid_watts()
        charger_w = self.charger.power_w
        last = self._last_meter_update
        dt = 0.0 if last is None else max(0.0, (now - last).total_seconds())
        self._last_meter_update = now
        mono = self._mono()
        if (
            self._last_charger_w is not None
            and abs(charger_w - self._last_charger_w) > SETTLE_JUMP_W
        ):
            self._settle(mono, SETTLE_DOWN)
        self._last_charger_w = charger_w
        if grid_w is not None:
            if self.house_avg_w is None or mono >= self._settle_until:
                self.house_w = max(0.0, grid_w - charger_w)
                self._settle_from = None
            # ~30 minute moving average for planning
            if self.house_avg_w is None:
                self.house_avg_w = self.house_w
            else:
                self.house_avg_w += min(1.0, dt / 1800) * (self.house_w - self.house_avg_w)
        # car energy since the last SoC reading
        self._kwh_since_soc += charger_w * dt / 3_600_000
        self._session_kwh += charger_w * dt / 3_600_000
        self.period_used_kwh = self.meter.used_kwh(now)

    def _settle(self, mono: float, seconds: float) -> None:
        """Keep the house load as it is until charger and grid readings
        agree again, at most SETTLE_MAX from the first change."""
        if self._settle_from is None:
            self._settle_from = mono
        self._settle_until = min(
            max(self._settle_until, mono + seconds), self._settle_from + SETTLE_MAX
        )

    def _charged_lately(self) -> bool:
        return (
            self.charger.status == "charging" or self._mono() - self._last_charging < SOC_LAG
        )

    def _meter_stale(self, now: datetime) -> bool:
        st = self.hass.states.get(self.cfg[CONF_GRID_POWER])
        if st is None or st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return True
        return (now - st.last_reported).total_seconds() > METER_STALE_AFTER

    def _learn_watts_per_amp(self) -> None:
        amps = self.charger.current_a
        watts = self.charger.power_w
        if amps and amps >= self.reg.min_amps and watts > 500:
            ratio = watts / amps
            if 100 < ratio < 1000:
                self.watts_per_amp += 0.05 * (ratio - self.watts_per_amp)


def _describe(err: Exception) -> str:
    """An error as text; some exceptions carry no message."""
    return str(err) or type(err).__name__


def _as_float(state) -> float | None:
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    try:
        return float(state.state)
    except (TypeError, ValueError):
        return None
