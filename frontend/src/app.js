// Revenue Engine dashboard runtime: Alpine.js for state, Apache ECharts for charts, Lucide for icons.
import Alpine from "alpinejs";
import * as echarts from "echarts/core";
import { SankeyChart, LineChart } from "echarts/charts";
import { GridComponent, TooltipComponent, AxisPointerComponent } from "echarts/components";
import { SVGRenderer } from "echarts/renderers";
import { gauge, pillBars, heatmap, heatLegend, delta } from "./charts.js";
import { createIcons, Moon, Sun, Workflow } from "lucide";

echarts.use([SankeyChart, LineChart, GridComponent, TooltipComponent, AxisPointerComponent, SVGRenderer]);

const ICONS = { Moon, Sun, Workflow };
const FONT = "Geist Variable";
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const usd = (v, compact = false) => {
  v = Number(v || 0);
  if (compact && Math.abs(v) >= 1e6) return "$" + (v / 1e6).toFixed(2) + "M";
  if (compact && Math.abs(v) >= 1e4) return "$" + Math.round(v / 1e3) + "K";
  return "$" + v.toLocaleString("en-US", { maximumFractionDigits: 0 });
};

function storedTheme() {
  try { return localStorage.getItem("re-theme"); } catch (_) { return null; }
}

window.dashboard = function () {
  const d = JSON.parse(document.getElementById("dashboard-data").textContent);
  return {
    d,
    theme: storedTheme() || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"),
    charts: [],
    revView: "bookings",
    setRevView(v) { this.revView = v; this.$nextTick(() => this.draw()); },
    gauge, pillBars, heatmap, heatLegend, delta,
    sections: [{ id: "revenue", label: "Revenue" }, { id: "quality", label: "Quality" }, { id: "fit", label: "Fit" },
      { id: "leads", label: "Leads" }],

    init() {
      document.documentElement.dataset.theme = this.theme;
      this.$nextTick(() => this.draw());
      let t;
      window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(() => this.draw(), 150); });
    },

    toggleTheme() {
      this.theme = this.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = this.theme;
      try { localStorage.setItem("re-theme", this.theme); } catch (_) {}
      this.$nextTick(() => this.draw());
    },

    draw() {
      this.charts.forEach((c) => c.dispose());
      this.charts = [];
      this.drawFlow();
      this.drawRevenue();
      createIcons({ icons: ICONS, attrs: { "stroke-width": 1.4 } });
    },

    tooltipBase() {
      return { backgroundColor: css("--panel"), borderColor: "transparent", borderRadius: 12, padding: [10, 12],
        extraCssText: "box-shadow: 0 0 0 1px var(--hair), 0 12px 32px -12px rgba(0,0,0,.25);",
        textStyle: { color: css("--ink"), fontFamily: FONT, fontSize: 12 } };
    },

    // Hero: every lead from raw import to its current outcome, counted in leads throughout.
    drawFlow() {
      const el = this.$refs.flow;
      if (!el) return;
      const narrow = el.clientWidth < 640;
      const tone = {
        "Won deal": css("--good"), "Replied": css("--good"),
        "Invalid, dropped": css("--muted-mark"), "Duplicate, merged": css("--muted-mark"),
        "No reply yet": css("--muted-mark"), "Tier C: nurture": css("--muted-mark"),
      };
      const ch = echarts.init(el, null, { renderer: "svg" });
      ch.setOption({
        animationDuration: 700,
        tooltip: { trigger: "item", ...this.tooltipBase(),
          formatter: (p) => p.dataType === "edge"
            ? `${p.data.source} → ${p.data.target}<br><b>${p.data.value}</b> leads`
            : `<b>${p.name}</b><br>${p.value} leads` },
        series: [{
          type: "sankey", left: narrow ? 6 : 10, right: narrow ? 96 : 140, top: 10, bottom: 10,
          nodeWidth: 6, nodeGap: narrow ? 12 : 20, nodeAlign: "left", draggable: false, layoutIterations: 32,
          itemStyle: { borderRadius: 3 },
          label: { color: css("--ink"), fontSize: narrow ? 10.5 : 12.5, fontFamily: FONT, distance: 10,
            textBorderColor: css("--panel"), textBorderWidth: 3,
            formatter: (p) => `${p.name}   ${p.value}` },
          levels: narrow ? [{ depth: 1, label: { show: false } }, { depth: 2, label: { show: false } }] : [],
          lineStyle: { color: "target", opacity: 0.16, curveness: 0.55 },
          emphasis: { focus: "adjacency", lineStyle: { opacity: 0.4 } },
          data: this.d.flow.nodes.map((n) => ({ name: n, itemStyle: { color: tone[n] || css("--accent"), borderWidth: 0 } })),
          links: this.d.flow.links,
        }],
      });
      this.charts.push(ch);
    },

    drawRevenue() {
      const el = this.$refs.revenue;
      if (!el || this.revView !== "compare") return;
      const rows = this.d.revenue;
      const ch = echarts.init(el, null, { renderer: "svg" });
      const series = (name, key, color, area) => ({
        name, type: "line", data: rows.map((r) => r[key]), symbol: "circle", symbolSize: 8, showSymbol: false,
        lineStyle: { width: 2, color }, itemStyle: { color, borderColor: css("--panel"), borderWidth: 2 },
        areaStyle: area ? { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
          { offset: 0, color: color + "33" }, { offset: 1, color: color + "00" }]) } : undefined,
        emphasis: { focus: "none" },
      });
      ch.setOption({
        animationDuration: 800,
        grid: { left: 52, right: 12, top: 14, bottom: 26 },
        tooltip: { trigger: "axis", ...this.tooltipBase(),
          axisPointer: { type: "line", lineStyle: { color: css("--ink-3"), type: [3, 4] } },
          valueFormatter: (v) => usd(v) },
        xAxis: { type: "category", boundaryGap: false, data: rows.map((r) => r.label),
          axisLine: { show: false }, axisTick: { show: false },
          axisLabel: { color: css("--ink-3"), fontSize: 11, hideOverlap: true, fontFamily: FONT, margin: 12 } },
        yAxis: { type: "value", splitNumber: 4,
          axisLabel: { color: css("--ink-3"), fontSize: 11, fontFamily: FONT, formatter: (v) => usd(v, true) },
          splitLine: { lineStyle: { color: css("--hair"), type: [2, 4] } } },
        series: [series("Bookings", "bookings", css("--series-1"), true),
                 series("Billed", "billed_revenue", css("--series-2"), false)],
      });
      this.charts.push(ch);
    },

    usd,
    pct(v, dgt = 1) { return v == null ? "–" : (v * 100).toFixed(dgt) + "%"; },
    n(v) { return v == null ? "–" : Number(v).toLocaleString("en-US"); },
    w(v, max, scale = 100) { return max ? Math.max(1, (scale * v) / max) : 0; },
  };
};

window.Alpine = Alpine;
Alpine.start();
