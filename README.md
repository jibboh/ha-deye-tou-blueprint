# Deye - Optimize TOU (Home Assistant Blueprint)

All-in-one automation blueprint for **Deye** inverters in **Home Assistant** designed for 3-tier electricity tariffs (`Valle`, `Llano`, `Punta`) and solar surplus management.

It calculates the net energy forecast by time period using **Forecast.Solar** and **Recorder** historical statistics, and automatically adjusts the inverter's 6 **Time of Use (TOU)** programs to minimize grid consumption during `Punta` (peak) hours and maximize solar self-consumption.

## Quick Import

Replace `YOUR_USER` and `YOUR_REPO` in the link below with your public GitHub repository details:

> **Recommended repository path:**
> `blueprints/automation/deye/optimizar_tou_integrado.yaml`

## Key Features

* **Single-file design:** No external scripts required for forecasting or restoring the base TOU configuration.
* **`Week` mode enforced:** Verifies and keeps `select.<prefix>_time_of_use` set to `Week`.
* **Dynamic power limit:** Reads contracted power from an `input_number` helper (in **W**).
* **Battery floor protection:** Never sets the target SoC below `input_number.minimo_bateria_casa`.
* **Weekends and holidays (all-day off-peak):** Disables grid charging (`Disabled`) and leaves solar headroom during the `00:00` slot.
* **Zero peak grid priority & mid-peak support:** Disables forced grid charging during `Punta` and allows grid pre-charging during `Llano` when net peak demand exceeds usable battery energy.
* **Optimized inverter writes:** Applies a $\ge 4\%$ SoC *deadband* and only writes to the inverter when a value actually changes.

## Prerequisites

1. **Deye inverter integration** in Home Assistant exposing `time_of_use` and `program_1` through `program_6` (`_time`, `_soc`, `_power`, `_charging`).
2. **Electricity tariff period sensor** reporting exact states: `Valle`, `Llano`, `Punta`.
3. **Helpers (`input_number`):**
   * Contracted power in **W** (e.g., `input_number.potencia_contratada`).
   * Minimum allowed battery SoC in **%** (e.g., `input_number.minimo_bateria_casa`).
4. **Forecast.Solar** configured (up to 3 optional strings).
5. **Recorder** with hourly long-term statistics enabled for the total load consumption sensor.
6. **Holiday calendar** (e.g., `calendar.festius_catalunya`).

## Blueprint Inputs

| Input | Description | Default |
| :--- | :--- | :--- |
| `deye_prefix` | Common prefix for the Deye inverter entities | `traster_inversor_deye` |
| `energy_period_sensor` | Current tariff period sensor (`Valle`/`Llano`/`Punta`) | — |
| `load_consumption_sensor` | Total load consumption sensor with hourly statistics | `sensor.traster_inversor_deye_total_load_consumption` |
| `battery_soc_sensor` | Current battery State of Charge (SoC) sensor | `sensor.traster_inversor_deye_battery_soc` |
| `battery_capacity_sensor` | Entity (in Wh or kWh) or numeric value in Wh | `sensor.traster_inversor_deye_battery_capacity` |
| `potencia_contratada_input` | `input_number` helper for contracted power (W) | — |
| `minimo_bateria_input` | `input_number` helper for minimum battery SoC (%) | — |
| `festivos_calendar` | Holiday calendar entity | — |
| `num_days` | Previous days to analyze for historical load | `3` |
| `forecast_entry_1..3` | Forecast.Solar config entry IDs (optional) | `""` |
| `rendimiento_solar` | Solar forecast multiplier (%) | `75` |
| `factor_riesgo` | Weight between average (`0`) and max (`1`) load | `0.25` |
| `soc_objetivo_todo_valle` | Target SoC at `00:00` on weekends/holidays (%) | `50` |

## Repository Structure

```text
.
├── README.md
└── blueprints/
    └── automation/
        └── deye/
            └── optimizar_tou_integrado.yaml
```

## Manual Installation & Updates

1. Go to **Settings → Automations & Scenes → Blueprints**.
2. Click **Import blueprint** and paste the GitHub file URL.
3. Create an automation from the blueprint and select your entities.
4. To update after making changes on GitHub, open the blueprint's three-dot menu and click **Re-import blueprint**.

## Important Notes

* **Weekends and holidays:** Disabling `charging` in TOU prevents grid charging, but discharging to cover home load is still governed by the inverter's work mode (`Zero Export To CT`) and each program's target `soc`.
* **Inner loop limitation:** If your *Traces* show that the historical list only retains the last evaluated day in `acumulado_f`, consider moving the `recorder.get_statistics` calculation into a helper script.