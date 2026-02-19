declare module "react-plotly.js" {
  import { Component } from "react";

  interface PlotParams {
    data: Array<Record<string, unknown>>;
    layout?: Record<string, unknown>;
    config?: Record<string, unknown>;
    style?: React.CSSProperties;
    useResizeHandler?: boolean;
    onInitialized?: (figure: unknown) => void;
    onUpdate?: (figure: unknown) => void;
  }

  class Plot extends Component<PlotParams> {}
  export default Plot;
}
