/**
 * V10：区域哑铃图（不利气象日 2021 vs 2025 污染变化）
 * 接口：export function init(container, bundle, store) / export function update(state)
 *
 * 交互：点击任一区域行即可筛选/取消筛选该区域（同步到全局 store.regions），未选中区域变暗不消失。
 */

let _ctx = null;

export function init(container, bundle, store) {
  const el = typeof container === "string" ? document.querySelector(container) : container;
  if (!el) throw new Error("V10 dumbbell: container not found");

  el.innerHTML = "";
  const root = d3.select(el).classed("v10-dumbbell", true);

  const header = root.append("div").attr("class", "viz-header");
  const titleBox = header.append("div");
  titleBox.append("h3").attr("class", "viz-title").text("V10 · 不利气象日区域哑铃图（2021 → 2025）");
  const subtitle = titleBox.append("div").attr("class", "viz-subtitle");

  const legend = header.append("div").attr("class", "viz-legend");
  legend.html(
    `<span class="lg-item"><i class="dot-hollow"></i>2021 年</span>
     <span class="lg-item"><i class="dot-solid"></i>2025 年</span>
     <span class="lg-item"><i class="bar-down"></i>下降</span>
     <span class="lg-item"><i class="bar-up"></i>上升</span>`
  );

  const svgWrap = root.append("div").attr("class", "viz-svg-wrap").style("position", "relative");
  const svg = svgWrap.append("svg").attr("class", "viz-svg");
  const tooltip = svgWrap.append("div").attr("class", "viz-tooltip").style("opacity", 0);
  const note = root.append("div").attr("class", "viz-note");

  _ctx = { el, root, svg, subtitle, tooltip, note, bundle, store };

  if (store && typeof store.subscribe === "function") {
    store.subscribe((state) => update(state));
  }
  update(store ? store.getState() : { pollutant: "pm25", regions: [] });

  if (typeof ResizeObserver !== "undefined") {
    const ro = new ResizeObserver(() => {
      if (_ctx) update(_ctx.store ? _ctx.store.getState() : { pollutant: "pm25", regions: [] });
    });
    ro.observe(el);
  }
}

export function update(state) {
  if (!_ctx) return;
  const { svg, subtitle, tooltip, note, bundle, store } = _ctx;
  const { meta, analysis } = bundle;

  const pol = state.pollutant === "o3" ? "o3" : "pm25";
  const polLabel = pol === "o3" ? "O₃-8h" : "PM2.5";
  const unit = "μg/m³";
  const payload = analysis.unfavorableDumbbell[pol];
  if (!payload) return;

  subtitle.text(`不利气象定义：${payload.definition} · 点击区域行可联动筛选全页`);
  note.text(`注：细误差线为日期块 Bootstrap 95% 置信区间；未选中区域保持暗化显示以便横向参照。`);

  // Sort regions by 2021 concentration descending
  const rows = [...payload.regions].sort((a, b) => (b.val2021 || 0) - (a.val2021 || 0));
  const selectedRegions = state.regions && state.regions.length > 0 ? new Set(state.regions) : null;

  const width = Math.max(360, _ctx.el.clientWidth || 560);
  const height = 340;
  const margin = { top: 18, right: 86, bottom: 34, left: 108 };
  const innerW = width - margin.left - margin.right;
  const innerH = height - margin.top - margin.bottom;

  svg.attr("viewBox", `0 0 ${width} ${height}`).attr("width", "100%").attr("height", height);
  svg.selectAll("*").remove();

  const g = svg.append("g").attr("transform", `translate(${margin.left},${margin.top})`);

  const allX = rows.flatMap((d) => [
    d.val2021,
    d.val2025,
    d.ci2021 ? d.ci2021[0] : d.val2021,
    d.ci2021 ? d.ci2021[1] : d.val2021,
    d.ci2025 ? d.ci2025[0] : d.val2025,
    d.ci2025 ? d.ci2025[1] : d.val2025,
  ]);
  const xMin = Math.max(0, d3.min(allX) * 0.85);
  const xMax = d3.max(allX) * 1.08;

  const x = d3.scaleLinear().domain([xMin, xMax]).nice().range([0, innerW]);
  const y = d3
    .scaleBand()
    .domain(rows.map((d) => d.regionId))
    .range([0, innerH])
    .padding(0.28);

  // Vertical gridlines
  g.append("g")
    .call(d3.axisBottom(x).ticks(5).tickSize(innerH).tickFormat(""))
    .call((s) => s.select(".domain").remove())
    .call((s) => s.selectAll("line").attr("stroke", meta.theme.panelBorder).attr("stroke-dasharray", "2,3"));

  // X axis
  g.append("g")
    .attr("class", "axis mono")
    .attr("transform", `translate(0,${innerH})`)
    .call(d3.axisBottom(x).ticks(5))
    .call((s) => s.select(".domain").attr("stroke", meta.theme.panelBorder))
    .call((s) => s.selectAll("text").attr("fill", meta.theme.textMuted).style("font-size", "11px"));

  g.append("text")
    .attr("x", innerW / 2)
    .attr("y", innerH + 28)
    .attr("text-anchor", "middle")
    .attr("fill", meta.theme.textMuted)
    .style("font-size", "11px")
    .text(`不利气象日 ${polLabel} 均值 (${unit})`);

  // Row groups
  const rowG = g
    .selectAll(".db-row")
    .data(rows)
    .enter()
    .append("g")
    .attr("class", "db-row")
    .attr("transform", (d) => `translate(0,${y(d.regionId) + y.bandwidth() / 2})`)
    .style("cursor", "pointer")
    .style("opacity", (d) => (!selectedRegions || selectedRegions.has(d.regionId) ? 1 : 0.24))
    .on("click", (event, d) => {
      if (!store) return;
      const cur = store.getState().regions || [];
      if (cur.length === 1 && cur[0] === d.regionId) {
        store.setState({ regions: [] });
      } else {
        store.setState({ regions: [d.regionId] });
      }
    })
    .on("mouseenter", function (event, d) {
      d3.select(this).select(".row-bg").attr("fill", "rgba(56,189,248,0.08)");
      const sign = d.diff > 0 ? "+" : "";
      tooltip
        .style("opacity", 1)
        .html(
          `<div class="tt-title" style="color:${d.color}">${d.regionName} · ${polLabel}</div>
           <div class="tt-row"><span>2021 不利气象日</span><b class="mono">${d.val2021} ${unit} (n=${d.n2021})</b></div>
           <div class="tt-row"><span>2025 不利气象日</span><b class="mono">${d.val2025} ${unit} (n=${d.n2025})</b></div>
           <div class="tt-row"><span>变化量 (25-21)</span><b class="mono">${sign}${d.diff} ${unit} (${sign}${d.pctChange}%)</b></div>
           <div class="tt-sub">差值 95% CI: [${d.diffCi[0]}, ${d.diffCi[1]}]</div>`
        );
    })
    .on("mousemove", function (event) {
      const [mx, my] = d3.pointer(event, _ctx.el.querySelector(".viz-svg-wrap"));
      const left = mx > width * 0.55 ? mx - 235 : mx + 14;
      tooltip.style("left", `${Math.max(8, left)}px`).style("top", `${Math.max(8, my - 18)}px`);
    })
    .on("mouseleave", function () {
      d3.select(this).select(".row-bg").attr("fill", "transparent");
      tooltip.style("opacity", 0);
    });

  // Row hover hit background
  rowG
    .append("rect")
    .attr("class", "row-bg")
    .attr("x", -margin.left + 4)
    .attr("y", -y.bandwidth() / 2 - 3)
    .attr("width", width - 8)
    .attr("height", y.bandwidth() + 6)
    .attr("rx", 4)
    .attr("fill", "transparent");

  // Region color tag + label on left
  rowG
    .append("rect")
    .attr("x", -margin.left + 8)
    .attr("y", -6)
    .attr("width", 4)
    .attr("height", 12)
    .attr("rx", 2)
    .attr("fill", (d) => d.color);

  rowG
    .append("text")
    .attr("x", -10)
    .attr("y", 4)
    .attr("text-anchor", "end")
    .attr("fill", meta.theme.text)
    .style("font-size", "12px")
    .text((d) => d.shortName);

  // CI whiskers for 2021 and 2025
  rowG
    .append("line")
    .attr("x1", (d) => x(d.ci2021[0]))
    .attr("x2", (d) => x(d.ci2021[1]))
    .attr("y1", -5)
    .attr("y2", -5)
    .attr("stroke", "#64748b")
    .attr("stroke-width", 1.2)
    .attr("stroke-opacity", 0.7);

  rowG
    .append("line")
    .attr("x1", (d) => x(d.ci2025[0]))
    .attr("x2", (d) => x(d.ci2025[1]))
    .attr("y1", 5)
    .attr("y2", 5)
    .attr("stroke", (d) => d.color)
    .attr("stroke-width", 1.2)
    .attr("stroke-opacity", 0.75);

  // Connecting bar (green if decreased, red if increased)
  rowG
    .append("line")
    .attr("x1", (d) => x(d.val2021))
    .attr("x2", (d) => x(d.val2025))
    .attr("y1", 0)
    .attr("y2", 0)
    .attr("stroke", (d) => (d.diff <= 0 ? "#2e9e6b" : "#ff4757"))
    .attr("stroke-width", 3.2)
    .attr("stroke-linecap", "round");

  // 2021 hollow dot
  rowG
    .append("circle")
    .attr("cx", (d) => x(d.val2021))
    .attr("cy", 0)
    .attr("r", 5.5)
    .attr("fill", meta.theme.panelBg)
    .attr("stroke", "#cbd5e1")
    .attr("stroke-width", 2);

  // 2025 solid dot (colored by region)
  rowG
    .append("circle")
    .attr("cx", (d) => x(d.val2025))
    .attr("cy", 0)
    .attr("r", 6)
    .attr("fill", (d) => d.color)
    .attr("stroke", meta.theme.bg)
    .attr("stroke-width", 1.5);

  // Right-side delta label
  rowG
    .append("text")
    .attr("class", "mono")
    .attr("x", innerW + 10)
    .attr("y", 4)
    .attr("fill", (d) => (d.diff <= 0 ? "#4ade80" : "#fb7185"))
    .style("font-size", "11.5px")
    .text((d) => `${d.diff > 0 ? "+" : ""}${d.diff.toFixed(1)} (${d.pctChange > 0 ? "+" : ""}${d.pctChange}%)`);
}
