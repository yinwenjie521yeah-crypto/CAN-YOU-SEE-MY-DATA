/**
 * V9：区域×月份污染物构成流图（RQ2 深度分析）
 * 接口：export function init(container, bundle, store) / export function update(state)
 *
 * 使用 derived.summaries.primaryComposition 统计，支持平滑过渡（d3.transition）、
 * 切换"仅非优日占比（突出首要污染物切换）"与"全天数占比（含优日）"，以及年份/区域联动。
 */

let _ctx = null;

export function init(container, bundle, store) {
  const el = typeof container === "string" ? document.querySelector(container) : container;
  if (!el) throw new Error("V9 pollutantStream: container not found");

  el.innerHTML = "";
  const root = d3.select(el).classed("v9-stream", true);

  const header = root.append("div").attr("class", "viz-header");
  const titleBox = header.append("div");
  titleBox.append("h3").attr("class", "viz-title").text("V9 · 区域×月份首要污染物构成流图");
  const subtitle = titleBox.append("div").attr("class", "viz-subtitle");

  // Local toggle controls (mode & year)
  const ctrlBox = header.append("div").attr("class", "viz-controls");
  const modeSelect = ctrlBox.append("select").attr("class", "mini-select");
  modeSelect.append("option").attr("value", "pollutedOnly").text("仅非优日（突出主导污染物切换）");
  modeSelect.append("option").attr("value", "allDays").text("全天数（含优日）");

  const yearSelect = ctrlBox.append("select").attr("class", "mini-select mono");
  yearSelect.append("option").attr("value", "0").text("2021–2025 合并");
  [2021, 2022, 2023, 2024, 2025].forEach((y) => {
    yearSelect.append("option").attr("value", String(y)).text(`${y} 年`);
  });

  const legend = root.append("div").attr("class", "viz-legend stream-legend");

  const svgWrap = root.append("div").attr("class", "viz-svg-wrap").style("position", "relative");
  const svg = svgWrap.append("svg").attr("class", "viz-svg");
  const tooltip = svgWrap.append("div").attr("class", "viz-tooltip").style("opacity", 0);
  const note = root.append("div").attr("class", "viz-note");

  _ctx = {
    el,
    root,
    svg,
    subtitle,
    legend,
    tooltip,
    note,
    modeSelect,
    yearSelect,
    bundle,
    store,
    mode: "pollutedOnly",
    year: 0,
    initializedSvg: false,
  };

  modeSelect.on("change", function () {
    _ctx.mode = this.value;
    update(_ctx.store ? _ctx.store.getState() : { regions: [] });
  });
  yearSelect.on("change", function () {
    _ctx.year = Number(this.value);
    update(_ctx.store ? _ctx.store.getState() : { regions: [] });
  });

  if (store && typeof store.subscribe === "function") {
    store.subscribe((state) => update(state));
  }
  update(store ? store.getState() : { regions: [] });

  if (typeof ResizeObserver !== "undefined") {
    const ro = new ResizeObserver(() => {
      if (_ctx) {
        _ctx.initializedSvg = false;
        update(_ctx.store ? _ctx.store.getState() : { regions: [] });
      }
    });
    ro.observe(el);
  }
}

export function update(state) {
  if (!_ctx) return;
  const { svg, subtitle, legend, tooltip, note, bundle, mode, year } = _ctx;
  const { meta, derived } = bundle;

  let regionId = -1;
  let regionLabel = "全国 36 城";
  if (state.regions && state.regions.length === 1) {
    regionId = state.regions[0];
    const rObj = meta.regions.find((r) => r.id === regionId);
    if (rObj) regionLabel = rObj.name;
  } else if (state.cities && state.cities.length === 1) {
    const cObj = meta.cities.find((c) => c.id === state.cities[0]);
    if (cObj) {
      regionId = cObj.regionId;
      regionLabel = cObj.region;
    }
  }

  const yearLabel = year === 0 ? "2021–2025" : `${year}年`;
  subtitle.text(`${regionLabel} · ${yearLabel}（冬春颗粒物 PM2.5/PM10 与夏秋臭氧 O₃ 的季节接力）`);
  note.text(`注：依据 HJ 633-2012，AQI ≤ 50（优）时无首要污染物；切换区域或年份可平滑过渡对比构成演变。`);

  const keys = mode === "allDays" ? ["PM2.5", "PM10", "O3", "NO2", "NONE"] : ["PM2.5", "PM10", "O3", "NO2"];
  const colorByCode = {};
  const labelByCode = {};
  meta.primaryTypes.forEach((p) => {
    colorByCode[p.code] = p.color;
    labelByCode[p.code] = p.name;
  });

  legend.html(
    keys
      .map(
        (k) =>
          `<span class="lg-item"><i style="background:${colorByCode[k]};display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px"></i>${labelByCode[k]}</span>`
      )
      .join("")
  );

  // Filter rows from derived.summaries.primaryComposition
  const raw = derived.summaries.primaryComposition
    .filter((d) => d.regionId === regionId && d.year === year)
    .sort((a, b) => a.month - b.month);

  const table = raw.map((d) => {
    const denom =
      mode === "allDays"
        ? d.n || 1
        : keys.reduce((acc, k) => acc + (d.counts[k] || 0), 0) || 1;
    const row = { month: d.month, n: d.n, denom, rawCounts: d.counts };
    keys.forEach((k) => {
      row[k] = (d.counts[k] || 0) / denom;
    });
    return row;
  });

  const width = Math.max(360, _ctx.el.clientWidth || 580);
  const height = 290;
  const margin = { top: 14, right: 20, bottom: 32, left: 46 };
  const innerW = width - margin.left - margin.right;
  const innerH = height - margin.top - margin.bottom;

  const x = d3.scaleLinear().domain([1, 12]).range([0, innerW]);
  const y = d3.scaleLinear().domain([0, 1]).range([innerH, 0]);

  const stack = d3.stack().keys(keys).order(d3.stackOrderNone).offset(d3.stackOffsetNone);
  const series = stack(table);

  const area = d3
    .area()
    .x((d) => x(d.data.month))
    .y0((d) => y(d[0]))
    .y1((d) => y(d[1]))
    .curve(d3.curveCatmullRom.alpha(0.5));

  if (!_ctx.initializedSvg) {
    svg.attr("viewBox", `0 0 ${width} ${height}`).attr("width", "100%").attr("height", height);
    svg.selectAll("*").remove();
    const g = svg.append("g").attr("class", "stream-root").attr("transform", `translate(${margin.left},${margin.top})`);
    g.append("g").attr("class", "layers");
    g.append("g")
      .attr("class", "axis x-axis mono")
      .attr("transform", `translate(0,${innerH})`)
      .call(d3.axisBottom(x).ticks(12).tickFormat((m) => `${m}月`))
      .call((s) => s.select(".domain").attr("stroke", meta.theme.panelBorder))
      .call((s) => s.selectAll("text").attr("fill", meta.theme.textMuted).style("font-size", "11px"));

    g.append("g")
      .attr("class", "axis y-axis mono")
      .call(d3.axisLeft(y).ticks(4).tickFormat((v) => `${Math.round(v * 100)}%`))
      .call((s) => s.select(".domain").attr("stroke", meta.theme.panelBorder))
      .call((s) => s.selectAll("text").attr("fill", meta.theme.textMuted).style("font-size", "11px"));

    // Hover guide line & overlay
    g.append("line")
      .attr("class", "hover-guide")
      .attr("y1", 0)
      .attr("y2", innerH)
      .attr("stroke", "#e2e8f0")
      .attr("stroke-width", 1)
      .attr("stroke-dasharray", "3,3")
      .style("opacity", 0);

    g.append("rect")
      .attr("class", "hover-overlay")
      .attr("width", innerW)
      .attr("height", innerH)
      .attr("fill", "transparent");

    _ctx.initializedSvg = true;
  }

  const g = svg.select(".stream-root");
  const layers = g.select(".layers").selectAll("path.stream-layer").data(series, (d) => d.key);

  layers.exit().transition().duration(350).style("opacity", 0).remove();

  const enter = layers
    .enter()
    .append("path")
    .attr("class", "stream-layer")
    .attr("fill", (d) => colorByCode[d.key])
    .attr("fill-opacity", 0.85)
    .attr("stroke", meta.theme.bg)
    .attr("stroke-width", 0.6)
    .attr("d", area);

  enter
    .merge(layers)
    .transition()
    .duration(500)
    .ease(d3.easeCubicOut)
    .attr("fill", (d) => colorByCode[d.key])
    .attr("d", area);

  // Update hover handler with latest table
  g.select(".hover-overlay")
    .on("mousemove", function (event) {
      const [mx, my] = d3.pointer(event, this);
      const mIdx = Math.max(0, Math.min(11, Math.round(x.invert(mx)) - 1));
      const row = table[mIdx];
      if (!row) return;
      g.select(".hover-guide").attr("x1", x(row.month)).attr("x2", x(row.month)).style("opacity", 0.8);

      const lines = keys
        .map(
          (k) =>
            `<div class="tt-row"><span style="color:${colorByCode[k]}">● ${labelByCode[k]}</span><b class="mono">${(
              row[k] * 100
            ).toFixed(1)}% (${row.rawCounts[k] || 0})</b></div>`
        )
        .join("");

      const [px, py] = d3.pointer(event, _ctx.el.querySelector(".viz-svg-wrap"));
      const left = px > width * 0.58 ? px - 210 : px + 14;
      tooltip
        .style("opacity", 1)
        .style("left", `${Math.max(8, left)}px`)
        .style("top", `${Math.max(8, py - 24)}px`)
        .html(
          `<div class="tt-title">${regionLabel} · ${row.month} 月 (${yearLabel})</div>${lines}<div class="tt-sub">月度有效样本 n = ${row.n}</div>`
        );
    })
    .on("mouseleave", function () {
      g.select(".hover-guide").style("opacity", 0);
      tooltip.style("opacity", 0);
    });
}
