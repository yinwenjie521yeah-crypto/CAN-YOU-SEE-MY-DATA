#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
成员 A - 第二阶段分析与建模脚本
功能：
1. V5 气象标准化模型（PM2.5 & O3 双污染物，全国 + 6 区域）：
   - 模型：HistGradientBoostingRegressor（梯度提升树）
   - 验证：按 年-月 时间块做 5 折 GroupKFold 交叉验证（防止相邻日期时间自相关泄露）
   - 预期值：采用折外预测（out-of-fold predictions）作为"按当年天气应有的污染"
   - 不确定性：按日期块做 1000 次 Bootstrap 重采样，计算 95% 置信带
2. V10 不利气象日 2021 vs 2025 区域哑铃图数据（PM2.5 静稳无雨日；O3 高温偏干无雨日）
3. V11 污染过程自动识别（连续 >=3 天 AQI > 150，城市级与区域级）
4. V12 各城市气象敏感度排名（PM2.5 & O3 与风速/湿度/温度/降水的 Spearman 相关）
5. V13 "孪生日"对比（同城、同季节窗口内 2021 vs 2025 气象条件最相近日期配对）
输出：data/analysis.json
"""

import json
import math
import os
from collections import Counter, defaultdict
from datetime import datetime
import numpy as np
from scipy.stats import spearmanr
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import GroupKFold

DATA_DIR = r"D:\xuexi\大二\大二上\数据可视化\大作业合\data"
RNG = np.random.default_rng(42)
N_BOOT = 1000


def load_contract():
    with open(os.path.join(DATA_DIR, "meta.json"), "r", encoding="utf-8") as f:
        meta = json.load(f)
    with open(os.path.join(DATA_DIR, "data.json"), "r", encoding="utf-8") as f:
        data = json.load(f)
    with open(os.path.join(DATA_DIR, "derived.json"), "r", encoding="utf-8") as f:
        derived = json.load(f)
    return meta, data, derived


def block_bootstrap_mean_ci(values, date_ids, n_boot=N_BOOT):
    """按日期块重采样，保留同日多城空间相关性，返回 (mean, ci_low, ci_high)"""
    if len(values) == 0:
        return None, None, None
    uniq_dates, inv = np.unique(date_ids, return_inverse=True)
    n_dates = len(uniq_dates)
    # Sum and count per date
    sums = np.bincount(inv, weights=values, minlength=n_dates)
    cnts = np.bincount(inv, minlength=n_dates)
    idx = RNG.integers(0, n_dates, size=(n_boot, n_dates))
    boot_means = sums[idx].sum(axis=1) / cnts[idx].sum(axis=1)
    lo, hi = np.percentile(boot_means, [2.5, 97.5])
    return float(np.mean(values)), float(lo), float(hi)


def block_bootstrap_diff_ci(vals_a, dates_a, vals_b, dates_b, n_boot=N_BOOT):
    """计算 mean(b) - mean(a) 的日期块 Bootstrap 95% CI"""
    if len(vals_a) == 0 or len(vals_b) == 0:
        return None, None, None
    _, inv_a = np.unique(dates_a, return_inverse=True)
    n_a = int(inv_a.max()) + 1
    sums_a = np.bincount(inv_a, weights=vals_a, minlength=n_a)
    cnts_a = np.bincount(inv_a, minlength=n_a)

    _, inv_b = np.unique(dates_b, return_inverse=True)
    n_b = int(inv_b.max()) + 1
    sums_b = np.bincount(inv_b, weights=vals_b, minlength=n_b)
    cnts_b = np.bincount(inv_b, minlength=n_b)

    idx_a = RNG.integers(0, n_a, size=(n_boot, n_a))
    idx_b = RNG.integers(0, n_b, size=(n_boot, n_b))
    m_a = sums_a[idx_a].sum(axis=1) / cnts_a[idx_a].sum(axis=1)
    m_b = sums_b[idx_b].sum(axis=1) / cnts_b[idx_b].sum(axis=1)
    diff = m_b - m_a
    lo, hi = np.percentile(diff, [2.5, 97.5])
    return float(np.mean(vals_b) - np.mean(vals_a)), float(lo), float(hi)


def run_weather_normalization(meta, data, derived):
    print("1. Running V5 Weather Normalization (PM2.5 & O3, All + 6 regions)...")
    dc = data["columns"]
    vc = derived["columns"]
    n = data["length"]
    dates_str = meta["dates"]

    # Day of year for each dateIdx
    doy_by_date = np.array([datetime.strptime(d, "%Y-%m-%d").timetuple().tm_yday for d in dates_str], dtype=float)
    d_idx_arr = np.array(dc["dateIdx"], dtype=int)
    c_id_arr = np.array(dc["cityId"], dtype=int)
    r_id_arr = np.array(dc["regionId"], dtype=int)
    year_arr = np.array(vc["year"], dtype=int)
    month_arr = np.array(vc["month"], dtype=int)
    ym_group_arr = year_arr * 100 + month_arr  # 60 monthly time blocks

    doy_arr = doy_by_date[d_idx_arr]
    sin_doy = np.sin(2 * np.pi * doy_arr / 365.25)
    cos_doy = np.cos(2 * np.pi * doy_arr / 365.25)

    X_all = np.column_stack([
        np.array(dc["temp"], dtype=float),
        np.array(dc["rh"], dtype=float),
        np.array(dc["ws"], dtype=float),
        np.array(dc["precip"], dtype=float),
        np.array(vc["windU"], dtype=float),
        np.array(vc["windV"], dtype=float),
        sin_doy,
        cos_doy,
        c_id_arr.astype(float),
    ])

    results = {}
    for pol in ("pm25", "o3"):
        y_raw = np.array([np.nan if v is None else float(v) for v in dc[pol]], dtype=float)
        results[pol] = {}
        scopes = [(-1, "全国36城")] + [(r["id"], r["name"]) for r in meta["regions"]]
        for scope_id, scope_name in scopes:
            mask = ~np.isnan(y_raw)
            if scope_id != -1:
                mask &= (r_id_arr == scope_id)

            X = X_all[mask]
            y = y_raw[mask]
            groups = ym_group_arr[mask]
            years = year_arr[mask]
            d_ids = d_idx_arr[mask]

            # 5-fold monthly time-blocked CV -> unbiased out-of-fold weather-expected predictions
            gkf = GroupKFold(n_splits=5)
            oof_pred = np.zeros_like(y)
            fold_r2s = []
            for train_idx, test_idx in gkf.split(X, y, groups):
                model = HistGradientBoostingRegressor(
                    max_iter=200,
                    max_depth=6,
                    learning_rate=0.06,
                    min_samples_leaf=30,
                    l2_regularization=1.0,
                    categorical_features=[8],
                    random_state=42,
                )
                model.fit(X[train_idx], y[train_idx])
                preds = np.clip(model.predict(X[test_idx]), 0.0, None)
                oof_pred[test_idx] = preds
                fold_r2s.append(float(r2_score(y[test_idx], preds)))

            cv_r2 = float(r2_score(y, oof_pred))
            cv_rmse = float(root_mean_squared_error(y, oof_pred))
            cv_mae = float(mean_absolute_error(y, oof_pred))
            resid = y - oof_pred

            # Per-year stats + block bootstrap 95% CI
            # Also store 2021 residuals for deltaVs2021 CI
            m21 = (years == 2021)
            r21, d21 = resid[m21], d_ids[m21]
            obs21_mean = float(np.mean(y[m21]))

            yearly = []
            for yr in [2021, 2022, 2023, 2024, 2025]:
                my = (years == yr)
                obs_m, obs_lo, obs_hi = block_bootstrap_mean_ci(y[my], d_ids[my])
                exp_m, exp_lo, exp_hi = block_bootstrap_mean_ci(oof_pred[my], d_ids[my])
                res_m, res_lo, res_hi = block_bootstrap_mean_ci(resid[my], d_ids[my])
                if yr == 2021:
                    d_m, d_lo, d_hi = 0.0, 0.0, 0.0
                else:
                    d_m, d_lo, d_hi = block_bootstrap_diff_ci(r21, d21, resid[my], d_ids[my])
                yearly.append({
                    "year": yr,
                    "n": int(my.sum()),
                    "observed": round(obs_m, 2),
                    "observedCi": [round(obs_lo, 2), round(obs_hi, 2)],
                    "expected": round(exp_m, 2),
                    "expectedCi": [round(exp_lo, 2), round(exp_hi, 2)],
                    "residual": round(res_m, 2),
                    "residualCi": [round(res_lo, 2), round(res_hi, 2)],
                    "deltaVs2021": round(d_m, 2),
                    "deltaVs2021Ci": [round(d_lo, 2), round(d_hi, 2)],
                    "deltaPctVs2021": round(d_m / obs21_mean * 100, 2) if obs21_mean else None,
                })

            y25 = yearly[-1]
            sig = (y25["deltaVs2021Ci"][1] < 0) or (y25["deltaVs2021Ci"][0] > 0)
            trend_label = (
                "显著下降" if y25["deltaVs2021Ci"][1] < 0
                else ("显著上升" if y25["deltaVs2021Ci"][0] > 0 else "无显著单调变化")
            )

            results[pol][str(scope_id)] = {
                "regionId": scope_id,
                "regionName": scope_name,
                "pollutant": pol,
                "n": int(mask.sum()),
                "cv": {
                    "method": "5-fold GroupKFold by Year-Month (60 monthly blocks)",
                    "r2": round(cv_r2, 4),
                    "foldR2Mean": round(float(np.mean(fold_r2s)), 4),
                    "rmse": round(cv_rmse, 2),
                    "mae": round(cv_mae, 2),
                },
                "change2021to2025": {
                    "observedDiff": round(yearly[-1]["observed"] - yearly[0]["observed"], 2),
                    "weatherNormalizedDiff": y25["deltaVs2021"],
                    "ci95": y25["deltaVs2021Ci"],
                    "pctOf2021Observed": y25["deltaPctVs2021"],
                    "significant95": sig,
                    "trendLabel": trend_label,
                },
                "yearly": yearly,
            }
            print(
                f"   [{pol:4s}] {scope_name:8s}: CV R2={cv_r2:.3f}, RMSE={cv_rmse:5.1f} | "
                f"Obs 21->25: {yearly[0]['observed']:5.1f}->{yearly[-1]['observed']:5.1f} | "
                f"NormΔ: {y25['deltaVs2021']:+6.2f} [{y25['deltaVs2021Ci'][0]:+6.2f}, {y25['deltaVs2021Ci'][1]:+6.2f}] ({trend_label})"
            )
    return results


def run_unfavorable_dumbbell(meta, data, derived):
    print("2. Computing V10 Unfavorable Weather Days (2021 vs 2025) Dumbbell Data...")
    dc = data["columns"]
    vc = derived["columns"]
    r_id = np.array(dc["regionId"], dtype=int)
    d_id = np.array(dc["dateIdx"], dtype=int)
    yr = np.array(vc["year"], dtype=int)
    wb = np.array(vc["windBin"], dtype=int)
    tb = np.array(vc["tempBin"], dtype=int)
    rb = np.array(vc["rhBin"], dtype=int)
    pb = np.array(vc["precipBin"], dtype=int)

    out = {}
    definitions = {
        "pm25": {
            "label": "静稳无雨日（风速<2.41 m/s 且 无降水）",
            "mask": (wb == 0) & (pb == 0),
        },
        "o3": {
            "label": "高温偏干无雨日（温度≥22.1°C、湿度<72.6% 且 无降水）",
            "mask": (tb == 2) & (rb <= 1) & (pb == 0),
        },
    }

    for pol, cfg in definitions.items():
        y_raw = np.array([np.nan if v is None else float(v) for v in dc[pol]], dtype=float)
        base_mask = cfg["mask"] & (~np.isnan(y_raw))
        items = []
        for reg in meta["regions"]:
            rid = reg["id"]
            m21 = base_mask & (r_id == rid) & (yr == 2021)
            m25 = base_mask & (r_id == rid) & (yr == 2025)
            v21, v25 = y_raw[m21], y_raw[m25]
            d21, d25 = d_id[m21], d_id[m25]
            m21_val, m21_lo, m21_hi = block_bootstrap_mean_ci(v21, d21)
            m25_val, m25_lo, m25_hi = block_bootstrap_mean_ci(v25, d25)
            diff_val, diff_lo, diff_hi = block_bootstrap_diff_ci(v21, d21, v25, d25)
            items.append({
                "regionId": rid,
                "regionName": reg["name"],
                "shortName": reg["shortName"],
                "color": reg["color"],
                "n2021": int(m21.sum()),
                "n2025": int(m25.sum()),
                "val2021": round(m21_val, 2) if m21_val is not None else None,
                "ci2021": [round(m21_lo, 2), round(m21_hi, 2)] if m21_lo is not None else None,
                "val2025": round(m25_val, 2) if m25_val is not None else None,
                "ci2025": [round(m25_lo, 2), round(m25_hi, 2)] if m25_lo is not None else None,
                "diff": round(diff_val, 2) if diff_val is not None else None,
                "diffCi": [round(diff_lo, 2), round(diff_hi, 2)] if diff_lo is not None else None,
                "pctChange": round(diff_val / m21_val * 100, 1) if (diff_val is not None and m21_val) else None,
            })
        out[pol] = {
            "definition": cfg["label"],
            "regions": items,
        }
    return out


def run_episodes_catalog(meta, data, derived):
    print("3. Extracting V11 Pollution Episodes (>=3 consecutive days AQI > 150)...")
    dc = data["columns"]
    vc = derived["columns"]
    dates = meta["dates"]
    prim_names = [p["code"] for p in meta["primaryTypes"]]
    cities = meta["cities"]
    regions = meta["regions"]

    # City-level episodes from derived.episodeId
    ep_rows = defaultdict(list)
    for i, ep_id in enumerate(vc["episodeId"]):
        if ep_id >= 0:
            ep_rows[ep_id].append(i)

    city_episodes = []
    for ep_id, idxs in sorted(ep_rows.items()):
        c_id = dc["cityId"][idxs[0]]
        r_id = dc["regionId"][idxs[0]]
        d_idxs = [dc["dateIdx"][i] for i in idxs]
        aqis = [dc["aqi"][i] for i in idxs if dc["aqi"][i] is not None]
        pm25s = [dc["pm25"][i] for i in idxs if dc["pm25"][i] is not None]
        o3s = [dc["o3"][i] for i in idxs if dc["o3"][i] is not None]
        prims = Counter(prim_names[dc["primary"][i]] for i in idxs if dc["primary"][i] is not None)
        city_episodes.append({
            "id": ep_id,
            "cityId": c_id,
            "cityName": cities[c_id]["name"],
            "regionId": r_id,
            "regionName": regions[r_id]["name"],
            "startIdx": min(d_idxs),
            "endIdx": max(d_idxs),
            "startDate": dates[min(d_idxs)],
            "endDate": dates[max(d_idxs)],
            "year": vc["year"][idxs[0]],
            "season": vc["season"][idxs[0]],
            "duration": len(idxs),
            "peakAqi": max(aqis),
            "meanAqi": round(float(np.mean(aqis)), 1),
            "meanPm25": round(float(np.mean(pm25s)), 1) if pm25s else None,
            "meanO3": round(float(np.mean(o3s)), 1) if o3s else None,
            "dominantPrimary": prims.most_common(1)[0][0] if prims else "NONE",
            "hasDustHint": any(vc["isDustHint"][i] == 1 for i in idxs),
            "meanTemp": round(float(np.mean([dc["temp"][i] for i in idxs])), 1),
            "meanRh": round(float(np.mean([dc["rh"][i] for i in idxs])), 1),
            "meanWs": round(float(np.mean([dc["ws"][i] for i in idxs])), 2),
        })

    # Regional episodes: >=3 consecutive days where regional mean AQI > 150
    reg_daily = defaultdict(lambda: defaultdict(list))
    for i in range(data["length"]):
        if dc["aqi"][i] is not None:
            reg_daily[dc["regionId"][i]][dc["dateIdx"][i]].append(i)

    regional_episodes = []
    reg_ep_id = 0
    for r_id in range(len(regions)):
        run = []
        for d_idx in range(len(dates)):
            idxs = reg_daily[r_id].get(d_idx, [])
            mean_aqi = float(np.mean([dc["aqi"][i] for i in idxs])) if idxs else 0.0
            if mean_aqi > 150.0:
                run.append((d_idx, mean_aqi, idxs))
            else:
                if len(run) >= 3:
                    all_idxs = [i for _, _, ids in run for i in ids]
                    prims = Counter(prim_names[dc["primary"][i]] for i in all_idxs if dc["primary"][i] is not None)
                    regional_episodes.append({
                        "id": reg_ep_id,
                        "regionId": r_id,
                        "regionName": regions[r_id]["name"],
                        "startIdx": run[0][0],
                        "endIdx": run[-1][0],
                        "startDate": dates[run[0][0]],
                        "endDate": dates[run[-1][0]],
                        "year": int(dates[run[0][0]][:4]),
                        "duration": len(run),
                        "peakRegionalAqi": round(max(x[1] for x in run), 1),
                        "meanRegionalAqi": round(float(np.mean([x[1] for x in run])), 1),
                        "dominantPrimary": prims.most_common(1)[0][0] if prims else "NONE",
                        "hasDustHint": any(vc["isDustHint"][i] == 1 for i in all_idxs),
                    })
                    reg_ep_id += 1
                run = []
        if len(run) >= 3:
            all_idxs = [i for _, _, ids in run for i in ids]
            prims = Counter(prim_names[dc["primary"][i]] for i in all_idxs if dc["primary"][i] is not None)
            regional_episodes.append({
                "id": reg_ep_id,
                "regionId": r_id,
                "regionName": regions[r_id]["name"],
                "startIdx": run[0][0],
                "endIdx": run[-1][0],
                "startDate": dates[run[0][0]],
                "endDate": dates[run[-1][0]],
                "year": int(dates[run[0][0]][:4]),
                "duration": len(run),
                "peakRegionalAqi": round(max(x[1] for x in run), 1),
                "meanRegionalAqi": round(float(np.mean([x[1] for x in run])), 1),
                "dominantPrimary": prims.most_common(1)[0][0] if prims else "NONE",
                "hasDustHint": any(vc["isDustHint"][i] == 1 for i in all_idxs),
            })
            reg_ep_id += 1

    # Sort city episodes by peakAqi descending for easy UI ranking
    city_episodes.sort(key=lambda x: (-x["duration"], -x["peakAqi"]))
    regional_episodes.sort(key=lambda x: (-x["duration"], -x["peakRegionalAqi"]))
    print(f"   City episodes: {len(city_episodes)}, Regional episodes: {len(regional_episodes)}")
    return {
        "rule": "连续 >=3 天 AQI > 150（区域级为区域日均 AQI > 150）",
        "cityEpisodes": city_episodes,
        "regionalEpisodes": regional_episodes,
    }


def run_city_sensitivity(meta, data):
    print("4. Computing V12 City Weather Sensitivity (Spearman rho)...")
    dc = data["columns"]
    c_id = np.array(dc["cityId"], dtype=int)
    w_vars = ["ws", "rh", "temp", "precip"]
    w_arrs = {k: np.array(dc[k], dtype=float) for k in w_vars}

    out = {}
    for pol in ("pm25", "o3"):
        y = np.array([np.nan if v is None else float(v) for v in dc[pol]], dtype=float)
        rows = []
        for city in meta["cities"]:
            cid = city["id"]
            m = (c_id == cid) & (~np.isnan(y))
            item = {
                "cityId": cid,
                "cityName": city["name"],
                "regionId": city["regionId"],
                "regionName": city["region"],
                "n": int(m.sum()),
            }
            for w in w_vars:
                rho, pval = spearmanr(y[m], w_arrs[w][m])
                item[w] = round(float(rho), 4)
                item[f"{w}P"] = round(float(pval), 6)
            rows.append(item)
        out[pol] = rows
    return out


def run_twin_days(meta, data, derived):
    print("5. Computing V13 Twin Days (2021 vs 2025 closest weather pairs)...")
    dc = data["columns"]
    vc = derived["columns"]
    dates = meta["dates"]
    cities = meta["cities"]
    doy_by_date = np.array([datetime.strptime(d, "%Y-%m-%d").timetuple().tm_yday for d in dates], dtype=int)

    # Standardize weather features globally for Euclidean distance
    feats = np.column_stack([
        np.array(dc["temp"], dtype=float),
        np.array(dc["rh"], dtype=float),
        np.array(dc["ws"], dtype=float),
        np.log1p(np.array(dc["precip"], dtype=float)),
    ])
    means = feats.mean(axis=0)
    stds = feats.std(axis=0)
    z_feats = (feats - means) / stds

    c_id = np.array(dc["cityId"], dtype=int)
    yr = np.array(vc["year"], dtype=int)
    d_idx = np.array(dc["dateIdx"], dtype=int)
    tb = np.array(vc["tempBin"], dtype=int)
    wb = np.array(vc["windBin"], dtype=int)
    rb = np.array(vc["rhBin"], dtype=int)
    pb = np.array(vc["precipBin"], dtype=int)

    scenarios = [
        {
            "id": "winter_stagnant_humid",
            "name": "冬季静稳高湿",
            "desc": "低温 + 静稳微风 + 偏湿/高湿 + 无降水（典型冬季 PM2.5 不利情景）",
            "pollutantFocus": "pm25",
            "cond": (tb == 0) & (wb == 0) & (rb >= 2) & (pb == 0),
        },
        {
            "id": "winter_stagnant_dry",
            "name": "冬季静稳干燥",
            "desc": "低温 + 静稳微风 + 干燥/偏干 + 无降水（北方采暖季静稳情景）",
            "pollutantFocus": "pm25",
            "cond": (tb == 0) & (wb == 0) & (rb <= 1) & (pb == 0),
        },
        {
            "id": "summer_hot_dry",
            "name": "夏季高温偏干",
            "desc": "高温 + 干燥/偏干 + 无降水（典型夏季 O3 光化学情景）",
            "pollutantFocus": "o3",
            "cond": (tb == 2) & (rb <= 1) & (pb == 0),
        },
        {
            "id": "windy_clear",
            "name": "强风扩散日",
            "desc": "强风（≥4.34 m/s）+ 无降水（检验有利扩散条件下的基线变化）",
            "pollutantFocus": "pm25",
            "cond": (wb == 3) & (pb == 0),
        },
    ]

    valid_air = np.array([
        (dc["aqi"][i] is not None) and (dc["pm25"][i] is not None) and (dc["o3"][i] is not None)
        for i in range(data["length"])
    ])

    prim_names = [p["code"] for p in meta["primaryTypes"]]
    twin_catalog = []

    for sc in scenarios:
        sc_pairs = []
        for city in cities:
            cid = city["id"]
            idx21 = np.where((c_id == cid) & (yr == 2021) & sc["cond"] & valid_air)[0]
            idx25 = np.where((c_id == cid) & (yr == 2025) & sc["cond"] & valid_air)[0]
            if len(idx21) == 0 or len(idx25) == 0:
                continue

            # Find closest weather pair with |doy21 - doy25| <= 30 (circular)
            best_pairs = []
            z21 = z_feats[idx21]
            z25 = z_feats[idx25]
            doy21 = doy_by_date[d_idx[idx21]]
            doy25 = doy_by_date[d_idx[idx25]]

            diff_doy = np.abs(doy21[:, None] - doy25[None, :])
            circ_doy = np.minimum(diff_doy, 365 - diff_doy)
            # Squared Euclidean distance in standardized weather space
            dist_mat = np.sqrt(((z21[:, None, :] - z25[None, :, :]) ** 2).sum(axis=2))
            dist_mat = np.where(circ_doy <= 30, dist_mat, np.inf)

            # Pick up to 2 disjoint closest pairs per city (distance < 0.65)
            used21, used25 = set(), set()
            flat_order = np.argsort(dist_mat, axis=None)
            for flat_i in flat_order:
                r_i, c_i = divmod(int(flat_i), dist_mat.shape[1])
                d_val = float(dist_mat[r_i, c_i])
                if not np.isfinite(d_val) or d_val > 0.65:
                    break
                if r_i in used21 or c_i in used25:
                    continue
                used21.add(r_i)
                used25.add(c_i)
                i21 = int(idx21[r_i])
                i25 = int(idx25[c_i])
                best_pairs.append({
                    "cityId": cid,
                    "cityName": city["name"],
                    "regionId": city["regionId"],
                    "regionName": city["region"],
                    "weatherDist": round(d_val, 3),
                    "doyGap": int(circ_doy[r_i, c_i]),
                    "day2021": {
                        "date": dates[dc["dateIdx"][i21]],
                        "aqi": dc["aqi"][i21],
                        "aqiLevel": dc["aqiLevel"][i21],
                        "primary": prim_names[dc["primary"][i21]],
                        "pm25": dc["pm25"][i21],
                        "pm10": dc["pm10"][i21],
                        "o3": dc["o3"][i21],
                        "temp": dc["temp"][i21],
                        "rh": dc["rh"][i21],
                        "ws": dc["ws"][i21],
                        "precip": dc["precip"][i21],
                    },
                    "day2025": {
                        "date": dates[dc["dateIdx"][i25]],
                        "aqi": dc["aqi"][i25],
                        "aqiLevel": dc["aqiLevel"][i25],
                        "primary": prim_names[dc["primary"][i25]],
                        "pm25": dc["pm25"][i25],
                        "pm10": dc["pm10"][i25],
                        "o3": dc["o3"][i25],
                        "temp": dc["temp"][i25],
                        "rh": dc["rh"][i25],
                        "ws": dc["ws"][i25],
                        "precip": dc["precip"][i25],
                    },
                    "pm25Diff": round(dc["pm25"][i25] - dc["pm25"][i21], 1),
                    "o3Diff": round(dc["o3"][i25] - dc["o3"][i21], 1),
                    "aqiDiff": dc["aqi"][i25] - dc["aqi"][i21],
                })
                if len(best_pairs) >= 2:
                    break
            sc_pairs.extend(best_pairs)

        sc_pairs.sort(key=lambda x: x["weatherDist"])
        twin_catalog.append({
            "id": sc["id"],
            "name": sc["name"],
            "desc": sc["desc"],
            "pollutantFocus": sc["pollutantFocus"],
            "pairCount": len(sc_pairs),
            "pairs": sc_pairs,
        })
        print(f"   Scenario [{sc['name']}]: matched {len(sc_pairs)} twin pairs (best dist={sc_pairs[0]['weatherDist'] if sc_pairs else None})")

    return twin_catalog


def main():
    meta, data, derived = load_contract()
    weather_norm = run_weather_normalization(meta, data, derived)
    dumbbell = run_unfavorable_dumbbell(meta, data, derived)
    episodes = run_episodes_catalog(meta, data, derived)
    sensitivity = run_city_sensitivity(meta, data)
    twin_days = run_twin_days(meta, data, derived)

    analysis = {
        "schemaVersion": "1.0.0",
        "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "weatherNormalization": weather_norm,
        "unfavorableDumbbell": dumbbell,
        "episodes": episodes,
        "citySensitivity": sensitivity,
        "twinDays": twin_days,
    }

    out_path = os.path.join(DATA_DIR, "analysis.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(analysis, f, ensure_ascii=False, separators=(",", ":"))
    sz = os.path.getsize(out_path) / (1024 * 1024)
    print(f"Saved analysis.json ({sz:.2f} MB) successfully!")


if __name__ == "__main__":
    main()
