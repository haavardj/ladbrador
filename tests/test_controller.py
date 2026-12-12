"""Controller and setup flow, run inside Home Assistant's test harness.

Skipped where pytest-homeassistant-custom-component is not installed
(it does not run on Windows). The Easee charger is faked: its entities
are plain states, and its services record what the controller sends.
"""

import time
from datetime import timedelta

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant, SupportsResponse  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402
from homeassistant.helpers import device_registry as dr  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

# Imported here so that Home Assistant's loader finds this repository's
# custom_components package, not the test harness's own.
from custom_components.ladbrador.const import DOMAIN  # noqa: E402

GRID = "sensor.grid_power"
SOC = "sensor.car_soc"
CAR_LIMIT = "number.car_charge_limit"
STATUS = "sensor.eh1_status"
POWER = "sensor.eh1_power"
LIMIT = "sensor.eh1_dynamic_charger_limit"
MAX_LIMIT = "sensor.eh1_max_charger_limit"
SWITCH = "switch.eh1_smart_charging"

# 12:00 in Oslo
NOON = "2026-11-28 11:00:00+00:00"


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    yield


class Rig:
    """A fake Easee charger, a grid meter and a Ladbrador entry."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.limits: list[int] = []  # every dynamic limit the controller sent
        self.fail = False  # make the charger refuse commands
        self.t = 0.0  # the controller's clock, see use_clock
        self.entry: MockConfigEntry | None = None
        self.device_id = ""

    @property
    def controller(self):
        return self.entry.runtime_data

    async def add_charger(self, status: str, limit: int = 32, max_limit: int = 32) -> None:
        hass = self.hass
        await hass.config.async_set_time_zone("Europe/Oslo")
        easee = MockConfigEntry(domain="easee")
        easee.add_to_hass(hass)
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=easee.entry_id, identifiers={("easee", "EH1")}
        )
        self.device_id = device.id
        registry = er.async_get(hass)
        for entity_id, suffix in (
            (STATUS, "status"),
            (POWER, "power"),
            (LIMIT, "dynamic_charger_limit"),
            (MAX_LIMIT, "max_charger_limit"),
            (SWITCH, "smart_charging"),
        ):
            domain, object_id = entity_id.split(".")
            registry.async_get_or_create(
                domain, "easee", f"EH1_{suffix}", device_id=device.id,
                config_entry=easee, suggested_object_id=object_id,
            )
        hass.states.async_set(STATUS, status)
        hass.states.async_set(POWER, "0", {"unit_of_measurement": "kW"})
        hass.states.async_set(LIMIT, str(limit), {"unit_of_measurement": "A"})
        hass.states.async_set(MAX_LIMIT, str(max_limit), {"unit_of_measurement": "A"})
        hass.states.async_set(SWITCH, "off")
        hass.states.async_set(GRID, "2000", {"unit_of_measurement": "W"})
        hass.states.async_set(SOC, "50", {"unit_of_measurement": "%"})
        hass.states.async_set(CAR_LIMIT, "80", {"unit_of_measurement": "%"})

        async def set_limit(call):
            self.limits.append(call.data["current"])
            if self.fail:
                raise HomeAssistantError("Easee cloud is down")
            hass.states.async_set(LIMIT, str(call.data["current"]), {"unit_of_measurement": "A"})

        async def command(call):
            pass

        async def switch_on(call):
            hass.states.async_set(SWITCH, "on")

        async def switch_off(call):
            hass.states.async_set(SWITCH, "off")

        hass.services.async_register("easee", "set_charger_dynamic_limit", set_limit)
        hass.services.async_register("easee", "action_command", command)
        hass.services.async_register("switch", "turn_on", switch_on)
        hass.services.async_register("switch", "turn_off", switch_off)

    async def add_ladbrador(self, **settings) -> None:
        data = {
            "charger_device": self.device_id,
            "grid_power_sensor": GRID,
            "price_regime": "spot",
            "price_source": "none",
            "soc_sensor": SOC,
            "charge_limit_entity": CAR_LIMIT,
            **settings,
        }
        data = {k: v for k, v in data.items() if v is not None}
        self.entry = MockConfigEntry(domain=DOMAIN, title="Car", data=data)
        self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.settle()
        self.use_clock()

    def use_clock(self) -> None:
        """Give the controller a clock the test moves by hand. It starts
        later than anything the controller did during setup."""
        self.t = max(self.t, time.monotonic() + 1000)
        self.controller._mono = lambda: self.t

    async def settle(self) -> None:
        await self.hass.async_block_till_done()

    async def set_status(self, status: str) -> None:
        self.hass.states.async_set(STATUS, status)
        await self.control()

    async def control(self, seconds: float = 10) -> None:
        """Let time pass and run one control round."""
        await self.settle()
        self.t += seconds
        await self.controller._control()
        await self.settle()


@pytest.fixture
async def rig(hass: HomeAssistant):
    rig = Rig(hass)
    yield rig
    if rig.entry is not None:
        await hass.config_entries.async_unload(rig.entry.entry_id)
        await hass.async_block_till_done()


# ------------------------------------------------- 1. unknown charger status


async def test_unknown_status_at_start_leaves_the_charger_alone(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("unavailable", limit=10)
    await rig.add_ladbrador()
    await rig.control()
    assert rig.limits == []

    # A definite "unplugged" hands the charger back at full current.
    await rig.set_status("disconnected")
    assert rig.limits == [32]


async def test_cloud_dropout_keeps_the_session_and_the_pause(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("charging")
    await rig.add_ladbrador()
    await rig.controller.async_set_mode("pause")
    assert rig.limits == [0]

    await rig.set_status("unavailable")
    await rig.control()
    assert rig.limits == [0]  # no release to full current
    assert rig.controller.mode == "pause"
    assert rig.controller.status == "paused"

    await rig.set_status("offline")
    assert rig.limits == [0]


# ------------------------------------------------------------ 2. stale meter


async def test_stale_meter_drops_to_minimum_and_pauses_when_budget_is_spent(rig, freezer):
    freezer.move_to("2026-11-28 11:10:00+00:00")
    await rig.add_charger("charging")
    await rig.add_ladbrador()
    await rig.control()
    assert rig.limits == []  # plenty of budget: stays at 32 A
    assert rig.controller.status == "charging"

    # The meter goes silent for four minutes.
    freezer.tick(timedelta(minutes=4))
    await rig.control()
    assert rig.limits == [6]  # lowered at once, no 60 s wait
    assert rig.controller.status == "stale_meter"

    # The running estimate says the hour is used up: pause.
    rig.controller.period_limit_kwh = 0.1
    await rig.control()
    assert rig.limits == [6, 0]


# ------------------------------------------------- 3. no battery level sensor


async def test_each_plug_in_starts_a_new_count_without_a_battery_sensor(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("disconnected")
    await rig.add_ladbrador(
        soc_sensor=None, fallback_kwh=20, price_regime="norgespris",
        grid_fee_day=0.231, grid_fee_night=0.116,
    )
    rig.controller._kwh_since_soc = 20.0  # delivered in the previous session

    await rig.set_status("awaiting_start")
    assert rig.controller.energy_needed_kwh == 20
    assert rig.controller.status == "waiting"  # for the night

    # The estimate is delivered, but the car has not stopped: more is planned.
    rig.controller._kwh_since_soc = 20.0
    rig.controller.replan()
    await rig.control()
    assert rig.controller.status == "waiting"
    assert rig.controller.energy_needed_kwh > 0

    # The car stops by itself: done, with current kept for the cabin.
    await rig.set_status("completed")
    assert rig.controller.status == "done"
    assert rig.controller.energy_needed_kwh == 0


# ------------------------------------------- 4. Norgespris with source "none"


async def test_norgespris_with_no_price_source_waits_for_the_night(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("awaiting_start")
    await rig.add_ladbrador(
        price_regime="norgespris", price_source="none", fixed_price=0.40,
        grid_fee_day=0.231, grid_fee_night=0.116,
    )
    await rig.control()
    c = rig.controller
    assert c.status == "waiting"
    assert rig.limits == [0]
    assert dt_util.as_local(c.plan.start).hour == 22
    assert c.plan.cost == pytest.approx(c.plan.energy_planned_kwh * 0.516)


# -------------------------------------------------- 7. failed charger commands


async def test_failed_commands_are_retried_with_growing_waits(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("charging")
    await rig.add_ladbrador()
    rig.fail = True
    await rig.controller.async_set_mode("pause")
    assert rig.limits == [0]
    assert rig.controller.status == "error"
    assert "cloud is down" in rig.controller.last_error

    # Lowering is retried every 30 s, not every round.
    await rig.control(10)
    await rig.control(10)
    assert rig.limits == [0]
    await rig.control(10)
    assert rig.limits == [0, 0]

    rig.fail = False
    await rig.control(30)
    assert rig.limits == [0, 0, 0]
    assert rig.controller.status == "paused"
    assert rig.controller.last_error is None


async def test_raising_waits_longer_after_each_failure(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("charging", limit=6)
    await rig.add_ladbrador()
    assert rig.limits == [19]  # raised in halves at setup: 6 -> 19 A
    rig.limits.clear()
    rig.fail = True
    await rig.control()  # next half, 19 -> 26 A; the charger refuses
    assert rig.limits == [26]
    await rig.control(20)
    assert rig.limits == [26]  # 30 s not over
    await rig.control(10)
    assert rig.limits == [26, 26]  # second try; next wait is 60 s
    await rig.control(50)
    assert rig.limits == [26, 26]
    await rig.control(10)
    assert rig.limits == [26, 26, 26]


# ------------------------------------------------------- 8. settings changed


async def test_changing_settings_keeps_the_limit_and_the_mode(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("charging")
    await rig.add_ladbrador()
    await rig.controller.async_set_mode("pause")
    assert rig.limits == [0]
    old = rig.controller

    rig.hass.config_entries.async_update_entry(
        rig.entry, options={**rig.entry.data, "margin": 0.9}
    )
    await rig.settle()
    rig.use_clock()
    await rig.control()
    assert rig.controller is not old
    assert rig.controller.reg.margin == 0.9
    assert rig.limits == [0]  # never released to 32 A
    assert rig.controller.mode == "pause"
    assert rig.hass.states.get(SWITCH).state == "on"


async def test_removing_hands_the_charger_back(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("charging")
    await rig.add_ladbrador()
    await rig.controller.async_set_mode("pause")
    await rig.hass.config_entries.async_unload(rig.entry.entry_id)
    await rig.settle()
    rig.entry = None
    assert rig.limits == [0, 32]
    assert rig.hass.states.get(SWITCH).state == "off"


# ------------------------------------------------------ 9. fetching prices


async def test_tomorrows_prices_are_asked_for_a_few_minutes_past_13(rig, freezer):
    asked: list[str] = []
    published = {"2026-11-28"}

    async def get_prices(call):
        date = str(call.data["date"])
        asked.append(date)
        if date not in published:
            raise HomeAssistantError("no data")
        start = dt_util.parse_datetime(f"{date}T00:00:00+01:00")
        return {
            "NO4": [
                {
                    "start": (start + timedelta(minutes=15 * i)).isoformat(),
                    "end": (start + timedelta(minutes=15 * (i + 1))).isoformat(),
                    "price": 400.0,
                }
                for i in range(96)
            ]
        }

    rig.hass.services.async_register(
        "nordpool", "get_prices_for_date", get_prices, supports_response=SupportsResponse.ONLY
    )
    freezer.move_to("2026-11-28 11:58:00+00:00")  # 12:58 in Oslo
    await rig.add_charger("disconnected")
    await rig.add_ladbrador(price_source="nordpool", nordpool_entry="np", nordpool_area="NO4")
    c = rig.controller
    assert asked == ["2026-11-28"]
    assert len(c.prices) == 96 and c.prices[0].price == pytest.approx(0.4)

    async def at(local_time: str) -> None:
        freezer.move_to(f"2026-11-28 {local_time}+01:00")
        await c.async_refresh_prices()

    await at("13:00:05")  # on the hour: not yet
    assert asked == ["2026-11-28"]
    await at("13:05:30")  # first try for tomorrow; today is not fetched again
    assert asked == ["2026-11-28", "2026-11-29"]
    await at("13:15:05")  # not published yet: try again each quarter
    assert asked[-2:] == ["2026-11-29", "2026-11-29"]
    published.add("2026-11-29")
    await at("13:30:05")
    assert len(c.prices) == 192
    await at("13:45:05")  # both days known: nothing more to fetch
    assert len(asked) == 4


# ------------------------------------------------ 10. the charger's maximum


async def test_current_is_capped_at_the_chargers_own_maximum(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("charging", limit=16, max_limit=16)
    await rig.add_ladbrador(max_amps=32)
    await rig.control()
    await rig.control(70)  # past the resend wait
    assert rig.controller.desired == 16
    assert rig.limits == []  # no endless resending of 32 A
    assert rig.controller.status == "charging"


# ------------------------------------------------------------- setup flow


async def test_setup_flow_refuses_fixed_price_with_tibber(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("disconnected")
    flow = rig.hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": "user"})
    result = await flow.async_configure(
        result["flow_id"], {"name": "Car", "charger_device": rig.device_id}
    )
    assert result["step_id"] == "meter"

    result = await flow.async_configure(
        result["flow_id"],
        {"grid_power_sensor": GRID, "price_regime": "fixed", "price_source": "tibber"},
    )
    assert result["errors"] == {"base": "fixed_needs_nordpool"}

    result = await flow.async_configure(
        result["flow_id"],
        {"grid_power_sensor": GRID, "price_regime": "norgespris", "price_source": "none"},
    )
    assert result["step_id"] == "prices"
    assert [str(k) for k in result["data_schema"].schema] == [
        "fixed_price", "grid_fee_day", "grid_fee_night", "tie_band", "reserve_minutes",
    ]
    result = await flow.async_configure(
        result["flow_id"], {"fixed_price": 0.4, "grid_fee_day": 0.231, "grid_fee_night": 0.116}
    )
    assert result["step_id"] == "car"
    result = await flow.async_configure(
        result["flow_id"], {"battery_kwh": 77, "efficiency": 0.9, "fallback_kwh": 20}
    )
    assert result["step_id"] == "electrical"
    result = await flow.async_configure(
        result["flow_id"],
        {"phases": "1", "volts": 230, "min_amps": 6, "max_amps": 32,
         "period_minutes": "60", "margin": 0.95},
    )
    assert result["type"] == "create_entry"
    assert result["data"]["price_regime"] == "norgespris"
    assert result["data"]["min_amps"] == 6 and "soc_sensor" not in result["data"]
    # The tie-break settings take their defaults when left as they are
    assert result["data"]["tie_band"] == 0.05 and result["data"]["reserve_minutes"] == 60
    rig.entry = result["result"]
    await rig.settle()


# ------------------------------------------- found in the first live session


async def test_the_plan_shows_only_in_smart_mode(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("awaiting_start")
    await rig.add_ladbrador(
        price_regime="norgespris", grid_fee_day=0.231, grid_fee_night=0.116
    )
    c = rig.controller
    assert c.plan.slots and c.plan.cost is not None

    for mode in ("pause", "now", "off"):
        await c.async_set_mode(mode)
        assert c.plan.slots == [], mode
        assert c.plan.next_start(dt_util.now()) is None and c.plan.cost is None

    await c.async_set_mode("smart")
    assert dt_util.as_local(c.plan.start).hour == 22


async def test_pause_remembers_the_mode_to_resume(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("charging")
    await rig.add_ladbrador()
    c = rig.controller
    select = "select.car_mode"
    assert rig.hass.states.get(select).attributes["mode_before_pause"] == "smart"

    await c.async_set_mode("now")
    await c.async_set_mode("pause")
    await c.async_set_mode("pause")  # pressing Pause twice changes nothing
    await rig.settle()
    assert rig.hass.states.get(select).state == "pause"
    assert rig.hass.states.get(select).attributes["mode_before_pause"] == "now"

    # Unplugging ends the session: back to Smart, nothing to resume.
    await rig.set_status("disconnected")
    assert c.mode == "smart" and c.mode_before_pause == "smart"


async def test_energy_needed_follows_the_charging(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("charging")
    await rig.add_ladbrador()
    c = rig.controller
    await rig.control()
    before = c.energy_needed_kwh  # (80 - 50) % of 77 kWh / 0.9
    assert before == pytest.approx(25.67, abs=0.01)

    # Six minutes at 7 kW: 0.7 kWh delivered, no new battery reading.
    rig.hass.states.async_set(POWER, "7.0", {"unit_of_measurement": "kW"})
    await rig.control()
    freezer.tick(timedelta(minutes=6))
    await rig.control()
    assert c.energy_needed_kwh == pytest.approx(before - 0.7, abs=0.02)


async def test_status_is_limited_while_the_set_current_is_below_maximum(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("charging", limit=20)
    await rig.add_ladbrador()
    c = rig.controller
    # Raised in halves at setup, 20 -> 26 A; the budget allows 32 A.
    assert rig.limits == [26] and c.desired == 32
    assert c.status == "limited"
    # Next half step, 26 -> 29 A. The last 3 A are under the 4 A step and
    # wait longer; the status stays "limited" without flicker meanwhile.
    await rig.control()
    assert c.setpoint == 29 and c.status == "limited"
    await rig.control(250)
    assert c.setpoint == 29 and c.desired == 32 and c.status == "limited"
    await rig.control(60)
    assert c.setpoint == 32 and c.status == "charging"


async def test_status_lists_the_ranked_prices_per_hour(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("awaiting_start")
    await rig.add_ladbrador(
        price_regime="norgespris", grid_fee_day=0.231, grid_fee_night=0.116
    )
    await rig.settle()
    attrs = rig.hass.states.get("sensor.car_status").attributes
    prices = attrs["prices"]
    # Today and tomorrow, one price per hour, from midnight today
    assert len(prices) == 48
    assert prices[0]["start"].startswith("2026-11-28T00:00:00+01:00")
    by_hour = {p["start"][11:13]: p["price"] for p in prices[:24]}
    assert by_hour["12"] == pytest.approx(0.631) and by_hour["23"] == pytest.approx(0.516)
    # The plan blocks fall on the cheap night hours
    assert attrs["plan"][0]["start"].startswith("2026-11-28T22:00")


# ------------------------------------------------- found in the first night


async def test_restart_after_a_budget_pause_starts_at_half(rig, freezer):
    freezer.move_to("2026-11-28 11:10:00+00:00")
    await rig.add_charger("charging")
    await rig.add_ladbrador()
    c = rig.controller
    c.period_limit_kwh = 0.1  # budget spent: pause
    await rig.control(70)
    assert rig.limits == [0] and c.status == "peak_pause"

    c.period_limit_kwh = 10.0  # room again
    await rig.control(100)
    assert rig.limits == [0]  # waits the usual 200 s before raising
    await rig.control(110)
    assert rig.limits == [0, 16]  # half of the 32 A allowed, not 32
    await rig.control(210)
    assert rig.limits == [0, 16, 24]  # then on in halves


async def test_a_paused_plan_restarts_at_full_current(rig, freezer):
    # Pause by the user, not by the budget: resuming is not cautious.
    freezer.move_to(NOON)
    await rig.add_charger("charging")
    await rig.add_ladbrador()
    await rig.controller.async_set_mode("pause")
    await rig.controller.async_set_mode("now")
    assert rig.limits == [0, 32]


async def test_full_car_raises_the_limit_only_now_and_then(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("completed", limit=16)
    await rig.add_ladbrador()
    c = rig.controller
    assert c.status == "done"
    rig.limits.clear()
    await rig.control()
    assert len(rig.limits) == 1  # one raise toward the 32 A allowed
    await rig.control(300)
    await rig.control(300)
    assert len(rig.limits) == 1  # no more within 15 minutes
    await rig.control(300)
    assert len(rig.limits) == 2  # the next step after 15 minutes
    assert rig.limits[1] > rig.limits[0]


async def test_full_car_still_lowers_at_once_for_the_limit(rig, freezer):
    freezer.move_to("2026-11-28 11:50:00+00:00")
    await rig.add_charger("completed", limit=32)
    await rig.add_ladbrador()
    rig.controller.period_limit_kwh = 1.0  # the hour is nearly used up
    await rig.control()
    assert rig.limits and rig.limits[-1] < 32


async def test_a_lagging_battery_reading_does_not_raise_the_need(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("charging")
    await rig.add_ladbrador()
    c = rig.controller
    c._kwh_since_soc = 3.5
    c.replan()
    before = c.energy_needed_kwh  # 25.67 - 3.5
    assert before == pytest.approx(22.17, abs=0.01)
    # The car reports only +1 % after 3.5 kWh
    rig.hass.states.async_set(SOC, "51", {"unit_of_measurement": "%"})
    await rig.settle()
    assert c.energy_needed_kwh == pytest.approx(before, abs=0.01)
    # A real catch-up reading lowers it as usual
    rig.hass.states.async_set(SOC, "55", {"unit_of_measurement": "%"})
    await rig.settle()
    assert c.energy_needed_kwh == pytest.approx(25 * 0.77 / 0.9, abs=0.01)


async def test_a_lagging_battery_reading_is_caught_during_a_short_pause(rig, freezer):
    # 1 Dec 2026: the reading came while a budget pause held the charger.
    freezer.move_to(NOON)
    await rig.add_charger("charging")
    await rig.add_ladbrador()
    rig.use_clock()
    c = rig.controller
    await rig.control()
    c._kwh_since_soc = 3.5
    c.replan()
    before = c.energy_needed_kwh
    await rig.set_status("awaiting_start")
    rig.hass.states.async_set(SOC, "51", {"unit_of_measurement": "%"})
    await rig.settle()
    assert c.energy_needed_kwh == pytest.approx(before, abs=0.02)
    # Long after charging, a reading that raises the need is believed.
    rig.t += 901
    rig.hass.states.async_set(SOC, "50.5", {"unit_of_measurement": "%"})
    await rig.settle()
    assert c.energy_needed_kwh == pytest.approx(29.5 * 0.77 / 0.9, abs=0.02)


def _grid(rig, watts):
    rig.hass.states.async_set(GRID, str(watts), {"unit_of_measurement": "W"})


def _power(rig, kw):
    rig.hass.states.async_set(POWER, str(kw), {"unit_of_measurement": "kW"})


async def test_readings_out_of_step_after_lowering_do_not_pause(rig, freezer):
    # 1 Dec 2026 01:00: the charger reported its lower power before the
    # meter did, the house seemed to use 9 kW, and charging was paused.
    freezer.move_to(NOON)
    await rig.add_charger("charging", limit=29)
    await rig.add_ladbrador(price_regime="norgespris")
    rig.use_clock()
    c = rig.controller
    c.mode = "now"
    c.setpoint = 29
    _power(rig, 6.4)
    _grid(rig, 8400)
    await rig.control(300)
    _grid(rig, 12000)  # a heater: the house uses 5.6 kW
    for _ in range(10):  # wait out the hold after any raise
        await rig.control()
        if rig.limits and c.setpoint < 29:
            break
    lowered = c.setpoint
    assert 6 < lowered < 29
    house = c.house_w
    _power(rig, lowered * 0.22)  # the charger is ahead, the meter still shows 12 kW
    await rig.control(5)
    assert c.house_w == house
    assert c.setpoint == lowered
    # Both agree again: the live reading counts.
    _grid(rig, 3000 + lowered * 220)
    await rig.control(60)
    assert c.house_w == pytest.approx(3000, abs=50)


async def test_a_flapping_charger_reading_cannot_freeze_the_house_load(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("awaiting_start")
    await rig.add_ladbrador()
    rig.use_clock()
    c = rig.controller
    await rig.control()
    c.house_w = 1.0
    live = False
    for i in range(10):
        _power(rig, 3 if i % 2 else 0)
        await rig.control(10)
        live = live or c.house_w != 1.0
    assert live


async def test_battery_reading_raises_the_need_when_not_charging(rig, freezer):
    # Cabin heating from the battery while waiting: the need goes up.
    freezer.move_to(NOON)
    await rig.add_charger("awaiting_start")
    await rig.add_ladbrador()
    c = rig.controller
    rig.hass.states.async_set(SOC, "45", {"unit_of_measurement": "%"})
    await rig.settle()
    assert c.energy_needed_kwh == pytest.approx(35 * 0.77 / 0.9, abs=0.01)


async def test_tie_break_settings_reach_the_planner(rig, freezer, monkeypatch):
    from custom_components.ladbrador import controller as ctl

    seen = {}
    real = ctl.make_plan

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(ctl, "make_plan", spy)
    freezer.move_to(NOON)
    await rig.add_charger("awaiting_start")
    await rig.add_ladbrador(price_regime="norgespris", tie_band=0.02, reserve_minutes=30)
    rig.controller.replan()
    assert seen["tie_band"] == 0.02
    assert seen["reserve"] == timedelta(minutes=30)


async def test_tie_break_settings_default_for_older_entries(rig, freezer, monkeypatch):
    # Entries set up before these settings existed have neither key.
    from custom_components.ladbrador import controller as ctl

    seen = {}
    real = ctl.make_plan
    monkeypatch.setattr(ctl, "make_plan", lambda *a, **k: (seen.update(k), real(*a, **k))[1])
    freezer.move_to(NOON)
    await rig.add_charger("awaiting_start")
    await rig.add_ladbrador(price_regime="norgespris")
    assert "tie_band" not in rig.entry.data
    rig.controller.replan()
    assert seen["tie_band"] == 0.05 and seen["reserve"] == timedelta(minutes=60)


async def test_energy_per_percent_is_learned_and_stored(rig, freezer, hass_storage):
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    freezer.move_to(NOON)
    await rig.add_charger("charging")
    await rig.add_ladbrador()
    c = rig.controller
    assert c.kwh_per_percent == pytest.approx(77 / 0.9 / 100)
    await rig.control()
    _power(rig, 7.0)
    await rig.control()
    # Two sessions, each 0.76 kWh from the grid per battery percent.
    for _session in range(2):
        for soc in range(51, 63):
            freezer.tick(timedelta(seconds=391))
            await rig.control()
            rig.hass.states.async_set(SOC, str(soc), {"unit_of_measurement": "%"})
            await rig.settle()
        await rig.set_status("disconnected")
        rig.hass.states.async_set(SOC, "50", {"unit_of_measurement": "%"})
        await rig.settle()
        await rig.set_status("charging")
    assert len(c.energy_per_percent.samples) == 2
    assert c.kwh_per_percent == pytest.approx(0.76, abs=0.005)
    assert c.energy_needed_kwh == pytest.approx(30 * c.kwh_per_percent, abs=0.01)

    freezer.tick(timedelta(seconds=11))
    async_fire_time_changed(rig.hass)
    await rig.settle()
    stored = hass_storage[f"ladbrador.{rig.entry.entry_id}.energy_per_percent"]["data"]
    assert stored["soc_sensor"] == SOC and len(stored["samples"]) == 2


async def test_learning_can_be_turned_off(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("charging")
    await rig.add_ladbrador(learn_energy=False)
    c = rig.controller
    c.energy_per_percent.samples = [0.76, 0.76]
    assert c.kwh_per_percent == pytest.approx(77 / 0.9 / 100)


async def test_heating_the_cabin_after_charging_is_not_refused(rig, freezer):
    # 7 Dec 2026: the car was full at 80 %. Pre-heating made Easee report
    # charging again, and Ladbrador set 0 A as the target was reached.
    freezer.move_to("2026-11-28 08:10:00+00:00")
    await rig.add_charger("completed", limit=32)
    await rig.add_ladbrador()
    c = rig.controller
    rig.hass.states.async_set(SOC, "80", {"unit_of_measurement": "%"})
    await rig.control()
    assert c.status == "done"
    rig.limits.clear()

    await rig.set_status("charging")  # the car heats the cabin
    await rig.control()
    assert 0 not in rig.limits
    assert c.status == "done"

    # The battery reading falls while the car is plugged in: still not refused.
    rig.hass.states.async_set(SOC, "78", {"unit_of_measurement": "%"})
    await rig.settle()
    await rig.control()
    assert 0 not in rig.limits

    # A new session plans again.
    await rig.set_status("disconnected")
    await rig.set_status("awaiting_start")
    assert c._car_stopped_at is None


async def test_only_the_car_ends_the_charging(rig, freezer):
    # 12 Dec 2026: a cold battery took 0.92 kWh per percent, not the 0.76
    # learned. The count reached zero at 78 % and Ladbrador set 0 A.
    freezer.move_to("2026-11-28 00:30:00+00:00")  # 01:30 in Oslo, night fee
    await rig.add_charger("charging")
    await rig.add_ladbrador(price_regime="norgespris", grid_fee_day=0.231, grid_fee_night=0.116)
    c = rig.controller
    await rig.control()
    rig.limits.clear()

    # More energy delivered than the estimate, and the battery still at 50 %.
    c._kwh_since_soc = 40.0
    c.replan()
    await rig.control()
    assert c.energy_needed_kwh == pytest.approx(c.kwh_per_percent)
    assert c.plan.active(dt_util.now())
    assert 0 not in rig.limits

    # The battery reaches the charge limit, but the car still charges.
    rig.hass.states.async_set(SOC, "80", {"unit_of_measurement": "%"})
    await rig.settle()
    await rig.control()
    assert 0 not in rig.limits
    assert c.status != "done"

    # The car stops: now it is done.
    await rig.set_status("completed")
    assert c.status == "done"
    assert c.energy_needed_kwh == 0
    assert 0 not in rig.limits


async def test_the_charge_limit_of_the_car_sets_the_energy_to_plan_for(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("awaiting_start")
    await rig.add_ladbrador()
    c = rig.controller
    per_percent = c.kwh_per_percent
    assert c.energy_needed_kwh == pytest.approx(30 * per_percent)

    # A new limit in the car: the plan follows.
    rig.hass.states.async_set(CAR_LIMIT, "70", {"unit_of_measurement": "%"})
    await rig.settle()
    assert c.energy_needed_kwh == pytest.approx(20 * per_percent)
    assert c.plan.energy_planned_kwh == pytest.approx(20 * per_percent, abs=0.01)

    # The car does not answer: the last limit stays.
    rig.hass.states.async_set(CAR_LIMIT, "unavailable")
    await rig.settle()
    assert c.energy_needed_kwh == pytest.approx(20 * per_percent)


async def test_without_a_charge_limit_the_plan_is_for_a_full_battery(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("awaiting_start")
    await rig.add_ladbrador(charge_limit_entity=None)
    c = rig.controller
    assert c.energy_needed_kwh == pytest.approx(50 * c.kwh_per_percent)


async def test_the_old_target_entity_is_removed(rig, freezer):
    freezer.move_to(NOON)
    await rig.add_charger("disconnected")
    entry = MockConfigEntry(
        domain=DOMAIN, title="Car",
        data={"charger_device": rig.device_id, "grid_power_sensor": GRID,
              "price_regime": "spot", "price_source": "none"},
    )
    entry.add_to_hass(rig.hass)
    registry = er.async_get(rig.hass)
    old = registry.async_get_or_create(
        "number", DOMAIN, f"{entry.entry_id}_target_soc", config_entry=entry
    )
    assert await rig.hass.config_entries.async_setup(entry.entry_id)
    await rig.settle()
    assert registry.async_get(old.entity_id) is None
    assert registry.async_get_entity_id("number", DOMAIN, f"{entry.entry_id}_period_limit")
