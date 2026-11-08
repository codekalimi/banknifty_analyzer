import { BarChart, CandlestickChart, LineChart, ScatterChart } from "echarts/charts";
import {
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
} from "echarts/components";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useMemo, useRef, useState } from "react";
import type { Bar, BuildUp, FlowRow, ChainRow, LiveBlock } from "../api";
import { n0, parseLocal } from "../format";

echarts.use([
  CandlestickChart,
  BarChart,
  LineChart,
  ScatterChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  MarkLineComponent,
  DataZoomComponent,
  CanvasRenderer,
]);

export interface Colors {
  ink: string;
  ink2: string;
  muted: string;
  grid: string;
  border: string;
  surface: string;
  up: string;
  down: string;
  blue: string;
  grey: string;
  upSoft: string;
  downSoft: string;
}

function readColors(): Colors {
  const cs = getComputedStyle(document.documentElement);
  const v = (n: string) => cs.getPropertyValue(n).trim();
  return {
    ink: v("--ink"),
    ink2: v("--ink-2"),
    muted: v("--muted"),
    grid: v("--grid"),
    border: v("--border"),
    surface: v("--surface"),
    up: v("--up"),
    down: v("--down"),
    blue: v("--blue"),
    grey: v("--grey"),
    upSoft: v("--up-soft"),
    downSoft: v("--down-soft"),
  };
}

/** Theme colours, re-read when the system theme or the page's theme switch changes. */
export function useColors(): Colors {
  const [c, setC] = useState(readColors);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const update = () => setC(readColors());
    mq.addEventListener("change", update);
    const mo = new MutationObserver(update);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => {
      mq.removeEventListener("change", update);
      mo.disconnect();
    };
  }, []);
  return c;
}

export const BU_COLOR = (c: Colors): Record<BuildUp, string> => ({
  long_build: c.up,
  short_cover: c.upSoft,
  short_build: c.down,
  long_unwind: c.downSoft,
  neutral: c.grey,
});

export const ROLE_COLOR = (c: Colors): Record<string, string> => ({
  support: c.up,
  target: c.up,
  resistance: c.down,
  operator: c.blue,
  gap: c.grey,
  invalidation: c.grey,
});

function EChart({ option, height }: { option: EChartsCoreOption; height: number }) {
  const el = useRef<HTMLDivElement>(null);
  const inst = useRef<echarts.ECharts | null>(null);
  useEffect(() => {
    if (!el.current) return;
    inst.current = echarts.init(el.current, undefined, { renderer: "canvas" });
    const ro = new ResizeObserver(() => inst.current?.resize());
    ro.observe(el.current);
    return () => {
      ro.disconnect();
      inst.current?.dispose();
    };
  }, []);
  useEffect(() => {
    inst.current?.setOption({ textStyle: { fontFamily: MONO }, backgroundColor: "transparent", ...option }, true);
  }, [option]);
  return <div ref={el} style={{ width: "100%", height }} />;
}

const MONO = 'ui-monospace, "SF Mono", "JetBrains Mono", Menlo, monospace';

const axisCommon = (c: Colors) => ({
  axisLine: { lineStyle: { color: c.border } },
  axisTick: { show: false },
  axisLabel: { color: c.muted, fontSize: 11 },
  splitLine: { lineStyle: { color: c.grid } },
});

const tooltipCommon = (c: Colors) => ({
  backgroundColor: c.surface,
  borderColor: c.border,
  textStyle: { color: c.ink, fontSize: 12 },
  padding: [6, 10],
  extraCssText: "box-shadow: 0 6px 18px rgba(0,0,0,.25); border-radius: 4px;",
});

const two = (x: number) => String(x).padStart(2, "0");
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

export interface HLine {
  price: number;
  color: string;
  label: string;
  dashed?: boolean;
}

export interface Marker {
  time: string;
  price: number;
  label: string;
}

/** 5-minute candles on a gap-free axis, with horizontal levels and entry/exit markers. */
export function CandleChart(props: { bars: Bar[]; lines?: HLine[]; markers?: Marker[]; multiDay?: boolean; height?: number }) {
  const c = useColors();
  const option = useMemo<EChartsCoreOption>(() => {
    const cats = props.bars.map((b) => {
      const d = parseLocal(b.t);
      const t = `${two(d.getHours())}:${two(d.getMinutes())}`;
      return props.multiDay ? `${DAYS[d.getDay()]} ${t}` : t;
    });
    const lo = Math.min(...props.bars.map((b) => b.l));
    const hi = Math.max(...props.bars.map((b) => b.h));
    const pad = (hi - lo) * 0.6;
    const lines = (props.lines ?? [])
      .filter((l) => l.price >= lo - pad && l.price <= hi + pad)
      .sort((a, b) => a.price - b.price);
    // Labels of lines close together alternate above and below their line so they don't overlap.
    const near = (hi - lo) * 0.04;
    const labelPos = lines.map((l, i) => (i > 0 && l.price - lines[i - 1].price < near && i % 2 ? "insideEndTop" : "insideEndBottom"));
    const markerData = (props.markers ?? [])
      .map((m) => {
        const i = props.bars.findIndex((b) => b.t === m.time);
        return i < 0 ? null : { value: [cats[i], m.price], name: m.label };
      })
      .filter(Boolean);
    return {
      animation: false,
      grid: { left: 8, right: 8, top: 16, bottom: 28, containLabel: true },
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "cross", lineStyle: { color: c.muted, type: "dashed" }, label: { backgroundColor: c.blue, fontFamily: MONO } },
        ...tooltipCommon(c),
        formatter: (ps: Array<{ seriesType: string; dataIndex: number }>) => {
          const p = ps.find((x) => x.seriesType === "candlestick");
          if (!p) return "";
          const b = props.bars[p.dataIndex];
          return `<b>${cats[p.dataIndex]}</b><br/>Open ${n0(b.o)}<br/>High ${n0(b.h)}<br/>Low ${n0(b.l)}<br/>Close ${n0(b.c)}`;
        },
      },
      xAxis: { type: "category", data: cats, boundaryGap: true, ...axisCommon(c), splitLine: { show: false } },
      yAxis: {
        scale: true,
        position: "right",
        ...axisCommon(c),
        min: Math.floor(Math.min(lo, ...lines.map((l) => l.price)) - (hi - lo) * 0.03),
        max: Math.ceil(Math.max(hi, ...lines.map((l) => l.price)) + (hi - lo) * 0.03),
        axisLabel: { color: c.muted, fontSize: 11, formatter: (v: number) => n0(v), showMinLabel: false, showMaxLabel: false },
      },
      series: [
        {
          type: "candlestick",
          data: props.bars.map((b) => [b.o, b.c, b.l, b.h]),
          itemStyle: { color: c.up, color0: c.down, borderColor: c.up, borderColor0: c.down },
          markLine: {
            symbol: "none",
            silent: true,
            data: lines.map((l, i) => ({
              yAxis: l.price,
              lineStyle: { color: l.color, type: l.dashed ? "dashed" : "dotted", width: 1.5 },
              label: { formatter: l.label, color: c.ink2, fontSize: 11, position: labelPos[i] },
            })),
          },
        },
        {
          type: "scatter",
          data: markerData,
          symbolSize: 13,
          itemStyle: { color: c.blue, borderColor: c.surface, borderWidth: 2 },
          label: { show: true, position: "right", distance: 8, formatter: "{b}", color: c.ink, fontSize: 11, backgroundColor: c.surface, padding: [1, 4] },
          tooltip: { show: false },
        },
      ],
    };
  }, [props.bars, props.lines, props.markers, props.multiDay, c]);
  if (!props.bars.length) return <p className="muted">No candles.</p>;
  return <EChart option={option} height={props.height ?? 480} />;
}

/** Calls and puts per strike (OI, or OI change), with the price marked. */
export function OiBars(props: {
  rows: Array<ChainRow | FlowRow>;
  spot: number;
  keys: [string, string];
  height?: number;
}) {
  const c = useColors();
  const option = useMemo<EChartsCoreOption>(() => {
    const val = (r: ChainRow | FlowRow, k: string) => ((r as unknown as Record<string, number | null>)[k] ?? 0) / 1e5;
    return {
      animation: false,
      grid: { left: 8, right: 12, top: 30, bottom: 24, containLabel: true },
      legend: { top: 0, right: 0, itemWidth: 10, itemHeight: 10, textStyle: { color: c.ink2, fontSize: 12 } },
      tooltip: {
        trigger: "axis",
        ...tooltipCommon(c),
        valueFormatter: (v: number) => `${v.toFixed(2)} lakh`,
      },
      xAxis: {
        type: "category",
        data: props.rows.map((r) => r.strike),
        ...axisCommon(c),
        axisLabel: { color: c.muted, fontSize: 11, formatter: (v: string) => n0(Number(v)) },
        splitLine: { show: false },
      },
      yAxis: { type: "value", name: "lakh", nameTextStyle: { color: c.muted, fontSize: 11 }, ...axisCommon(c) },
      series: [
        {
          name: "Calls",
          type: "bar",
          data: props.rows.map((r) => val(r, props.keys[0])),
          itemStyle: { color: c.down, borderRadius: [3, 3, 0, 0] },
          barGap: "10%",
          markLine: {
            symbol: "none",
            silent: true,
            lineStyle: { color: c.grey, type: "dashed" },
            label: { formatter: `close ${n0(props.spot)}`, color: c.ink2, fontSize: 11 },
            data: [{ xAxis: String(nearest(props.rows.map((r) => r.strike), props.spot)) }],
          },
        },
        {
          name: "Puts",
          type: "bar",
          data: props.rows.map((r) => val(r, props.keys[1])),
          itemStyle: { color: c.up, borderRadius: [3, 3, 0, 0] },
        },
      ],
    };
  }, [props.rows, props.spot, props.keys, c]);
  if (!props.rows.length) return <p className="muted">No option data.</p>;
  return <EChart option={option} height={props.height ?? 300} />;
}

function nearest(xs: number[], v: number) {
  return xs.reduce((best, x) => (Math.abs(x - v) < Math.abs(best - v) ? x : best), xs[0]);
}

/** Futures price (top) and OI change per block, coloured by build-up (bottom). */
export function LiveChart({ price, blocks, height = 470 }: { price: Array<{ t: string; c: number }>; blocks: LiveBlock[]; height?: number }) {
  const c = useColors();
  const option = useMemo<EChartsCoreOption>(() => {
    const colors = BU_COLOR(c);
    const ts = (s: string) => parseLocal(s).getTime();
    return {
      animation: false,
      axisPointer: { link: [{ xAxisIndex: "all" }] },
      grid: [
        { left: 8, right: 16, top: 12, height: "52%", containLabel: true },
        { left: 8, right: 16, top: "66%", bottom: 24, containLabel: true },
      ],
      tooltip: { trigger: "axis", ...tooltipCommon(c) },
      xAxis: [0, 1].map((i) => ({
        type: "time",
        gridIndex: i,
        ...axisCommon(c),
        splitLine: { show: false },
        axisLabel: { show: i === 1, color: c.muted, fontSize: 11, formatter: "{HH}:{mm}" },
      })),
      yAxis: [
        { gridIndex: 0, scale: true, ...axisCommon(c), axisLabel: { color: c.muted, fontSize: 11, formatter: (v: number) => n0(v) } },
        {
          gridIndex: 1,
          name: "OI change (thousand units)",
          nameTextStyle: { color: c.muted, fontSize: 11, align: "left", padding: [0, 0, 0, -4] },
          ...axisCommon(c),
          axisLabel: { color: c.muted, fontSize: 11, formatter: (v: number) => `${v}` },
        },
      ],
      series: [
        {
          name: "Futures price",
          type: "line",
          showSymbol: false,
          data: price.map((p) => [ts(p.t) + 5 * 60_000, p.c]),
          lineStyle: { color: c.blue, width: 2 },
          itemStyle: { color: c.blue },
          tooltip: { valueFormatter: (v: number) => n0(v) },
        },
        {
          name: "OI change",
          type: "bar",
          xAxisIndex: 1,
          yAxisIndex: 1,
          barWidth: "90%",
          data: blocks.map((b) => ({
            value: [(ts(b.start) + ts(b.end)) / 2, Math.round(b.oi_change / 100) / 10],
            itemStyle: { color: colors[b.build_up], borderRadius: 2 },
            label: b.label,
          })),
          tooltip: {
            valueFormatter: (v: number) => `${v > 0 ? "+" : ""}${v}k`,
          },
        },
      ],
    };
  }, [price, blocks, c]);
  return <EChart option={option} height={height} />;
}

/** Cumulative points per plan source, with end labels. */
export function CumChart({ series, height = 340 }: { series: Array<{ name: string; color: "blue" | "grey"; points: Array<[string, number]> }>; height?: number }) {
  const c = useColors();
  const option = useMemo<EChartsCoreOption>(
    () => ({
      animation: false,
      grid: { left: 8, right: 130, top: 30, bottom: 24, containLabel: true },
      legend: { top: 0, left: 0, textStyle: { color: c.ink2, fontSize: 12 } },
      tooltip: { trigger: "axis", ...tooltipCommon(c), valueFormatter: (v: number) => `${v > 0 ? "+" : ""}${n0(v)} pts` },
      xAxis: { type: "time", ...axisCommon(c), splitLine: { show: false } },
      yAxis: { type: "value", ...axisCommon(c), axisLabel: { color: c.muted, fontSize: 11, formatter: (v: number) => (v > 0 ? "+" : "") + n0(v) } },
      series: series.map((s) => ({
        name: s.name,
        type: "line",
        data: s.points.map(([d, v]) => [parseLocal(d).getTime(), v]),
        lineStyle: { width: 2, color: s.color === "blue" ? c.blue : c.grey },
        itemStyle: { color: s.color === "blue" ? c.blue : c.grey, borderColor: c.surface, borderWidth: 2 },
        showSymbol: s.points.length <= 20,
        symbolSize: 6,
        endLabel: {
          show: true,
          color: c.ink2,
          fontSize: 12,
          formatter: (p: { value: [number, number] }) => `${s.name} ${p.value[1] > 0 ? "+" : ""}${n0(p.value[1])}`,
        },
        markLine: { symbol: "none", silent: true, lineStyle: { color: c.grey, type: "solid", width: 1 }, label: { show: false }, data: [{ yAxis: 0 }] },
      })),
    }),
    [series, c],
  );
  return <EChart option={option} height={height} />;
}
