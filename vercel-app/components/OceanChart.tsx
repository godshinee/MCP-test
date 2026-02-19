"use client";

import dynamic from "next/dynamic";
import { Component, type ErrorInfo, type ReactNode } from "react";

const Plot = dynamic(() => import("react-plotly.js"), {
  ssr: false,
  loading: () => (
    <div className="flex h-[500px] items-center justify-center text-gray-400">
      차트 로딩 중...
    </div>
  ),
});

// Error boundary to catch Plotly rendering errors
class ChartErrorBoundary extends Component<
  { children: ReactNode },
  { error: string | null }
> {
  constructor(props: { children: ReactNode }) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error: Error) {
    return { error: error.message };
  }
  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("OceanChart error:", error, info);
  }
  render() {
    if (this.state.error) {
      return (
        <div className="flex h-[500px] items-center justify-center rounded-lg border border-red-200 bg-red-50 text-sm text-red-600">
          차트 렌더링 오류: {this.state.error}
        </div>
      );
    }
    return this.props.children;
  }
}

export interface Trace {
  x: string[];
  y: (number | null)[];
  name: string;
  color: string;
  dash?: string;
  width?: number;
  yaxis?: string;
  mode?: string;
  shape?: string;
  markerSymbol?: string;
  markerSize?: number;
}

export interface ErrorBand {
  x: string[];
  center: number[];
  errors: number[];
  color: string;
  name?: string;
  showLegend?: boolean;
}

export interface VRect {
  x0: string;
  x1: string;
  fillcolor: string;
}

interface OceanChartProps {
  traces: Trace[];
  yTitle: string;
  y2Title?: string;
  height?: number;
  nowLine?: string;
  errorBands?: ErrorBand[];
  vrects?: VRect[];
  xRange?: [string, string];
}

export default function OceanChart({
  traces,
  yTitle,
  y2Title,
  height = 500,
  nowLine,
  errorBands,
  vrects,
  xRange,
}: OceanChartProps) {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const plotTraces: any[] = traces.map((t) => {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const trace: any = {
      x: t.x,
      y: t.y,
      name: t.name,
      type: "scatter",
      mode: t.mode ?? "lines",
      line: {
        color: t.color,
        width: t.width ?? 2,
        dash: t.dash,
        shape: t.shape,
      },
      yaxis: t.yaxis ?? "y",
      connectgaps: false,
    };
    if (t.markerSymbol) {
      trace.marker = {
        size: t.markerSize ?? 6,
        symbol: t.markerSymbol,
        line: { width: 2, color: t.color },
      };
    }
    return trace;
  });

  // Add error bands
  if (errorBands) {
    for (const band of errorBands) {
      const upper = band.center.map((c, i) => c + band.errors[i]);
      const lower = band.center.map((c, i) => c - band.errors[i]);

      plotTraces.push({
        x: band.x,
        y: upper,
        type: "scatter",
        mode: "lines",
        line: { width: 0 },
        showlegend: false,
        hoverinfo: "skip",
      });
      plotTraces.push({
        x: band.x,
        y: lower,
        type: "scatter",
        mode: "lines",
        line: { width: 0 },
        fill: "tonexty",
        fillcolor: band.color,
        name: band.name ? `\u00b1RMSE ${band.name}` : "\u00b1RMSE",
        showlegend: band.showLegend ?? false,
        hoverinfo: "skip",
      });
    }
  }

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const shapes: any[] = [];
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const annotations: any[] = [];

  // Add vrect background regions
  if (vrects) {
    for (const vr of vrects) {
      shapes.push({
        type: "rect",
        x0: vr.x0,
        x1: vr.x1,
        y0: 0,
        y1: 1,
        xref: "x",
        yref: "paper",
        fillcolor: vr.fillcolor,
        line: { width: 0 },
        layer: "below",
      });
    }
  }

  if (nowLine) {
    shapes.push({
      type: "line",
      x0: nowLine,
      x1: nowLine,
      y0: 0,
      y1: 1,
      xref: "x",
      yref: "paper",
      line: { color: "rgba(127,140,141,0.4)", width: 1.5, dash: "dot" },
    });
    annotations.push({
      x: nowLine,
      y: 1,
      yref: "paper",
      text: "\ud604\uc7ac",
      showarrow: false,
      font: { color: "rgba(127,140,141,0.6)", size: 10 },
      xanchor: "right",
      yanchor: "bottom",
    });
  }

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const layout: Record<string, any> = {
    height,
    margin: { l: 50, r: y2Title ? 60 : 30, t: 30, b: 40 },
    yaxis: { title: yTitle },
    legend: {
      orientation: "h",
      yanchor: "bottom",
      y: 1.02,
      xanchor: "right",
      x: 1,
    },
    hovermode: "x unified",
    shapes,
    annotations,
    paper_bgcolor: "transparent",
    plot_bgcolor: "transparent",
    xaxis: {
      gridcolor: "rgba(0,0,0,0.06)",
      showspikes: true,
      spikemode: "across",
      spikesnap: "cursor",
      spikethickness: 1.5,
      spikecolor: "#7f8c8d",
      spikedash: "dash",
      ...(xRange ? { range: xRange, autorange: false } : {}),
    },
    spikedistance: -1,
  };

  if (y2Title) {
    layout.yaxis2 = {
      title: y2Title,
      overlaying: "y",
      side: "right",
    };
  }

  return (
    <ChartErrorBoundary>
      <div className="w-full">
        <Plot
          data={plotTraces}
          layout={layout}
          config={{
            responsive: true,
            displayModeBar: true,
            modeBarButtonsToInclude: [
              "zoom2d",
              "pan2d",
              "zoomIn2d",
              "zoomOut2d",
              "autoScale2d",
              "resetScale2d",
            ],
            modeBarButtonsToRemove: [
              "select2d",
              "lasso2d",
              "toImage",
              "sendDataToCloud",
              "hoverClosestCartesian",
              "hoverCompareCartesian",
              "toggleSpikelines",
            ],
            displaylogo: false,
          }}
          useResizeHandler
          style={{ width: "100%", height }}
        />
      </div>
    </ChartErrorBoundary>
  );
}
