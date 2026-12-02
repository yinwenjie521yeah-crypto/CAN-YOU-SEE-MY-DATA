/**
 * V5：气象标准化年际对比（RQ4 高潮模块）
 * 接口：export function init(container, bundle, store) / export function update(state)
 *
 * 视觉编码：
 * - 上半区：实际观测年均浓度（实线+圆点）vs 按当年气象条件模型预期浓度（虚线+空心点）
 * - 下半区：气象标准化净变化（相对 2021 年残差变化量）+ Bootstrap 95% 半透明置信带
 * - 严格从 meta.json 读取区域色与主题色，支持 PM2.5 / O3 全局切换与区域联动
 */

let _ctx = null;

export function init(container, bundle, store) {
  const el = typeof container === "string" ? document.querySelector(container) : container;
  if (!el) throw new Error("V5 weatherNorm: container not found");

  el.innerHTML = "";
  const root = d3.select(el).classed("v5-weather-norm", true);

  // Header bar with metric badges
  const header = root.append("div").attr("class", "viz-header");
  const titleBox = header.append("div");
  titleBox.append("h3").attr("class", "viz-title").text("V5 · 气象标准化年际对比");
  const subtitle = titleBox.append("div").attr("class", "viz-subtitle");

  const badgeBox = header.append("div").attr("class", "viz-badges");
  const cvBadge = badgeBox.append("span").attr("class", "badge mono");
  const deltaBadge = badgeBox.append("span").attr("class", "badge mono");

  // SVG container
  const svgWrap = root.append("div").attr("class", "viz-svg-wrap").style("position", "relative");
  const svg = svgWrap.append("svg").attr("class", "viz-svg");
  const tooltip = svgWrap.append("div").attr("class", "viz-tooltip").style("opacity", 0);

  // Footer note
  const note = root.append("div").attr("class", "viz-note");

  _ctx = { el, root, svg, subtitle, cvBadge, deltaBadge, tooltip, note, bundle, store };

  if (store && typeof store.subscribe === "function") {
    store.subscribe((state) => update(state));
  }
  update(store ? store.getState() : { pollutant: "pm25", regions: [] });

  // Resize observer for 1920x1080 & 1366x768 responsiveness
  if (typeof ResizeObserver !== "undefined") {
    const ro = new ResizeObserver(() => {
      if (_ctx) update(_ctx.store ? _ctx.store.getState() : { pollutant: "pm25", regions: [] });
    });
    ro.observe(el);
  }
}

export function update(state) {
  if (!_ctx) return;
  const { svg, subtitle, cvBadge, deltaBadge, tooltip, note, bundle } = _ctx;
  const { meta, analysis } = bundle;

  const pol = state.pollutant === "o3" ? "o3" : "pm25";
  const polLabel = pol === "o3" ? "O₃-8h" : "PM2.5";
  const unit = "μg/m³";

  // Determine active region scope: if single region selected, show that region; else national (-1)
  let scopeKey = "-1";
  let accentColor = meta.theme.accent;
  if (state.regions && state.regions.length === 1) {
    scopeKey = String(state.regions[0]);
    const regObj = meta.regions.find((r) => r.id === state.regions[0]);
    if (regObj) accentColor = regObj.color;
  } else if (state.cities && state.cities.length === 1) {
    const cityObj = meta.cities.find((c) => c.id === state.cities[0]);
    if (cityObj) {
      scopeKey = String(cityObj.regionId);
      const regObj = meta.regions.find((r) => r.id === cityObj.regionId);
      if (regObj) accentColor = regObj.color;
    }
  }

  const record = analysis.weatherNormalization[pol][scopeKey];
  if (!record) return;

  const yearly = record.yearly;
  const chg = record.change2021to2025;

  subtitle.text(
    `${record.regionName} · ${polLabel}（实测年均 vs 按当年气象预期，差值反映“天气之外的变化”）`
  );
  cvBadge.text(`时间块 CV R² = ${record.cv.r2.toFixed(3)} · RMSE = ${record.cv.rmse} ${unit}`);

  const sign = chg.weatherNormalizedDiff > 0 ? "+" : "";
  deltaBadge
    .text(`2021→2025 气象标准化净变化: ${sign}${chg.weatherNormalizedDiff} ${unit} (${chg.trendLabel})`)
    .style("border-color", chg.weatherNormalizedDiff < 0 ? "#2e9e6b" : "#ff4757")
    .style("color", chg.weatherNormalizedDiff < 0 ? "#4ade80" : "#fb7185");

  note.text(
    `注：采用 5 折按月时间块交叉验证（HistGBR 折外预测）控制温度/湿度/风速/降水/风向/季节效应，阴影为 1000 次日期块 Bootstrap 95% 置信带；仅反映相近气象条件下的统计趋势，不作单一因果归因。`
  );

  // Dimensions
  const containerWidth = Math.max(360, _ctx.el.clientWidth || 620);
  const width = containerWidth;
  const height = 370;
  const margin = { top: 26, right: 26, bottom: 32, left: 54 };
  const innerW = width - margin.left - margin.right;
  const topH = 158;
  const gap = 36;
  const botH = height - margin.top - margin.bottom - topH - gap;

  svg.attr("viewBox", `0 0 ${width} ${height}`).attr("width", "100%").attr("height", height);
  svg.selectAll("*").remove();

  const g = svg.append("g").attr("transform", `translate(${margin.left},${margin.top})`);

  const x = d3
    .scalePoint()
    .domain(yearly.map((d) => d.year))
    .range([24, innerW - 24]);

  // === TOP PANEL: Observed vs Expected ===
  const allVals = yearly.flatMap((d) => [d.observed, d.expected, d.observedCi[0], d.observedCi[1]]);
  const yMinTop = Math.max(0, d3.min(allVals) * 0.88);
  const yMaxTop = d3.max(allVals) * 1.08;
  const yTop = d3.scaleLinear().domain([yMinTop, yMaxTop]).nice().range([topH, 0]);

  // Gridlines top
  g.append("g")
    .attr("class", "grid")
    .call(d3.axisLeft(yTop).ticks(4).tickSize(-innerW).tickFormat(""))
    .call((s) => s.select(".domain").remove())
    .call((s) => s.selectAll("line").attr("stroke", meta.theme.panelBorder).attr("stroke-dasharray", "2,3"));

  // Top Y axis
  g.append("g")
    .attr("class", "axis mono")
    .call(d3.axisLeft(yTop).ticks(4))
    .call((s) => s.select(".domain").attr("stroke", meta.theme.panelBorder))
    .call((s) => s.selectAll("text").attr("fill", meta.theme.textMuted).style("font-size", "11px"));

  g.append("text")
    .attr("x", 0)
    .attr("y", -10)
    .attr("fill", meta.theme.textMuted)
    .style("font-size", "11px")
    .text(`年均浓度 (${unit}) — 实线: 实际观测 | 虚线: 按当年天气应有水平`);

  // Difference area between observed and expected
  yearly.forEach((d) => {
    const yObs = yTop(d.observed);
    const yExp = yTop(d.expected);
    const isCleaner = d.observed <= d.expected;
    g.append("line")
      .attr("x1", x(d.year))
      .attr("x2", x(d.year))
      .attr("y1", yExp)
      .attr("y2", yObs)
      .attr("stroke", isCleaner ? "#2e9e6b" : "#ff4757")
      .attr("stroke-width", 4)
      .attr("stroke-opacity", 0.45);
  });

  const lineExp = d3
    .line()
    .x((d) => x(d.year))
    .y((d) => yTop(d.expected))
    .curve(d3.curveMonotoneX);

  const lineObs = d3
    .line()
    .x((d) => x(d.year))
    .y((d) => yTop(d.observed))
    .curve(d3.curveMonotoneX);

  g.append("path")
    .datum(yearly)
    .attr("fill", "none")
    .attr("stroke", "#94a3b8")
    .attr("stroke-width", 2)
    .attr("stroke-dasharray", "5,4")
    .attr("d", lineExp);

  g.append("path")
    .datum(yearly)
    .attr("fill", "none")
    .attr("stroke", accentColor)
    .attr("stroke-width", 2.6)
    .attr("d", lineObs);

  // Points
  g.selectAll(".pt-exp")
    .data(yearly)
    .enter()
    .append("circle")
    .attr("cx", (d) => x(d.year))
    .attr("cy", (d) => yTop(d.expected))
    .attr("r", 4)
    .attr("fill", meta.theme.panelBg)
    .attr("stroke", "#94a3b8")
    .attr("stroke-width", 1.8);

  g.selectAll(".pt-obs")
    .data(yearly)
    .enter()
    .append("circle")
    .attr("cx", (d) => x(d.year))
    .attr("cy", (d) => yTop(d.observed))
    .attr("r", 5)
    .attr("fill", accentColor)
    .attr("stroke", meta.theme.bg)
    .attr("stroke-width", 1.5);

  // Value labels on observed points
  g.selectAll(".lbl-obs")
    .data(yearly)
    .enter()
    .append("text")
    .attr("class", "mono")
    .attr("x", (d) => x(d.year))
    .attr("y", (d) => yTop(d.observed) - 10)
    .attr("text-anchor", "middle")
    .attr("fill", meta.theme.text)
    .style("font-size", "11px")
    .text((d) => d.observed.toFixed(1));

  // === BOTTOM PANEL: Weather-normalized Delta vs 2021 with Bootstrap 95% CI ===
  const gBot = g.append("g").attr("transform", `translate(0,${topH + gap})`);

  const botVals = yearly.flatMap((d) => [d.deltaVs2021, d.deltaVs2021Ci[0], d.deltaVs2021Ci[1], 0]);
  const pad = Math.max(2, (d3.max(botVals) - d3.min(botVals)) * 0.18);
  const yBot = d3
    .scaleLinear()
    .domain([d3.min(botVals) - pad, d3.max(botVals) + pad])
    .nice()
    .range([botH, 0]);

  gBot
    .append("g")
    .call(d3.axisLeft(yBot).ticks(4).tickSize(-innerW).tickFormat(""))
    .call((s) => s.select(".domain").remove())
    .call((s) => s.selectAll("line").attr("stroke", meta.theme.panelBorder).attr("stroke-dasharray", "2,3"));

  // Zero reference line
  gBot
    .append("line")
    .attr("x1", 0)
    .attr("x2", innerW)
    .attr("y1", yBot(0))
    .attr("y2", yBot(0))
    .attr("stroke", "#64748b")
    .attr("stroke-width", 1.2)
    .attr("stroke-dasharray", "4,3");

  gBot
    .append("g")
    .attr("class", "axis mono")
    .call(d3.axisLeft(yBot).ticks(4).tickFormat((d) => (d > 0 ? `+${d}` : `${d}`)))
    .call((s) => s.select(".domain").attr("stroke", meta.theme.panelBorder))
    .call((s) => s.selectAll("text").attr("fill", meta.theme.textMuted).style("font-size", "11px"));

  gBot
    .append("g")
    .attr("class", "axis mono")
    .attr("transform", `translate(0,${botH})`)
    .call(d3.axisBottom(x))
    .call((s) => s.select(".domain").attr("stroke", meta.theme.panelBorder))
    .call((s) => s.selectAll("text").attr("fill", meta.theme.text).style("font-size", "12px"));

  gBot
    .append("text")
    .attr("x", 0)
    .attr("y", -10)
    .attr("fill", meta.theme.textMuted)
    .style("font-size", "11px")
    .text(`相对 2021 年“天气之外的变化” (${unit}) · 半透明带为 Bootstrap 95% 置信区间`);

  // Confidence band
  const ciColor = chg.weatherNormalizedDiff < 0 ? "#2e9e6b" : "#ff4757";
  const areaCi = d3
    .area()
    .x((d) => x(d.year))
    .y0((d) => yBot(d.deltaVs2021Ci[0]))
    .y1((d) => yBot(d.deltaVs2021Ci[1]))
    .curve(d3.curveMonotoneX);

  gBot
    .append("path")
    .datum(yearly)
    .attr("fill", ciColor)
    .attr("fill-opacity", 0.22)
    .attr("d", areaCi);

  const lineDelta = d3
    .line()
    .x((d) => x(d.year))
    .y((d) => yBot(d.deltaVs2021))
    .curve(d3.curveMonotoneX);

  gBot
    .append("path")
    .datum(yearly)
    .attr("fill", "none")
    .attr("stroke", ciColor)
    .attr("stroke-width", 2.4)
    .attr("d", lineDelta);

  gBot
    .selectAll(".pt-delta")
    .data(yearly)
    .enter()
    .append("circle")
    .attr("cx", (d) => x(d.year))
    .attr("cy", (d) => yBot(d.deltaVs2021))
    .attr("r", 4.5)
    .attr("fill", ciColor)
    .attr("stroke", meta.theme.bg)
    .attr("stroke-width", 1.5);

  gBot
    .selectAll(".lbl-delta")
    .data(yearly)
    .enter()
    .append("text")
    .attr("class", "mono")
    .attr("x", (d) => x(d.year))
    .attr("y", (d) => yBot(d.deltaVs2021) + (d.deltaVs2021 >= 0 ? -10 : 16))
    .attr("text-anchor", "middle")
    .attr("fill", ciColor)
    .style("font-size", "11px")
    .text((d) => (d.year === 2021 ? "基准 0" : `${d.deltaVs2021 > 0 ? "+" : ""}${d.deltaVs2021.toFixed(1)}`));

  // Interactive hover overlay per year
  const colW = innerW / yearly.length;
  g.selectAll(".hover-col")
    .data(yearly)
    .enter()
    .append("rect")
    .attr("x", (d) => x(d.year) - colW / 2)
    .attr("y", 0)
    .attr("width", colW)
    .attr("height", topH + gap + botH)
    .attr("fill", "transparent")
    .style("cursor", "crosshair")
    .on("mouseenter", function (event, d) {
      d3.select(this).attr("fill", "rgba(148,163,184,0.06)");
      const dSign = d.deltaVs2021 > 0 ? "+" : "";
      tooltip
        .style("opacity", 1)
        .html(
          `<div class="tt-title">${record.regionName} · ${d.year} 年 (${polLabel})</div>
           <div class="tt-row"><span>实际观测均值</span><b class="mono">${d.observed.toFixed(2)} ${unit}</b></div>
           <div class="tt-row"><span>按当年天气预期</span><b class="mono">${d.expected.toFixed(2)} ${unit}</b></div>
           <div class="tt-row"><span>当年残差 (实测-预期)</span><b class="mono">${d.residual > 0 ? "+" : ""}${d.residual.toFixed(2)} ${unit}</b></div>
           <div class="tt-row"><span>相对 2021 净变化</span><b class="mono">${dSign}${d.deltaVs2021.toFixed(2)} [${d.deltaVs2021Ci[0].toFixed(2)}, ${d.deltaVs2021Ci[1].toFixed(2)}]</b></div>
           <div class="tt-sub">样本量 n = ${d.n} 城·日</div>`
        );
    })
    .on("mousemove", function (event) {
      const [mx, my] = d3.pointer(event, _ctx.el.querySelector(".viz-svg-wrap"));
      const left = mx > width * 0.58 ? mx - 245 : mx + 14;
      tooltip.style("left", `${Math.max(8, left)}px`).style("top", `${Math.max(8, my - 20)}px`);
    })
    .on("mouseleave", function () {
      d3.select(this).attr("fill", "transparent");
      tooltip.style("opacity", 0);
    });
}
