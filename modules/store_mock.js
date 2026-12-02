/**
 * 成员 A 联调用全局状态 store（严格遵循数据契约中的 store 字段约定）
 * 合并主干时可直接替换为成员 C 提供的正式 store，无需修改图表模块代码。
 *
 * 状态字段：
 * { cities, regions, dateRange, season, pollutant, weatherFilter, levelFilter }
 */

export function createStore(initialOverrides = {}) {
  const defaultState = {
    cities: [],            // number[]，空数组 = 全选
    regions: [],           // number[]，空数组 = 全选
    dateRange: [0, 1825],  // [startDateIdx, endDateIdx]
    season: null,          // null | 0 | 1 | 2 | 3
    pollutant: "pm25",     // "pm25" | "o3"
    weatherFilter: null,   // null | { tempBin?, windBin?, rhBin?, temp?, rh?, ws?, precip? }
    levelFilter: null,     // null | number[]
  };

  let state = { ...defaultState, ...initialOverrides };
  const listeners = new Set();

  function getState() {
    return { ...state };
  }

  function setState(patch) {
    state = { ...state, ...patch };
    const snap = getState();
    listeners.forEach((fn) => fn(snap));
  }

  function reset() {
    state = { ...defaultState };
    const snap = getState();
    listeners.forEach((fn) => fn(snap));
  }

  function subscribe(fn) {
    listeners.add(fn);
    return () => listeners.delete(fn);
  }

  /**
   * 返回与 data.columns 等长的 Uint8Array 掩码（1=选中，0=排除）
   */
  function getMask(data, derived) {
    const n = data.length;
    const mask = new Uint8Array(n);
    const dc = data.columns;
    const vc = derived.columns;

    const hasCities = state.cities && state.cities.length > 0;
    const citySet = hasCities ? new Set(state.cities) : null;
    const hasRegions = state.regions && state.regions.length > 0;
    const regionSet = hasRegions ? new Set(state.regions) : null;
    const [dMin, dMax] = state.dateRange || [0, 1825];
    const hasSeason = state.season !== null && state.season !== undefined;
    const hasLevel = state.levelFilter && state.levelFilter.length > 0;
    const levelSet = hasLevel ? new Set(state.levelFilter) : null;
    const wf = state.weatherFilter;

    for (let i = 0; i < n; i++) {
      const d = dc.dateIdx[i];
      if (d < dMin || d > dMax) continue;
      if (hasCities && !citySet.has(dc.cityId[i])) continue;
      if (hasRegions && !regionSet.has(dc.regionId[i])) continue;
      if (hasSeason && vc.season[i] !== state.season) continue;
      if (hasLevel && !levelSet.has(dc.aqiLevel[i])) continue;
      if (wf) {
        if (wf.tempBin !== undefined && wf.tempBin !== null && vc.tempBin[i] !== wf.tempBin) continue;
        if (wf.windBin !== undefined && wf.windBin !== null && vc.windBin[i] !== wf.windBin) continue;
        if (wf.rhBin !== undefined && wf.rhBin !== null && vc.rhBin[i] !== wf.rhBin) continue;
        if (wf.temp && (dc.temp[i] < wf.temp[0] || dc.temp[i] > wf.temp[1])) continue;
        if (wf.rh && (dc.rh[i] < wf.rh[0] || dc.rh[i] > wf.rh[1])) continue;
        if (wf.ws && (dc.ws[i] < wf.ws[0] || dc.ws[i] > wf.ws[1])) continue;
      }
      mask[i] = 1;
    }
    return mask;
  }

  return { getState, setState, reset, subscribe, getMask };
}
