"""Build the training table: one row per New York flood sensor per rainy day, with the depth it measured.

Run: python3 ml/nyc.py
"""
import numpy as np
import pandas as pd

from features import RAW, daily_rain, landcover, terrain, tree, within

START, END = "2020-10-01", "2026-08-31"
REPORT_RADII = (100, 250, 500)
TABLE = RAW / "nyc_table.csv"


def load_days():
    """Rainy days at inland sensors (0.1 in or more on radar), with the deepest rain-caused flood measured."""
    days = pd.read_csv(RAW / "floodnet_days.csv", parse_dates=["date_new_york"]).rename(columns={"date_new_york": "date"})
    days["rain_1h_mm"] = days.max_hourly_radar_rain_in * 25.4
    e = pd.read_csv(RAW / "floodnet_flagged.csv", parse_dates=["flood_start_new_york"])
    e = e[e.rain_class == "rain"]  # keeps floods that drained fast; drops those with no rain on radar
    e["date"] = e.flood_start_new_york.dt.normalize()
    depth = e.groupby(["sensor_id", "date"]).max_depth_inches.max().rename("depth_in").reset_index()
    days = days[["sensor_id", "date", "rain_1h_mm"]].merge(depth, on=["sensor_id", "date"], how="left")
    return days.assign(depth_in=days.depth_in.fillna(0))


def place_features(lat, lon):
    """Features of a place that do not change with the weather."""
    basins = pd.read_csv(RAW / "nyc_basins.csv").dropna()
    near = within(tree(basins.latitude, basins.longitude), lat, lon, 100)
    return pd.concat([terrain(lat, lon), landcover(lat, lon)], axis=1).assign(drains_100m=[len(i) for i in near])


def main():
    days = load_days()
    sensors = pd.read_csv(RAW / "floodnet_sensors.csv")[["sensor_id", "nta", "communityboard", "latitude", "longitude"]]
    sensors = sensors[sensors.sensor_id.isin(days.sensor_id)].dropna().reset_index(drop=True)
    sensors = pd.concat([sensors, place_features(sensors.latitude.values, sensors.longitude.values)], axis=1)

    reports = pd.read_csv(RAW / "nyc_311.csv", parse_dates=["created_date"])
    report_tree, when = tree(reports.latitude, reports.longitude), reports.created_date.values

    rows = []
    for s in sensors.itertuples():
        rain = daily_rain(s.latitude, s.longitude, START, END)
        mine = days[days.sensor_id == s.sensor_id].copy()
        mine["rain_mm"] = mine.date.map(rain)
        mine["rain_prior_7d_mm"] = mine.date.map(rain.rolling(7).sum().shift(1))
        for radius in REPORT_RADII:
            times = np.sort(when[within(report_tree, [s.latitude], [s.longitude], radius)[0]])
            # only complaints made before the day began, so the model never sees the storm's own complaints
            before = np.searchsorted(times, mine.date.values)
            mine[f"reports_{radius}m"] = before - np.searchsorted(times, (mine.date - pd.Timedelta(days=365)).values)
        rows.append(mine)

    table = pd.concat(rows).merge(sensors, on="sensor_id")
    table.to_csv(TABLE, index=False)
    print(f"{len(table):,} sensor-days, {table.sensor_id.nunique()} sensors, {table.communityboard.nunique()} community boards")
    print(f"flooded {(table.depth_in > 0).sum()}, 4 in or more {(table.depth_in >= 4).sum()}, 12 in or more {(table.depth_in >= 12).sum()}")
    print(f"missing values: {table.isna().sum()[lambda n: n > 0].to_dict()}")


if __name__ == "__main__":
    main()
