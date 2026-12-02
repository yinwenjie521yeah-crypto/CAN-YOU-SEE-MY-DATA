# 数据契约与模块接口规范（Member A 交付）

> **适用项目**：《同样的天气，空气一样脏吗？——2021–2025 年中国 36 城污染与气象条件的关系》  
> **版本**：`v1.0.0`（2026-12-02 定稿）  
> **交付人**：成员 A（数据与分析引擎）  
> **对接对象**：成员 B（时空篇：V1、V2、V6、V7、V11）、成员 C（气象篇与页面框架：store、V3、V4、V8、V12、V14）

---

## 一、文件清单与路径约定

所有数据文件均位于工作区 `data/` 目录下：

| 文件路径 | 大小 | 说明 | 消费模块 |
| :--- | :--- | :--- | :--- |
| `data/meta.json` | ~0.05 MB | 城市清单（含经纬度）、6 区域定义与固定色相、AQI 六级色板、气象色带、分箱边界、阈值、1826 天日期表 | **全部模块** |
| `data/data.json` | ~4.41 MB | 列式主表（65,736 行 = 36 城 × 1,826 天），按 `(dateIdx, cityId)` 排序 | V1, V2, V3, V6, V7, V8, V13 |
| `data/derived.json` | ~3.33 MB | 列式派生字段（与 `data.json` 逐行对齐）+ 预计算汇总表（区域×月份、情景矩阵、首要污染物构成） | V2, V3, V4, V8, V9, V11, V14 |
| `data/analysis.json` | ~0.5 MB | 气象标准化模型（V5）、不利气象日对比（V10）、污染过程清单（V11）、城市敏感度（V12）、孪生日配对（V13） | V5, V10, V11, V12, V13 |
| `data/audit_report.json` | ~0.01 MB | 缺失值、极值、分年/分区域阈值统计结构化核查报告 | 文档与中期汇报 |
| `data/sample/` | <0.2 MB | **样例数据**（北京、上海、广州 × 2023 全年 = 1,095 行），字段结构与全量 100% 一致，供 B、C 第 1 天并行开工 | 成员 B、C 开发调试 |

---

## 二、核心数据结构说明

### 1. `meta.json`（全局唯一真相源）

所有图表**严禁硬编码颜色或分箱边界**，统一从 `meta.json` 读取：

- `meta.dates`: `string[1826]`，`"2021-01-01"` 至 `"2025-12-31"`，`dateIdx` 即数组下标。
- `meta.regions`: `Array<{ id, name, shortName, color, description, cityIds, cityNames }>`（`id`: `0..5`）。
  - `0` 京津冀及周边 (`#f97316`) · `1` 汾渭平原与中原 (`#ec4899`) · `2` 长三角 (`#38bdf8`)
  - `3` 珠三角与华南 (`#2dd4bf`) · `4` 西北与东北 (`#a78bfa`) · `5` 成渝与西南 (`#facc15`)
- `meta.cities`: `Array<{ id, name, adcode, regionId, region, lat, lon }>`（`id`: `0..35`，按 `(regionId, adcode)` 排序）。
- `meta.aqiLevels`: 6 级 AQI 色板（按 HJ 633-2012，深蓝黑底上污染越重越亮）：
  - `0` 优 (`#2e9e6b`) · `1` 良 (`#d4b830`) · `2` 轻度污染 (`#f58220`)
  - `3` 中度污染 (`#ff4757`) · `4` 重度污染 (`#d946ef`) · `5` 严重污染 (`#ff2a85`)
- `meta.primaryTypes`: `0` 无(优) / `1` PM2.5 / `2` PM10 / `3` O3 / `4` NO2 / `5` SO2 / `6` CO，含统一 `color`。
- `meta.weatherScales`: `cividis` / `viridis` 色盲友好色带，用于温度、湿度、风速，**不与 AQI 色混用**。
- `meta.bins`: 温度（3 档三分位）、湿度（4 档四分位）、风速（4 档四分位）、降水（3 档）的精确分箱边界 `edges` 与 `labels`。
- `meta.thresholds`: `{ pollutedAqi: 100, episodeAqi: 150, heavyAqi: 200, episodeMinDays: 3, pm25Exceed: 75, o3Exceed: 160, dustRatio: 3.0, dustMinPm10: 150, smallSampleN: 30 }`。

### 2. `data.json`（列式主表）

```json
{
  "schemaVersion": "1.0.0",
  "length": 65736,
  "columns": {
    "dateIdx":  [0, 0, ...],
    "cityId":   [0, 1, ...],
    "regionId": [0, 0, ...],
    "aqi":      [72, ...],
    "aqiLevel": [1, ...],
    "primary":  [4, ...],
    "pm25":     [42.3, ...],
    "pm10":     [91.5, ...],
    "so2":      [15.4, ...],
    "no2":      [57.2, ...],
    "co":       [0.88, ...],
    "o3":       [32.0, ...],
    "temp":     [-6.0, ...],
    "rh":       [46.2, ...],
    "precip":   [0.0, ...],
    "ws":       [2.66, ...],
    "wd":       [98.4, ...]
  }
}
```

> **性能提示（给成员 B）**：行序严格按 `(dateIdx, cityId)` 排列，因此第 `t` 帧（第 `t` 天）的 36 座城市数据就是连续切片 `[t * 36, (t + 1) * 36)`，V1 地图动画可直接 `O(1)` 索引，无需遍历全表。  
> **缺失值约定**：统一编码为 JSON `null`；前端计算均值或绘制前需跳过 `v === null`。

### 3. `derived.json`（派生列 + 汇总表）

- `derived.columns`（长度 65,736，与 `data.columns` 同下标对齐）：
  - 时间：`year` (`2021..2025`), `month` (`1..12`), `season` (`0`春/`1`夏/`2`秋/`3`冬)
  - 污染标记：`isPolluted` (`AQI>100`), `isModerate` (`AQI>150`), `isHeavy` (`AQI>200`)
  - 气象分箱：`tempBin` (`0..2`), `rhBin` (`0..3`), `windBin` (`0..3`), `precipBin` (`0..2`)
  - 风场：`windSector` (`0..15`, 16 方位), `windU` / `windV`（风向去向分量，单位 m/s，供 V1 箭头与环形平均）
  - 沙尘提示：`pm10Pm25Ratio` (`pm10 / pm25`), `isDustHint` (`1` 表示比值 ≥ 3.0 且 PM10 ≥ 150 μg/m³，供 V2 标注)
  - 污染过程：`episodeId` (`-1` 表示非过程日，否则对应 `analysis.episodes.cityEpisodes` 中的 `id`), `episodeLen`（连续天数）
- `derived.summaries`：
  - `regionMonth`: 区域(`-1`全国, `0..5`) × 月份(`1..12`) 汇总
  - `scenarioMatrix`: 区域(`-1`, `0..5`) × `tempBin(3)` × `windBin(4)` × `rhBin(4)` 情景概率表，含 `n`, `smallSample`, `pollutedRate`, `pm25Mean`, `o3Mean`, `pm25ExceedRate`, `o3ExceedRate`（供 V4 直接绘制）
  - `primaryComposition`: 区域(`-1`, `0..5`) × 年份(`0`全部, `2021..2025`) × 月份(`1..12`) 首要污染物计数与占比（供 V9 流图）

### 4. `analysis.json`（建模与深度分析结果）

- `weatherNormalization`: `{ pm25: { "-1": {...}, "0": {...}, ..., "5": {...} }, o3: {...} }`（供 V5）
  - 每个作用域含 `cv` (`r2`, `rmse`, `mae`), `change2021to2025`, `yearly[]` (`observed`, `expected`, `residual`, `residualCi`, `deltaVs2021`, `deltaVs2021Ci`)
- `unfavorableDumbbell`: `{ pm25: { definition, regions[] }, o3: { definition, regions[] } }`（供 V10）
- `episodes`: `{ rule, cityEpisodes[], regionalEpisodes[] }`（供 V11、V2）
- `citySensitivity`: `{ pm25: [...36 cities], o3: [...36 cities] }`（各城与风速/湿度/温度/降水的 Spearman ρ 及 p 值，供 V12）
- `twinDays`: 4 类典型气象情景下 2021 vs 2025 同城最相似天气日期配对（供 V13）

---

## 三、全局状态 `store` 与模块接口约定

### 1. 全局状态字段

```js
const initialState = {
  cities: [],              // number[]，空数组表示全选 36 城
  regions: [],             // number[]，空数组表示全选 6 区域
  dateRange: [0, 1825],    // [startDateIdx, endDateIdx]
  season: null,            // null | 0 | 1 | 2 | 3
  pollutant: "pm25",       // "pm25" | "o3"
  weatherFilter: null,     // null | { tempBin?, windBin?, rhBin?, temp?: [min,max], rh?: [min,max], ws?: [min,max], precip?: [min,max] }
  levelFilter: null        // null | number[] (aqiLevel ids 0..5)
};
```

### 2. 掩码过滤约定（`Uint8Array`）

- 由 `store.getMask(data, derived)` 返回长度 65,736 的 `Uint8Array`（`1` = 选中，`0` = 排除）。
- 被排除的数据在图表中**变暗（降透明度），不消失**。

### 3. 图表模块统一接口

每个图表模块位于独立目录（如 `/modules/weatherNorm/index.js`），通过 ES Module 或挂载到命名空间导出：

```js
export function init(container, bundle, store) { ... }
export function update(state) { ... }
```

其中 `bundle = { meta, data, derived, analysis }`，模块内部仅通过 `store.subscribe(update)` 响应状态变化，通过 `store.setState(patch)` 广播交互筛选，不直接修改其他模块的文件或 DOM。
