"""Power cuts and what makes the automation run. Both blueprints."""
import pytest

from conftest import SOURCES


@pytest.fixture(params=SOURCES)
def source(request):
    return request.param


async def cut(house):
    house.set("binary_sensor.grid", "off")
    await house.settle(11)


async def restore(house):
    house.set("binary_sensor.grid", "on")
    await house.settle(11)


def state(house, entity_id):
    return house.hass.states.get(entity_id).state


async def test_power_cut_sheds_only_the_listed_loads(make_house):
    house = await make_house()
    await cut(house)
    assert [state(house, e) for e in ("climate.heat_pump", "climate.air_con")] == ["off", "off"]
    assert [state(house, e) for e in ("switch.ev", "switch.towel")] == ["off", "off"]
    assert state(house, "switch.water_pump") == "on"
    assert "40%" in house.called("telegram_bot.send_message")[0]["message"]
    assert house.programs() == {}


async def test_return_restores_only_what_was_on(make_house):
    house = await make_house(restore_keyboard="Heating:/heating")
    await cut(house)
    house.calls.clear()
    await restore(house)
    assert [state(house, e) for e in SWITCH_IDS] == ["on", "off", "on"]
    assert state(house, "climate.heat_pump") == "off"
    assert house.hass.states.get("scene.deye_offgrid_previ") is None
    assert house.called("telegram_bot.send_message")[0]["inline_keyboard"] == ["Heating:/heating"]


async def test_second_cut_does_not_forget_the_first_snapshot(make_house):
    house = await make_house()
    await cut(house)
    house.set("binary_sensor.grid", "on")  # flickers back for less than 10 s
    await house.settle(1)
    await cut(house)
    await restore(house)
    assert [state(house, e) for e in SWITCH_IDS] == ["on", "off", "on"]


async def test_short_flicker_is_ignored(make_house):
    house = await make_house()
    house.set("binary_sensor.grid", "off")
    await house.settle(3)
    house.set("binary_sensor.grid", "on")
    await house.settle(11)
    assert house.calls == []


async def test_loads_are_restored_even_if_the_last_dip_was_short(make_house):
    house = await make_house()
    await cut(house)
    house.set("binary_sensor.grid", "on")  # back for 1 s, gone again for 1 s
    await house.settle(1)
    house.set("binary_sensor.grid", "off")
    await house.settle(1)
    await restore(house)
    assert [state(house, e) for e in SWITCH_IDS] == ["on", "off", "on"]


async def test_return_is_announced_even_if_there_was_nothing_to_shed(make_house):
    house = await make_house()
    for entity_id in SWITCH_IDS:
        house.set(entity_id, "off")
    await cut(house)
    house.calls.clear()
    await restore(house)
    assert len(house.called("telegram_bot.send_message")) == 1


async def test_a_load_switched_on_during_the_cut_does_not_replace_the_snapshot(make_house):
    house = await make_house()
    await cut(house)
    house.set("switch.pool", "on")  # someone turns it on while running on battery
    house.set("binary_sensor.grid", "on")  # dip back, then a second cut is detected
    await house.settle(1)
    await cut(house)
    assert state(house, "switch.pool") == "off"
    await restore(house)
    assert [state(house, e) for e in SWITCH_IDS] == ["on", "on", "on"]


async def test_weather_attribute_updates_do_not_recalculate(make_house):
    house = await make_house()
    house.set("weather.home", "cloudy", {"temperature": 11})
    await house.settle(6)
    assert house.programs() == {}


async def test_weather_state_change_recalculates(make_house):
    house = await make_house()
    house.set("weather.home", "rainy")
    await house.settle(6)
    assert len(house.programs()) == 6


async def test_tariff_period_change_recalculates(make_house):
    house = await make_house()
    house.set("sensor.period", "punta")
    await house.settle(6)
    assert len(house.programs()) == 6


SWITCH_IDS = ("switch.ev", "switch.pool", "switch.towel")
