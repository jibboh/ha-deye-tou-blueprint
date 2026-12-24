"""Runs energia_casa.yaml inside a real Home Assistant core with fake devices."""
import asyncio
import logging
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import time_machine
from homeassistant import bootstrap, config_entries, loader
from homeassistant.core import CoreState, HomeAssistant, SupportsResponse
from homeassistant.setup import async_setup_component

ROOT = Path(__file__).parent.parent
TZ = ZoneInfo("Europe/Madrid")
SOURCES = ["energia_casa.yaml", "energia_casa_auto.yaml"]
FORECAST_POWER = "sensor.forecast_power"
AUTO_INPUTS = {
    "pv_sensor": "sensor.pv_total",
    "forecast_power_sensors": [FORECAST_POWER],
    "charge_sensor": "sensor.charged_total",
    "discharge_sensor": "sensor.discharged_total",
}

# Just after a 10-minute mark, so the periodic run never fires in the middle of a test.
WEDNESDAY = datetime(2026, 12, 23, 9, 1, tzinfo=TZ)
SATURDAY = datetime(2026, 12, 19, 9, 1, tzinfo=TZ)

CLIMATES = ["climate.heat_pump", "climate.air_con"]
SWITCHES = ["switch.ev", "switch.pool", "switch.towel"]


class House:
    def __init__(self, hass, now):
        self.hass = hass
        self.now = now
        self.calls = []
        self.demand_am = [2.0] * 16  # kWh 10-14h, one value per past day, newest last
        self.demand_pm = [4.0] * 16  # kWh 18-22h
        self.solar = {}  # hour of today -> Wh
        self.forecast = [{"condition": "cloudy", "precipitation": 0}] * 24
        self.failing = set()
        self.extra_statistics = {}  # statistic id -> rows, for the self-adjusting version
        self.past_holidays = []  # "YYYY-MM-DD"

    def set(self, entity_id, state, attributes=None):
        self.hass.states.async_set(entity_id, str(state), attributes or {})

    def statistics(self):
        rows = []
        today = self.now.replace(hour=0, minute=0, second=0, microsecond=0)
        for days_ago in range(16, 0, -1):
            day = today - timedelta(days=days_ago)
            for hour, values in ((12, self.demand_am), (20, self.demand_pm)):
                if days_ago <= len(values):
                    start = day.replace(hour=hour)
                    rows.append({"start": start.isoformat(), "change": values[-days_ago]})
        return rows

    def register_services(self):
        def record(domain, service, handler=None, response=False):
            async def call(service_call):
                name = f"{domain}.{service}"
                if name in self.failing:
                    raise RuntimeError(f"{name} failed on purpose")
                self.calls.append((name, dict(service_call.data)))
                return handler(service_call.data) if handler else None

            self.hass.services.async_register(
                domain, service, call,
                supports_response=SupportsResponse.ONLY if response else SupportsResponse.NONE,
            )

        def turn(state):
            def handler(data):
                ids = data["entity_id"]
                for entity_id in [ids] if isinstance(ids, str) else ids:
                    self.set(entity_id, state)
            return handler

        record("recorder", "get_statistics", response=True,
               handler=lambda d: {"statistics": {
                   "sensor.load_total": self.statistics(), **self.extra_statistics}})
        record("calendar", "get_events", response=True,
               handler=lambda d: {"calendar.holidays": {"events": [{"start": h} for h in self.past_holidays]}})
        record("weather", "get_forecasts", response=True,
               handler=lambda d: {"weather.home": {"forecast": self.forecast}})
        record("forecast_solar", "get_forecast", response=True,
               handler=lambda d: {"wh_period": {
                   self.now.replace(hour=h, minute=0).isoformat(): wh for h, wh in self.solar.items()}})
        record("switch", "turn_off", turn("off"))
        record("switch", "turn_on", turn("on"))
        record("climate", "turn_off", turn("off"))
        record("time", "set_value")
        record("number", "set_value")
        record("select", "select_option")
        record("telegram_bot", "send_message")

    def called(self, name):
        return [data for called, data in self.calls if called == name]

    async def settle(self, seconds=0):
        if seconds:
            await asyncio.sleep(seconds)
        await self.hass.async_block_till_done()

    async def run(self):
        """One scheduled recalculation (the blueprint waits 5 s before writing)."""
        self.calls.clear()
        await self.hass.services.async_call(
            "automation", "trigger", {"entity_id": "automation.energy"}, blocking=True)
        await self.settle()

    def programs(self):
        """{program number: (time, soc, charging)} as written to the inverter."""
        times, socs, modes = {}, {}, {}
        for name, data in self.calls:
            entity_id = data.get("entity_id")
            entity_id = entity_id[0] if isinstance(entity_id, list) else entity_id
            if not entity_id or "_program_" not in entity_id:
                continue
            number = int(entity_id.split("_program_")[1].split("_")[0])
            if name == "time.set_value":
                times[number] = str(data["time"])[:5]
            elif name == "number.set_value" and entity_id.endswith("_soc"):
                socs[number] = int(float(data["value"]))
            elif name == "select.select_option":
                modes[number] = data["option"]
        return {n: (times[n], socs[n], modes[n]) for n in sorted(times)}


@pytest.fixture
def source():
    return SOURCES[0]


@pytest.fixture
async def make_house(tmp_path, caplog, source):
    started = []

    async def build(now=WEDNESDAY, source=source, **inputs):
        blueprint = f"test/{source}"
        traveller = time_machine.travel(now, tick=True)
        traveller.start()
        target = tmp_path / "blueprints" / "automation" / blueprint
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / source, target)

        hass = HomeAssistant(str(tmp_path))
        started.append((hass, traveller))
        hass.config.skip_pip = True
        loader.async_setup(hass)
        hass.config_entries = config_entries.ConfigEntries(hass, {})
        await bootstrap.async_load_base_functionality(hass)
        await hass.config.async_set_time_zone("Europe/Madrid")
        hass.set_state(CoreState.running)

        house = House(hass, now)
        house.set("sensor.soc", 40)
        house.set("sensor.capacity", 16.6)
        house.set("sensor.period", "llano")
        house.set("sensor.load_total", 1000)
        house.set("input_number.min_soc", 30)
        house.set("input_number.power", 9200)
        house.set("calendar.holidays", "off")
        house.set("weather.home", "cloudy", {"temperature": 10})
        house.set("binary_sensor.grid", "on")
        house.set("select.inv_time_of_use", "Week")
        for entity_id in CLIMATES:
            house.set(entity_id, "heat")
        house.set("switch.ev", "on")
        house.set("switch.pool", "off")
        house.set("switch.towel", "on")
        house.set("switch.water_pump", "on")

        assert await async_setup_component(hass, "homeassistant", {})
        assert await async_setup_component(hass, "scene", {})
        house.register_services()

        config = {
            "deye_prefix": "inv",
            "energy_period_sensor": "sensor.period",
            "load_sensor": "sensor.load_total",
            "soc_sensor": "sensor.soc",
            "capacity_sensor": "sensor.capacity",
            "power_input": "input_number.power",
            "min_soc_input": "input_number.min_soc",
            "holidays": "calendar.holidays",
            "forecast_entries": ["roof"],
            "weather_entity": "weather.home",
            "grid_sensor": "binary_sensor.grid",
            "offgrid_climates": CLIMATES,
            "offgrid_switches": SWITCHES,
            "notify_entities": ["notify.family"],
            **(AUTO_INPUTS if source == "energia_casa_auto.yaml" else {}),
            **inputs,
        }
        assert await async_setup_component(hass, "automation", {"automation": {
            "id": "energy", "alias": "energy",
            "use_blueprint": {"path": blueprint, "input": config},
        }})
        await hass.async_block_till_done()
        assert hass.states.get("automation.energy").state == "on", caplog.text
        return house

    yield build

    errors = [r.getMessage() for r in caplog.records
              if r.levelno >= logging.ERROR and "on purpose" not in r.getMessage()
              and "on purpose" not in str(r.exc_info)]
    for hass, traveller in started:
        await hass.async_stop(force=True)
        traveller.stop()
    assert not errors, errors
