"""The six time-of-use programs. Battery 16.6 kWh, minimum 30 %, 0.93 efficiency.

Default history: 2 kWh in the morning peak (12.9 %) and 4 kWh in the evening (25.9 %),
so the night target is 69 % and the 14:00 target 56 %.
"""
import pytest

from conftest import SATURDAY

WINTER_DAY = {
    1: ("00:00", 69, "Grid"),
    2: ("08:00", 100, "Disabled"),
    3: ("10:00", 30, "Disabled"),
    4: ("14:00", 56, "Grid"),
    5: ("18:00", 30, "Disabled"),
    6: ("22:00", 100, "Disabled"),
}


async def test_weekday_plan(make_house):
    house = await make_house()
    await house.run()
    assert house.programs() == WINTER_DAY
    assert "Week" not in [c["option"] for c in house.called("select.select_option")]


async def test_time_of_use_is_enabled_if_off(make_house):
    house = await make_house()
    house.set("select.inv_time_of_use", "Disabled")
    await house.run()
    assert {"entity_id": ["select.inv_time_of_use"], "option": "Week"} in house.called("select.select_option")


async def test_no_grid_charge_at_14_if_battery_already_covers_the_evening(make_house):
    house = await make_house()
    house.set("sensor.soc", 80)
    await house.run()
    assert house.programs()[4] == ("14:00", 100, "Disabled")


async def test_solar_forecast_lowers_the_target(make_house):
    house = await make_house()
    house.solar = {19: 2000}  # only 60 % of it is trusted
    await house.run()
    assert house.programs()[4] == ("14:00", 48, "Grid")
    assert house.programs()[1] == ("00:00", 61, "Grid")


async def test_margin_leans_towards_the_worst_day(make_house):
    house = await make_house()
    house.demand_pm = [2.0] * 15 + [8.0]
    await house.run()
    assert house.programs()[4] == ("14:00", 65, "Grid")


async def test_without_history_it_charges_to_full(make_house):
    house = await make_house()
    house.demand_am, house.demand_pm = [], []
    await house.run()
    assert house.programs()[1][1] == 100
    assert house.programs()[4][1] == 100


@pytest.mark.parametrize("configured, used", [(5, 10), (30, 30), (95, 90)])
async def test_minimum_soc_is_clamped(make_house, configured, used):
    house = await make_house()
    house.set("input_number.min_soc", configured)
    await house.run()
    assert house.programs()[3][1] == used


async def test_weekend_charges_at_night_and_holds(make_house):
    house = await make_house(now=SATURDAY)
    await house.run()
    programs = house.programs()
    assert programs[1] == ("00:00", 70, "Grid")
    assert [programs[n][1:] for n in range(2, 7)] == [(100, "Disabled")] * 5


async def test_holiday_behaves_like_weekend(make_house):
    house = await make_house()
    house.set("calendar.holidays", "on")
    await house.run()
    assert house.programs()[1] == ("00:00", 70, "Grid")


async def test_weekend_never_discharges_a_fuller_battery(make_house):
    house = await make_house(now=SATURDAY)
    house.set("sensor.soc", 85)
    await house.run()
    assert house.programs()[1] == ("00:00", 85, "Grid")


@pytest.mark.parametrize("forecast", [
    [{"condition": "rainy", "precipitation": 1}] * 24,  # 24 mm in 24 h
    [{"condition": "rainy", "precipitation": 9}],  # 9 mm in one hour
    [{"condition": "lightning-rainy", "precipitation": 0}],
])
async def test_storm_raises_the_reserve_and_charges_now(make_house, forecast):
    house = await make_house()
    house.forecast = forecast
    await house.run()
    programs = house.programs()
    assert [programs[n][1:] for n in range(2, 7)] == [(60, "Grid")] * 5


async def test_storm_with_enough_battery_only_raises_the_floor(make_house):
    house = await make_house()
    house.forecast = [{"condition": "pouring", "precipitation": 2}]
    house.set("sensor.soc", 75)
    await house.run()
    assert house.programs()[3] == ("10:00", 60, "Disabled")


async def test_light_rain_is_not_a_storm(make_house):
    house = await make_house()
    house.forecast = [{"condition": "rainy", "precipitation": 0.5}] * 24
    await house.run()
    assert house.programs() == WINTER_DAY


@pytest.mark.parametrize("service", ["weather.get_forecasts", "forecast_solar.get_forecast"])
async def test_a_failing_forecast_does_not_stop_the_plan(make_house, service):
    house = await make_house()
    house.failing.add(service)
    await house.run()
    assert house.programs() == WINTER_DAY


async def test_nothing_is_written_if_the_battery_level_is_unknown(make_house):
    house = await make_house()
    house.set("sensor.soc", "unavailable")
    await house.run()
    assert house.calls == []


def reflect(house, plan):
    """Make the fake inverter report a plan back, as the real one does."""
    for n, (time, soc, charging) in plan.items():
        house.set(f"time.inv_program_{n}_time", f"{time}:00")
        house.set(f"number.inv_program_{n}_power", "9200.0")
        house.set(f"number.inv_program_{n}_soc", soc)
        house.set(f"select.inv_program_{n}_charging", charging)


async def test_nothing_is_rewritten_when_the_inverter_already_matches(make_house):
    house = await make_house()
    reflect(house, WINTER_DAY)
    await house.run()
    assert house.calls and not [n for n, _ in house.calls if n.endswith(("set_value", "select_option"))]


async def test_a_write_the_inverter_dropped_is_sent_again(make_house):
    house = await make_house()
    reflect(house, WINTER_DAY)
    house.set("select.inv_program_4_charging", "Disabled")
    await house.run()
    written = [c for c in house.calls if c[0].endswith(("set_value", "select_option"))]
    assert written == [("select.select_option",
                        {"entity_id": ["select.inv_program_4_charging"], "option": "Grid"})]
