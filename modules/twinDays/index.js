/**
 * V13：“孪生日”对比（RQ4 直观现场演示）
 * 接口：export function init(container, bundle, store) / export function update(state)
 *
 * 选定一个气象情景后，并排展示 2021 年与 2025 年同城、同季节窗口内天气最相似的“孪生日”：
 * - 上半区：温度、湿度、风速、降水四项气象要素几乎重合（证明“天气几乎一样”）
 * - 下半区：AQI、PM2.5、O3-8h 并排柱状对比（直观呈现“同样的天气，空气变好了还是变脏了”）
 */

let _ctx = null;

export function init(container, bundle, store) {
  const el = typeof container === "string" ? document.querySelector(container) : container;
  if (!el) throw new Error("V13 twinDays: container not found");

  el.innerHTML = "";
  const root = d3.select(el).classed("v13-twin-days", true);

  const header = root.append("div").attr("class", "viz-header");
  const titleBox = header.append("div");
  titleBox.append("h3").attr("class", "viz-title").text("V13 · “孪生日”对比（2021 vs 2025 最相似天气）");
  const subtitle = titleBox.append("div").attr("class", "viz-subtitle");

  const ctrlBox = header.append("div").attr("class", "viz-controls");
  const scenarioSelect = ctrlBox.append("select").attr("class", "mini-select");
  bundle.analysis.twinDays.forEach((sc) => {
    scenarioSelect.append("option").attr("value", sc.id).text(`${sc.name} (${sc.pairCount}对)`);
  });

  const pairSelect = ctrlBox.append("select").attr("class", "mini-select mono");

  const cardsWrap = root.append("div").attr("class", "twin-cards-wrap");
  const svgWrap = root.append("div").attr("class", "viz-svg-wrap").style("position", "relative");
  const svg = svgWrap.append("svg").attr("class", "viz-svg");
  const note = root.append("div").attr("class", "viz-note");

  _ctx = {
    el,
    root,
    svg,
    subtitle,
    scenarioSelect,
    pairSelect,
    cardsWrap,
    note,
    bundle,
    store,
    scenarioId: bundle.analysis.twinDays[0]?.id || "winter_stagnant_humid",
    pairIndex: 0,
  };

  scenarioSelect.on("change", function () {
    _ctx.scenarioId = this.value;
    _ctx.pairIndex = 0;
    update(_ctx.store ? _ctx.store.getState() : { regions: [], pollutant: "pm25" });
  });

  pairSelect.on("change", function () {
    _ctx.pairIndex = Number(this.value);
    renderPair();
  });

  if (store && typeof store.subscribe === "function") {
    store.subscribe((state) => update(state));
  }
  update(store ? store.getState() : { regions: [], pollutant: "pm25" });

  if (typeof ResizeObserver !== "undefined") {
    const ro = new ResizeObserver(() => {
      if (_ctx) renderPair();
    });
    ro.observe(el);
  }
}

export function update(state) {
  if (!_ctx) return;
  const { bundle, scenarioSelect, pairSelect } = _ctx;

  // Auto-suggest matching scenario if user switches pollutant and hasn't manually changed
  if (state.pollutant === "o3" && _ctx.lastPollutant !== "o3") {
    _ctx.scenarioId = "summer_hot_dry";
    scenarioSelect.property("value", _ctx.scenarioId);
    _ctx.pairIndex = 0;
  } else if (state.pollutant === "pm25" && _ctx.lastPollutant === "o3") {
    _ctx.scenarioId = "winter_stagnant_humid";
    scenarioSelect.property("value", _ctx.scenarioId);
    _ctx.pairIndex = 0;
  }
  _ctx.lastPollutant = state.pollutant;

  const sc = bundle.analysis.twinDays.find((s) => s.id === _ctx.scenarioId) || bundle.analysis.twinDays[0];
  let pairs = sc.pairs;

  if (state.cities && state.cities.length > 0) {
    const cSet = new Set(state.cities);
    const filtered = pairs.filter((p) => cSet.has(p.cityId));
    if (filtered.length > 0) pairs = filtered;
  } else if (state.regions && state.regions.length > 0) {
    const rSet = new Set(state.regions);
    const filtered = pairs.filter((p) => rSet.has(p.regionId));
    if (filtered.length > 0) pairs = filtered;
  }

  _ctx.activeScenario = sc;
  _ctx.activePairs = pairs;
  if (_ctx.pairIndex >= pairs.length) _ctx.pairIndex = 0;

  pairSelect.selectAll("option").remove();
  pairs.slice(0, 24).forEach((p, idx) => {
    pairSelect
      .append("option")
      .attr("value", String(idx))
      .text(`${p.cityName} · ${p.day2021.date} vs ${p.day2025.date} (距离 ${p.weatherDist})`);
  });
  pairSelect.property("value", String(_ctx.pairIndex));

  renderPair();
}

function renderPair() {
  if (!_ctx || !_ctx.activePairs || _ctx.activePairs.length === 0) return;
  const { svg, subtitle, cardsWrap, note, bundle, activeScenario, activePairs, pairIndex } = _ctx;
  const { meta } = bundle;
  const pair = activePairs[pairIndex] || activePairs[0];
  const d21 = pair.day2021;
  const d25 = pair.day2025;

  const regObj = meta.regions.find((r) => r.id === pair.regionId);
  const aqiColor = (lvl) => (meta.aqiLevels[lvl] ? meta.aqiLevels[lvl].color : "#94a3b8");
  const aqiName = (lvl) => (meta.aqiLevels[lvl] ? meta.aqiLevels[lvl].name : "-");

  subtitle.text(`${activeScenario.desc} · 标准化气象距离 d = ${pair.weatherDist}（年内日期差 ${pair.doyGap} 天）`);
  note.text(`注：同城、同季节 ±30 天窗口内，在标准化（温度、湿度、风速、对数降水）四维空间中寻找欧氏距离最小的 2021 与 2025 真实配对日。`);

  // Render side-by-side summary cards
  cardsWrap.html(`
    <div class="twin-card">
      <div class="tc-head">
        <span class="tc-tag" style="border-color:${regObj ? regObj.color : "#38bdf8"};color:${regObj ? regObj.color : "#38bdf8"}">${pair.cityName} · 2021</span>
        <span class="mono tc-date">${d21.date}</span>
      </div>
      <div class="tc-aqi mono" style="color:${aqiColor(d21.aqiLevel)}">
        AQI ${d21.aqi} <small>${aqiName(d21.aqiLevel)} · 首要 ${d21.primary === "NONE" ? "无" : d21.primary}</small>
      </div>
      <div class="tc-weather mono">
        <span>🌡 ${d21.temp}°C</span><span>💧 ${d21.rh}%</span><span>💨 ${d21.ws} m/s</span><span>🌧 ${d21.precip} mm</span>
      </div>
    </div>
    <div class="twin-vs">
      <div class="vs-label">VS</div>
      <div class="vs-delta mono ${pair.pm25Diff <= 0 ? "good" : "bad"}">PM2.5 ${pair.pm25Diff > 0 ? "+" : ""}${pair.pm25Diff}</div>
      <div class="vs-delta mono ${pair.o3Diff <= 0 ? "good" : "bad"}">O₃ ${pair.o3Diff > 0 ? "+" : ""}${pair.o3Diff}</div>
    </div>
    <div class="twin-card">
      <div class="tc-head">
        <span class="tc-tag" style="border-color:${regObj ? regObj.color : "#38bdf8"};color:${regObj ? regObj.color : "#38bdf8"}">${pair.cityName} · 2025</span>
        <span class="mono tc-date">${d25.date}</span>
      </div>
      <div class="tc-aqi mono" style="color:${aqiColor(d25.aqiLevel)}">
        AQI ${d25.aqi} <small>${aqiName(d25.aqiLevel)} · 首要 ${d25.primary === "NONE" ? "无" : d25.primary}</small>
      </div>
      <div class="tc-weather mono">
        <span>🌡 ${d25.temp}°C</span><span>💧 ${d25.rh}%</span><span>💨 ${d25.ws} m/s</span><span>🌧 ${d25.precip} mm</span>
      </div>
    </div>
  `);

  // Render grouped horizontal comparison bars for AQI, PM2.5, PM10, O3
  const metrics = [
    { key: "aqi", label: "AQI 指数", v21: d21.aqi, v25: d25.aqi, unit: "" },
    { key: "pm25", label: "PM2.5", v21: d21.pm25, v25: d25.pm25, unit: "μg/m³" },
    { key: "pm10", label: "PM10", v21: d21.pm10, v25: d25.pm10, unit: "μg/m³" },
    { key: "o3", label: "O₃-8h", v21: d21.o3, v25: d25.o3, unit: "μg/m³" },
  ];

  const width = Math.max(360, _ctx.el.clientWidth || 560);
  const height = 185;
  const margin = { top: 12, right: 64, bottom: 22, left: 68 };
  const innerW = width - margin.left - margin.right;
  const innerH = height - margin.top - margin.bottom;

  svg.attr("viewBox", `0 0 ${width} ${height}`).attr("width", "100%").attr("height", height);
  svg.selectAll("*").remove();

  const g = svg.append("g").attr("transform", `translate(${margin.left},${margin.top})`);
  const maxVal = Math.max(100, d3.max(metrics, (m) => Math.max(m.v21 || 0, m.v25 || 0)) * 1.12);
  const x = d3.scaleLinear().domain([0, maxVal]).range([0, innerW]);
  const y = d3.scaleBand().domain(metrics.map((m) => m.key)).range([0, innerH]).padding(0.24);

  g.append("g")
    .call(d3.axisBottom(x).ticks(4).tickSize(innerH).tickFormat(""))
    .call((s) => s.select(".domain").remove())
    .call((s) => s.selectAll("line").attr("stroke", meta.theme.panelBorder).attr("stroke-dasharray", "2,3"));

  g.append("g")
    .attr("class", "axis mono")
    .attr("transform", `translate(0,${innerH})`)
    .call(d3.axisBottom(x).ticks(4))
    .call((s) => s.select(".domain").attr("stroke", meta.theme.panelBorder))
    .call((s) => s.selectAll("text").attr("fill", meta.theme.textMuted).style("font-size", "10.5px"));

  const row = g
    .selectAll(".m-row")
    .data(metrics)
    .enter()
    .append("g")
    .attr("transform", (d) => `translate(0,${y(d.key)})`);

  const barH = Math.max(8, y.bandwidth() / 2 - 2);

  row
    .append("text")
    .attr("x", -8)
    .attr("y", y.bandwidth() / 2 + 4)
    .attr("text-anchor", "end")
    .attr("fill", meta.theme.text)
    .style("font-size", "11.5px")
    .text((d) => d.label);

  // 2021 bar
  row
    .append("rect")
    .attr("x", 0)
    .attr("y", 0)
    .attr("width", (d) => x(d.v21 || 0))
    .attr("height", barH)
    .attr("rx", 2)
    .attr("fill", "#64748b");

  row
    .append("text")
    .attr("class", "mono")
    .attr("x", (d) => x(d.v21 || 0) + 5)
    .attr("y", barH - 1)
    .attr("fill", "#94a3b8")
    .style("font-size", "10.5px")
    .text((d) => `21年: ${d.v21}`);

  // 2025 bar
  row
    .append("rect")
    .attr("x", 0)
    .attr("y", barH + 3)
    .attr("width", (d) => x(d.v25 || 0))
    .attr("height", barH)
    .attr("rx", 2)
    .attr("fill", (d) => ((d.v25 || 0) <= (d.v21 || 0) ? "#2e9e6b" : "#ff4757"));

  row
    .append("text")
    .attr("class", "mono")
    .attr("x", (d) => x(d.v25 || 0) + 5)
    .attr("y", barH * 2 + 2)
    .attr("fill", (d) => ((d.v25 || 0) <= (d.v21 || 0) ? "#4ade80" : "#fb7185"))
    .style("font-size", "10.5px")
    .text((d) => `25年: ${d.v25}`);
}
