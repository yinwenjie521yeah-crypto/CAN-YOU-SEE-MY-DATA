#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
成员 A - 第一阶段数据构建脚本
功能：
1. 读取 2021–2025 年 36 城逐日空气质量与气象原始 CSV（65,736 行）
2. 执行数据清洗与质量核查，输出 data/audit_report.json
3. 生成契约文件：
   - data/meta.json（城市、区域、色板、分箱边界、阈值、日期索引）
   - data/data.json（列式主表，按 dateIdx × cityId 排序）
   - data/derived.json（列式派生字段 + 区域×月份汇总 + 情景矩阵概率表 + 污染物构成表）
4. 生成样例数据（3 城市 × 1 年 = 1,095 行，字段与全量完全一致）：
   - data/sample/meta.json
   - data/sample/data.json
   - data/sample/derived.json
"""

import csv
import json
import math
import os
from collections import Counter, defaultdict
import numpy as np

RAW_DIR = r"D:\xuexi\大二\大二上\数据可视化\大作业"
OUT_DIR = r"D:\xuexi\大二\大二上\数据可视化\大作业合\data"
SAMPLE_DIR = os.path.join(OUT_DIR, "sample")

REGION_ORDER = [
    ("京津冀及周边", "京津冀", "#f97316", "冬季采暖叠加静稳天气，PM2.5 重污染最典型"),
    ("汾渭平原与中原", "汾渭中原", "#ec4899", "盆地与山谷地形限制扩散，污染日占比最高"),
    ("长三角", "长三角", "#38bdf8", "冬春季受区域输送影响，夏季臭氧问题突出"),
    ("珠三角与华南", "珠三角华南", "#2dd4bf", "整体空气质量优良率高，以夏季臭氧为主导"),
    ("西北与东北", "西北东北", "#a78bfa", "冬季严寒采暖叠加春季沙尘传输，PM10 波动大"),
    ("成渝与西南", "成渝西南", "#facc15", "四川盆地静风高湿与云贵高原清洁空气形成鲜明对比"),
]

AQI_LEVELS = [
    {"id": 0, "name": "优", "min": 0, "max": 50, "color": "#2e9e6b"},
    {"id": 1, "name": "良", "min": 51, "max": 100, "color": "#d4b830"},
    {"id": 2, "name": "轻度污染", "min": 101, "max": 150, "color": "#f58220"},
    {"id": 3, "name": "中度污染", "min": 151, "max": 200, "color": "#ff4757"},
    {"id": 4, "name": "重度污染", "min": 201, "max": 300, "color": "#d946ef"},
    {"id": 5, "name": "严重污染", "min": 301, "max": 500, "color": "#ff2a85"},
]
AQI_LEVEL_MAP = {item["name"]: item["id"] for item in AQI_LEVELS}

PRIMARY_TYPES = [
    {"id": 0, "name": "无(优)", "code": "NONE", "color": "#334155"},
    {"id": 1, "name": "PM2.5", "code": "PM2.5", "color": "#f97316"},
    {"id": 2, "name": "PM10", "code": "PM10", "color": "#eab308"},
    {"id": 3, "name": "O3", "code": "O3", "color": "#38bdf8"},
    {"id": 4, "name": "NO2", "code": "NO2", "color": "#c084fc"},
    {"id": 5, "name": "SO2", "code": "SO2", "color": "#fb7185"},
    {"id": 6, "name": "CO", "code": "CO", "color": "#94a3b8"},
]
PRIMARY_MAP = {"": 0, "PM2.5": 1, "PM10": 2, "O3": 3, "NO2": 4, "SO2": 5, "CO": 6}

WIND_SECTORS = [
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"
]

SEASONS = [
    {"id": 0, "name": "春", "months": [3, 4, 5]},
    {"id": 1, "name": "夏", "months": [6, 7, 8]},
    {"id": 2, "name": "秋", "months": [9, 10, 11]},
    {"id": 3, "name": "冬", "months": [12, 1, 2]},
]

THRESHOLDS = {
    "pollutedAqi": 100,
    "episodeAqi": 150,
    "heavyAqi": 200,
    "episodeMinDays": 3,
    "pm25Exceed": 75.0,
    "o3Exceed": 160.0,
    "dustRatio": 3.0,
    "dustMinPm10": 150.0,
    "smallSampleN": 30,
}


def parse_float(val, ndigits=None):
    if val is None or val in ("", "NA", "NaN", "null", "None"):
        return None
    v = float(val)
    if math.isnan(v) or math.isinf(v):
        return None
    return round(v, ndigits) if ndigits is not None else v


def parse_int(val):
    v = parse_float(val)
    return int(round(v)) if v is not None else None


def month_to_season(m):
    if m in (3, 4, 5):
        return 0
    if m in (6, 7, 8):
        return 1
    if m in (9, 10, 11):
        return 2
    return 3


def deg_to_sector16(deg):
    if deg is None:
        return None
    return int(((deg + 11.25) % 360.0) // 22.5)


def bin_value(v, edges):
    if v is None:
        return None
    for idx, edge in enumerate(edges):
        if v < edge:
            return idx
    return len(edges)


def load_raw_rows():
    rows = []
    for year in range(2021, 2026):
        path = os.path.join(RAW_DIR, f"{year}_daily_36cities_air_weather.csv")
        with open(path, "r", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                rows.append(r)
    return rows


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(SAMPLE_DIR, exist_ok=True)

    print("1. Loading raw 2021-2025 CSV files...")
    raw_rows = load_raw_rows()
    print(f"   Loaded {len(raw_rows)} rows.")

    # Build region and city metadata
    region_name_to_id = {r[0]: idx for idx, r in enumerate(REGION_ORDER)}
    city_info = {}
    dates_set = set()
    for r in raw_rows:
        dates_set.add(r["date"])
        c = r["city"]
        if c not in city_info:
            city_info[c] = {
                "name": c,
                "adcode": r["adcode"],
                "region": r["region"],
                "regionId": region_name_to_id[r["region"]],
                "lat": round(float(r["latitude"]), 4),
                "lon": round(float(r["longitude"]), 4),
            }

    # Sort cities by (regionId, adcode) for clean visual grouping
    sorted_cities = sorted(city_info.values(), key=lambda x: (x["regionId"], x["adcode"]))
    city_name_to_id = {}
    cities_meta = []
    region_city_ids = defaultdict(list)
    for idx, c in enumerate(sorted_cities):
        c["id"] = idx
        city_name_to_id[c["name"]] = idx
        region_city_ids[c["regionId"]].append(idx)
        cities_meta.append(c)

    regions_meta = []
    for idx, (name, short, color, desc) in enumerate(REGION_ORDER):
        regions_meta.append({
            "id": idx,
            "name": name,
            "shortName": short,
            "color": color,
            "description": desc,
            "cityIds": region_city_ids[idx],
            "cityNames": [cities_meta[cid]["name"] for cid in region_city_ids[idx]],
        })

    dates_list = sorted(dates_set)
    date_to_idx = {d: i for i, d in enumerate(dates_list)}

    # Sort rows by (dateIdx, cityId) for O(1) frame slicing in V1 Canvas animation
    parsed_rows = []
    for r in raw_rows:
        d_idx = date_to_idx[r["date"]]
        c_id = city_name_to_id[r["city"]]
        reg_id = city_info[r["city"]]["regionId"]
        parsed_rows.append((d_idx, c_id, reg_id, r))
    parsed_rows.sort(key=lambda x: (x[0], x[1]))

    # Compute empirical quantiles for weather bins
    temps = np.array([float(x[3]["temperature_2m_mean"]) for x in parsed_rows])
    rhs = np.array([float(x[3]["relative_humidity_2m_mean"]) for x in parsed_rows])
    wss = np.array([float(x[3]["wind_speed_10m_mean"]) for x in parsed_rows])
    precs = np.array([float(x[3]["precipitation_sum"]) for x in parsed_rows])

    t_q = np.quantile(temps, [1 / 3, 2 / 3])
    rh_q = np.quantile(rhs, [0.25, 0.50, 0.75])
    ws_q = np.quantile(wss, [0.25, 0.50, 0.75])

    # Clean, interpretable bin edges anchored closely to empirical quantiles
    temp_edges = [round(float(t_q[0]), 1), round(float(t_q[1]), 1)]
    rh_edges = [round(float(rh_q[0]), 1), round(float(rh_q[1]), 1), round(float(rh_q[2]), 1)]
    ws_edges = [round(float(ws_q[0]), 2), round(float(ws_q[1]), 2), round(float(ws_q[2]), 2)]
    precip_edges = [0.1, 5.0]

    bins_meta = {
        "temperature": {
            "field": "temperature_2m_mean",
            "unit": "°C",
            "edges": temp_edges,
            "labels": [f"低温 (<{temp_edges[0]}°C)", f"适温 ({temp_edges[0]}–{temp_edges[1]}°C)", f"高温 (≥{temp_edges[1]}°C)"],
            "shortLabels": ["低温", "适温", "高温"],
            "method": "empirical tertiles (33.3% / 66.7%)",
        },
        "humidity": {
            "field": "relative_humidity_2m_mean",
            "unit": "%",
            "edges": rh_edges,
            "labels": [f"干燥 (<{rh_edges[0]}%)", f"偏干 ({rh_edges[0]}–{rh_edges[1]}%)", f"偏湿 ({rh_edges[1]}–{rh_edges[2]}%)", f"高湿 (≥{rh_edges[2]}%)"],
            "shortLabels": ["干燥", "偏干", "偏湿", "高湿"],
            "method": "empirical quartiles (25% / 50% / 75%)",
        },
        "windSpeed": {
            "field": "wind_speed_10m_mean",
            "unit": "m/s",
            "edges": ws_edges,
            "labels": [f"静稳微风 (<{ws_edges[0]} m/s)", f"轻风 ({ws_edges[0]}–{ws_edges[1]} m/s)", f"和风 ({ws_edges[1]}–{ws_edges[2]} m/s)", f"强风 (≥{ws_edges[2]} m/s)"],
            "shortLabels": ["静稳微风", "轻风", "和风", "强风"],
            "method": "empirical quartiles (25% / 50% / 75%)",
        },
        "precipitation": {
            "field": "precipitation_sum",
            "unit": "mm",
            "edges": precip_edges,
            "labels": ["无降水 (<0.1 mm)", "小雨 (0.1–5 mm)", "中大雨 (≥5 mm)"],
            "shortLabels": ["无降水", "小雨", "中大雨"],
            "method": "meteorological threshold",
        },
    }

    # Build columnar data.json and derived.json
    n = len(parsed_rows)
    data_cols = {
        "dateIdx": [0] * n,
        "cityId": [0] * n,
        "regionId": [0] * n,
        "aqi": [None] * n,
        "aqiLevel": [None] * n,
        "primary": [None] * n,
        "pm25": [None] * n,
        "pm10": [None] * n,
        "so2": [None] * n,
        "no2": [None] * n,
        "co": [None] * n,
        "o3": [None] * n,
        "temp": [None] * n,
        "rh": [None] * n,
        "precip": [None] * n,
        "ws": [None] * n,
        "wd": [None] * n,
    }

    derived_cols = {
        "year": [0] * n,
        "month": [0] * n,
        "season": [0] * n,
        "isPolluted": [None] * n,
        "isModerate": [None] * n,
        "isHeavy": [None] * n,
        "tempBin": [None] * n,
        "rhBin": [None] * n,
        "windBin": [None] * n,
        "precipBin": [None] * n,
        "windSector": [None] * n,
        "windU": [None] * n,
        "windV": [None] * n,
        "pm10Pm25Ratio": [None] * n,
        "isDustHint": [0] * n,
        "episodeId": [-1] * n,
        "episodeLen": [0] * n,
    }

    # First pass: populate base and derived columns
    city_series = defaultdict(list)  # cityId -> list of (rowIdx, dateIdx, aqi)
    for i, (d_idx, c_id, reg_id, r) in enumerate(parsed_rows):
        date_str = dates_list[d_idx]
        year = int(date_str[:4])
        month = int(date_str[5:7])
        season = month_to_season(month)

        aqi = parse_int(r["aqi"])
        aqi_lvl = AQI_LEVEL_MAP.get(r["aqi_level"]) if r["aqi_level"] else None
        prim = PRIMARY_MAP.get(r["primary"], 0) if aqi is not None else None
        pm25 = parse_float(r["pm25"], 1)
        pm10 = parse_float(r["pm10"], 1)
        so2 = parse_float(r["so2"], 1)
        no2 = parse_float(r["no2"], 1)
        co = parse_float(r["co"], 2)
        o3 = parse_float(r["o3_8h_max"], 1)

        temp = parse_float(r["temperature_2m_mean"], 1)
        rh = parse_float(r["relative_humidity_2m_mean"], 1)
        precip = parse_float(r["precipitation_sum"], 1)
        ws = parse_float(r["wind_speed_10m_mean"], 2)
        wd = parse_float(r["wind_direction_10m"], 1)

        data_cols["dateIdx"][i] = d_idx
        data_cols["cityId"][i] = c_id
        data_cols["regionId"][i] = reg_id
        data_cols["aqi"][i] = aqi
        data_cols["aqiLevel"][i] = aqi_lvl
        data_cols["primary"][i] = prim
        data_cols["pm25"][i] = pm25
        data_cols["pm10"][i] = pm10
        data_cols["so2"][i] = so2
        data_cols["no2"][i] = no2
        data_cols["co"][i] = co
        data_cols["o3"][i] = o3
        data_cols["temp"][i] = temp
        data_cols["rh"][i] = rh
        data_cols["precip"][i] = precip
        data_cols["ws"][i] = ws
        data_cols["wd"][i] = wd

        derived_cols["year"][i] = year
        derived_cols["month"][i] = month
        derived_cols["season"][i] = season
        if aqi is not None:
            derived_cols["isPolluted"][i] = 1 if aqi > THRESHOLDS["pollutedAqi"] else 0
            derived_cols["isModerate"][i] = 1 if aqi > THRESHOLDS["episodeAqi"] else 0
            derived_cols["isHeavy"][i] = 1 if aqi > THRESHOLDS["heavyAqi"] else 0

        derived_cols["tempBin"][i] = bin_value(temp, temp_edges)
        derived_cols["rhBin"][i] = bin_value(rh, rh_edges)
        derived_cols["windBin"][i] = bin_value(ws, ws_edges)
        derived_cols["precipBin"][i] = bin_value(precip, precip_edges)
        derived_cols["windSector"][i] = deg_to_sector16(wd)

        if ws is not None and wd is not None:
            rad = math.radians(wd)
            # Meteorological vector pointing in direction wind blows TO
            derived_cols["windU"][i] = round(-ws * math.sin(rad), 3)
            derived_cols["windV"][i] = round(-ws * math.cos(rad), 3)

        if pm10 is not None and pm25 is not None and pm25 > 0:
            ratio = round(pm10 / pm25, 2)
            derived_cols["pm10Pm25Ratio"][i] = ratio
            if ratio >= THRESHOLDS["dustRatio"] and pm10 >= THRESHOLDS["dustMinPm10"]:
                derived_cols["isDustHint"][i] = 1

        city_series[c_id].append((i, d_idx, aqi))

    # Identify city-level continuous pollution episodes (AQI > 150 for >= 3 consecutive days)
    episode_counter = 0
    for c_id in range(len(cities_meta)):
        seq = city_series[c_id]
        run = []
        for row_idx, d_idx, aqi in seq:
            if aqi is not None and aqi > THRESHOLDS["episodeAqi"]:
                if not run or d_idx == run[-1][1] + 1:
                    run.append((row_idx, d_idx, aqi))
                else:
                    if len(run) >= THRESHOLDS["episodeMinDays"]:
                        for r_i, _, _ in run:
                            derived_cols["episodeId"][r_i] = episode_counter
                            derived_cols["episodeLen"][r_i] = len(run)
                        episode_counter += 1
                    run = [(row_idx, d_idx, aqi)]
            else:
                if len(run) >= THRESHOLDS["episodeMinDays"]:
                    for r_i, _, _ in run:
                        derived_cols["episodeId"][r_i] = episode_counter
                        derived_cols["episodeLen"][r_i] = len(run)
                    episode_counter += 1
                run = []
        if len(run) >= THRESHOLDS["episodeMinDays"]:
            for r_i, _, _ in run:
                derived_cols["episodeId"][r_i] = episode_counter
                derived_cols["episodeLen"][r_i] = len(run)
            episode_counter += 1

    print(f"   Identified {episode_counter} city-level episodes (>=3 consecutive days AQI > 150).")

    # Build summary tables inside derived.json
    # 1) regionMonth: regionId (-1 for All, 0..5) x month (1..12)
    rm_acc = defaultdict(lambda: {"n": 0, "aqi": [], "pm25": [], "o3": [], "polluted": 0, "heavy": 0, "dust": 0})
    # 2) scenarioMatrix: regionId (-1, 0..5) x tempBin (0..2) x windBin (0..3) x rhBin (0..3)
    sm_acc = defaultdict(lambda: {"n": 0, "polluted": 0, "heavy": 0, "pm25": [], "o3": [], "pm25Ex": 0, "o3Ex": 0})
    # 3) primaryComposition: regionId (-1, 0..5) x year (0=All, 2021..2025) x month (1..12)
    pc_acc = defaultdict(lambda: Counter())

    for i in range(n):
        reg_id = data_cols["regionId"][i]
        year = derived_cols["year"][i]
        month = derived_cols["month"][i]
        aqi = data_cols["aqi"][i]
        pm25 = data_cols["pm25"][i]
        o3 = data_cols["o3"][i]
        prim = data_cols["primary"][i]
        is_pol = derived_cols["isPolluted"][i]
        is_hvy = derived_cols["isHeavy"][i]
        is_dust = derived_cols["isDustHint"][i]
        tb = derived_cols["tempBin"][i]
        wb = derived_cols["windBin"][i]
        rb = derived_cols["rhBin"][i]

        for r_key in (-1, reg_id):
            if aqi is not None:
                cell = rm_acc[(r_key, month)]
                cell["n"] += 1
                cell["aqi"].append(aqi)
                if pm25 is not None:
                    cell["pm25"].append(pm25)
                if o3 is not None:
                    cell["o3"].append(o3)
                cell["polluted"] += is_pol
                cell["heavy"] += is_hvy
                cell["dust"] += is_dust

                sc = sm_acc[(r_key, tb, wb, rb)]
                sc["n"] += 1
                sc["polluted"] += is_pol
                sc["heavy"] += is_hvy
                if pm25 is not None:
                    sc["pm25"].append(pm25)
                    if pm25 > THRESHOLDS["pm25Exceed"]:
                        sc["pm25Ex"] += 1
                if o3 is not None:
                    sc["o3"].append(o3)
                    if o3 > THRESHOLDS["o3Exceed"]:
                        sc["o3Ex"] += 1

            if prim is not None:
                pc_acc[(r_key, 0, month)][prim] += 1
                pc_acc[(r_key, year, month)][prim] += 1

    region_month_summary = []
    for r_key in [-1] + list(range(len(REGION_ORDER))):
        for m in range(1, 13):
            c = rm_acc[(r_key, m)]
            region_month_summary.append({
                "regionId": r_key,
                "month": m,
                "n": c["n"],
                "aqiMean": round(float(np.mean(c["aqi"])), 1) if c["aqi"] else None,
                "pm25Mean": round(float(np.mean(c["pm25"])), 1) if c["pm25"] else None,
                "o3Mean": round(float(np.mean(c["o3"])), 1) if c["o3"] else None,
                "pollutedRate": round(c["polluted"] / c["n"], 4) if c["n"] else None,
                "heavyRate": round(c["heavy"] / c["n"], 4) if c["n"] else None,
                "dustDays": c["dust"],
            })

    scenario_matrix = []
    for r_key in [-1] + list(range(len(REGION_ORDER))):
        for tb in range(3):
            for wb in range(4):
                for rb in range(4):
                    c = sm_acc[(r_key, tb, wb, rb)]
                    n_c = c["n"]
                    scenario_matrix.append({
                        "regionId": r_key,
                        "tempBin": tb,
                        "windBin": wb,
                        "rhBin": rb,
                        "n": n_c,
                        "smallSample": n_c < THRESHOLDS["smallSampleN"],
                        "pollutedRate": round(c["polluted"] / n_c, 4) if n_c else None,
                        "heavyRate": round(c["heavy"] / n_c, 4) if n_c else None,
                        "pm25Mean": round(float(np.mean(c["pm25"])), 1) if c["pm25"] else None,
                        "o3Mean": round(float(np.mean(c["o3"])), 1) if c["o3"] else None,
                        "pm25ExceedRate": round(c["pm25Ex"] / len(c["pm25"]), 4) if c["pm25"] else None,
                        "o3ExceedRate": round(c["o3Ex"] / len(c["o3"]), 4) if c["o3"] else None,
                    })

    primary_composition = []
    for r_key in [-1] + list(range(len(REGION_ORDER))):
        for y_key in [0, 2021, 2022, 2023, 2024, 2025]:
            for m in range(1, 13):
                cnt = pc_acc[(r_key, y_key, m)]
                total = sum(cnt.values())
                counts = {p["code"]: cnt.get(p["id"], 0) for p in PRIMARY_TYPES}
                shares = {p["code"]: round(cnt.get(p["id"], 0) / total, 4) if total else 0.0 for p in PRIMARY_TYPES}
                primary_composition.append({
                    "regionId": r_key,
                    "year": y_key,
                    "month": m,
                    "n": total,
                    "counts": counts,
                    "shares": shares,
                })

    # Assemble meta.json
    meta = {
        "schemaVersion": "1.0.0",
        "project": {
            "title": "同样的天气，空气一样脏吗？——2021–2025 年中国 36 城污染与气象条件的关系",
            "dateRange": [dates_list[0], dates_list[-1]],
            "totalRows": n,
            "numCities": len(cities_meta),
            "numRegions": len(regions_meta),
            "numDays": len(dates_list),
            "years": [2021, 2022, 2023, 2024, 2025],
            "rowOrder": "sorted by (dateIdx, cityId); frame t = [t*36, (t+1)*36)",
        },
        "theme": {
            "bg": "#09101d",
            "panelBg": "#111b2e",
            "panelBorder": "#1f304d",
            "text": "#e2e8f0",
            "textMuted": "#8da2c0",
            "accent": "#38bdf8",
            "fontSerif": "'Noto Serif SC', 'Songti SC', 'SimSun', Georgia, serif",
            "fontSans": "'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif",
            "fontMono": "'JetBrains Mono', 'Cascadia Mono', Consolas, monospace",
        },
        "regions": regions_meta,
        "cities": cities_meta,
        "dates": dates_list,
        "aqiLevels": AQI_LEVELS,
        "primaryTypes": PRIMARY_TYPES,
        "seasons": SEASONS,
        "windSectors": WIND_SECTORS,
        "weatherScales": {
            "cividis": ["#00204c", "#2c406c", "#575c6d", "#7c7b78", "#a69d75", "#d3c164", "#ffe945"],
            "viridis": ["#440154", "#443983", "#31688e", "#21918c", "#35b779", "#90d743", "#fde725"],
        },
        "bins": bins_meta,
        "thresholds": THRESHOLDS,
    }

    data_json = {
        "schemaVersion": "1.0.0",
        "length": n,
        "columns": data_cols,
    }

    derived_json = {
        "schemaVersion": "1.0.0",
        "length": n,
        "columns": derived_cols,
        "summaries": {
            "regionMonth": region_month_summary,
            "scenarioMatrix": scenario_matrix,
            "primaryComposition": primary_composition,
        },
    }

    print("2. Writing full meta.json, data.json, derived.json...")
    with open(os.path.join(OUT_DIR, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT_DIR, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data_json, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(OUT_DIR, "derived.json"), "w", encoding="utf-8") as f:
        json.dump(derived_json, f, ensure_ascii=False, separators=(",", ":"))

    # Build Sample Dataset (3 representative cities x 1 year = 2024 or 2023; use 2023 = 365 days, zero missing AQI)
    # Pick 3 cities from 3 distinct regions: 北京(京津冀), 上海(长三角), 广州(珠三角)
    sample_city_names = ["北京", "上海", "广州"]
    sample_old_cids = [city_name_to_id[nm] for nm in sample_city_names]
    sample_cid_map = {old: new for new, old in enumerate(sample_old_cids)}
    sample_dates = [d for d in dates_list if d.startswith("2023-")]
    sample_date_map = {date_to_idx[d]: new_i for new_i, d in enumerate(sample_dates)}

    sample_indices = [
        i for i in range(n)
        if data_cols["cityId"][i] in sample_cid_map and data_cols["dateIdx"][i] in sample_date_map
    ]
    sn = len(sample_indices)
    s_data_cols = {k: [] for k in data_cols}
    s_derived_cols = {k: [] for k in derived_cols}
    for i in sample_indices:
        for k in data_cols:
            v = data_cols[k][i]
            if k == "dateIdx":
                v = sample_date_map[v]
            elif k == "cityId":
                v = sample_cid_map[v]
            s_data_cols[k].append(v)
        for k in derived_cols:
            s_derived_cols[k].append(derived_cols[k][i])

    sample_cities_meta = []
    for new_id, old_id in enumerate(sample_old_cids):
        c_copy = dict(cities_meta[old_id])
        c_copy["id"] = new_id
        sample_cities_meta.append(c_copy)

    sample_meta = dict(meta)
    sample_meta["project"] = dict(meta["project"])
    sample_meta["project"].update({
        "isSample": True,
        "dateRange": [sample_dates[0], sample_dates[-1]],
        "totalRows": sn,
        "numCities": len(sample_cities_meta),
        "numDays": len(sample_dates),
        "years": [2023],
        "rowOrder": "sorted by (dateIdx, cityId); frame t = [t*3, (t+1)*3)",
    })
    sample_meta["cities"] = sample_cities_meta
    sample_meta["dates"] = sample_dates

    print(f"3. Writing sample dataset ({sn} rows: 3 cities x 365 days)...")
    with open(os.path.join(SAMPLE_DIR, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(sample_meta, f, ensure_ascii=False, indent=2)
    with open(os.path.join(SAMPLE_DIR, "data.json"), "w", encoding="utf-8") as f:
        json.dump({"schemaVersion": "1.0.0", "length": sn, "columns": s_data_cols}, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(SAMPLE_DIR, "derived.json"), "w", encoding="utf-8") as f:
        json.dump({
            "schemaVersion": "1.0.0",
            "length": sn,
            "columns": s_derived_cols,
            "summaries": {
                "regionMonth": [x for x in region_month_summary if x["regionId"] in (-1, 0, 2, 3)],
                "scenarioMatrix": [x for x in scenario_matrix if x["regionId"] in (-1, 0, 2, 3)],
                "primaryComposition": [x for x in primary_composition if x["regionId"] in (-1, 0, 2, 3) and x["year"] in (0, 2023)],
            },
        }, f, ensure_ascii=False, separators=(",", ":"))

    # Build structured audit report
    audit = {
        "totalRows": n,
        "expectedRows": 36 * len(dates_list),
        "dateRange": [dates_list[0], dates_list[-1]],
        "missingByField": {},
        "missingByYear": {},
        "aqiByYear": {},
        "aqiByRegion": {},
        "dustHintDaysTotal": int(sum(derived_cols["isDustHint"])),
        "cityEpisodesCount": episode_counter,
        "quantiles": {
            "temp": [round(float(x), 2) for x in np.quantile(temps, [0, 0.25, 0.333, 0.5, 0.667, 0.75, 1.0])],
            "rh": [round(float(x), 2) for x in np.quantile(rhs, [0, 0.25, 0.5, 0.75, 1.0])],
            "ws": [round(float(x), 2) for x in np.quantile(wss, [0, 0.25, 0.5, 0.75, 1.0])],
            "precip": [round(float(x), 2) for x in np.quantile(precs, [0, 0.25, 0.5, 0.75, 0.95, 1.0])],
        },
        "extremeChecks": {},
    }

    for k in ["aqi", "pm25", "pm10", "so2", "no2", "co", "o3", "temp", "rh", "precip", "ws", "wd"]:
        vals = [v for v in data_cols[k] if v is not None]
        miss = n - len(vals)
        audit["missingByField"][k] = {"missing": miss, "ratePct": round(miss / n * 100, 3)}
        arr = np.array(vals, dtype=float)
        audit["extremeChecks"][k] = {
            "min": round(float(arr.min()), 2),
            "p05": round(float(np.percentile(arr, 5)), 2),
            "median": round(float(np.median(arr)), 2),
            "mean": round(float(arr.mean()), 2),
            "p95": round(float(np.percentile(arr, 95)), 2),
            "max": round(float(arr.max()), 2),
        }

    for y in [2021, 2022, 2023, 2024, 2025]:
        idxs = [i for i in range(n) if derived_cols["year"][i] == y]
        valid = [i for i in idxs if data_cols["aqi"][i] is not None]
        audit["missingByYear"][str(y)] = {
            "rows": len(idxs),
            "aqiMissing": len(idxs) - len(valid),
            "pm25Missing": sum(1 for i in idxs if data_cols["pm25"][i] is None),
        }
        a100 = sum(1 for i in valid if data_cols["aqi"][i] > 100)
        a150 = sum(1 for i in valid if data_cols["aqi"][i] > 150)
        a200 = sum(1 for i in valid if data_cols["aqi"][i] > 200)
        audit["aqiByYear"][str(y)] = {
            "valid": len(valid),
            "gt100": a100,
            "gt100Pct": round(a100 / len(valid) * 100, 2),
            "gt150": a150,
            "gt150Pct": round(a150 / len(valid) * 100, 2),
            "gt200": a200,
            "gt200Pct": round(a200 / len(valid) * 100, 2),
            "pm25Mean": round(float(np.mean([data_cols["pm25"][i] for i in idxs if data_cols["pm25"][i] is not None])), 2),
            "o3Mean": round(float(np.mean([data_cols["o3"][i] for i in idxs if data_cols["o3"][i] is not None])), 2),
        }

    for reg in regions_meta:
        rid = reg["id"]
        idxs = [i for i in range(n) if data_cols["regionId"][i] == rid]
        valid = [i for i in idxs if data_cols["aqi"][i] is not None]
        a100 = sum(1 for i in valid if data_cols["aqi"][i] > 100)
        a150 = sum(1 for i in valid if data_cols["aqi"][i] > 150)
        a200 = sum(1 for i in valid if data_cols["aqi"][i] > 200)
        audit["aqiByRegion"][reg["name"]] = {
            "valid": len(valid),
            "gt100": a100,
            "gt100Pct": round(a100 / len(valid) * 100, 2),
            "gt150": a150,
            "gt150Pct": round(a150 / len(valid) * 100, 2),
            "gt200": a200,
            "gt200Pct": round(a200 / len(valid) * 100, 2),
            "pm25Mean": round(float(np.mean([data_cols["pm25"][i] for i in idxs if data_cols["pm25"][i] is not None])), 2),
            "o3Mean": round(float(np.mean([data_cols["o3"][i] for i in idxs if data_cols["o3"][i] is not None])), 2),
            "dustDays": sum(derived_cols["isDustHint"][i] for i in idxs),
        }

    with open(os.path.join(OUT_DIR, "audit_report.json"), "w", encoding="utf-8") as f:
        json.dump(audit, f, ensure_ascii=False, indent=2)

    # Print sizes
    for fn in ["meta.json", "data.json", "derived.json", "audit_report.json"]:
        sz = os.path.getsize(os.path.join(OUT_DIR, fn)) / (1024 * 1024)
        print(f"   {fn:20s}: {sz:.2f} MB")
    print("Done!")


if __name__ == "__main__":
    main()
