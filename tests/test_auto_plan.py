"""The self-adjusting version: what it learns from history and how it uses it."""
from datetime import timedelta

import pytest

from conftest import FORECAST_POWER, SATURDAY


@pytest.fixture
def source():
    return "energia_casa_auto.yaml"


def history(house, ids_and_values, hours=range(10, 14), days=14):
    today = house.now.replace(hour=0, minute=0, second=0, microsecond=0)
    for entity_id, key, value in ids_and_values:
        house.extra_statistics[entity_id] = [
            {"start": (today - timedelta(days=d)).replace(hour=h).isoformat(), key: value}
            for d in range(days, 0, -1) for h in hours]


async def test_heavy_winter_day_charges_to_full(make_house):
    house = await make_house()
    house.demand_am, house.demand_pm = [12.0] * 16, [12.0] * 16
    await house.run()
    programs = house.programs()
    assert programs[1] == ("00:00", 100, "Grid")
    assert programs[4] == ("14:00", 100, "Grid")
    assert [programs[n][1] for n in (3, 5)] == [30, 30]


async def test_without_history_it_charges_to_full(make_house):
    house = await make_house()
    house.demand_am, house.demand_pm = [], []
    await house.run()
    assert house.programs()[1][1] == 100


async def test_expected_surplus_leaves_room_in_the_battery(make_house):
    house = await make_house()
    house.solar = {h: 5000 for h in range(9, 18)}
    house.set("sensor.soc", 30)
    await house.run()
    programs = house.programs()
    assert programs[1][1] == 30
    assert programs[4] == ("14:00", 100, "Disabled")  # the afternoon sun is enough


async def test_without_surplus_it_does_not_discharge_a_fuller_battery(make_house):
    house = await make_house()
    house.set("sensor.soc", 90)
    await house.run()
    assert house.programs()[1][1] == 90


async def test_an_optimistic_solar_forecast_is_learned(make_house):
    """The forecast has been twice what the roof produced, so only half is trusted."""
    house = await make_house()
    house.solar = {20: 2000}  # same hour as the evening demand: it nets hour by hour
    await house.run()
    trusted_by_default = house.programs()[4][1]
    history(house, [(FORECAST_POWER, "mean", 1000), ("sensor.pv_total", "change", 0.3)])
    await house.run()
    assert house.programs()[4][1] > trusted_by_default


async def test_a_less_efficient_battery_changes_the_charge(make_house):
    house = await make_house()
    await house.run()
    good = house.programs()[4][1]
    history(house, [("sensor.charged_total", "change", 1.0), ("sensor.discharged_total", "change", 0.75)])
    await house.run()
    assert house.programs()[4][1] > good  # more energy must be stored for the same demand


async def test_weekend_uses_the_weekend_ceiling(make_house):
    house = await make_house(now=SATURDAY)
    await house.run()
    programs = house.programs()
    assert programs[1] == ("00:00", 70, "Grid")
    assert [programs[n][1:] for n in range(2, 7)] == [(100, "Disabled")] * 5


async def test_storm_raises_the_reserve(make_house):
    house = await make_house()
    house.forecast = [{"condition": "pouring", "precipitation": 5}]
    await house.run()
    assert [house.programs()[n][1:] for n in range(2, 7)] == [(60, "Grid")] * 5


@pytest.mark.parametrize("service", ["weather.get_forecasts", "forecast_solar.get_forecast", "calendar.get_events"])
async def test_a_failing_service_does_not_stop_the_plan(make_house, service):
    house = await make_house()
    house.failing.add(service)
    await house.run()
    assert len(house.programs()) == 6
