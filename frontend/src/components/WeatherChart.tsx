import {
  FIELD_COLORS,
  FIELD_LABELS,
  type WeatherField,
  type WeatherRecord,
} from "../types";

interface WeatherChartProps {
  records: WeatherRecord[];
  fields: WeatherField[];
}

interface WeatherFieldPanelProps {
  field: WeatherField;
  records: WeatherRecord[];
}

const WIDTH = 760;
const HEIGHT = 170;
const PADDING = { top: 14, right: 16, bottom: 30, left: 48 };
const PLOT_WIDTH = WIDTH - PADDING.left - PADDING.right;
const PLOT_HEIGHT = HEIGHT - PADDING.top - PADDING.bottom;

function isFiniteNumber(value: number | null | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function formatAxisValue(value: number): string {
  if (Math.abs(value) >= 100) {
    return value.toFixed(0);
  }
  return value.toFixed(1);
}

function formatTimestamp(isoTimestamp: string): string {
  return isoTimestamp.replace("T", " ").slice(5, 16);
}

function WeatherFieldPanel({ field, records }: WeatherFieldPanelProps) {
  const values = records
    .map((record) => record[field])
    .filter((value): value is number => isFiniteNumber(value));
  if (values.length === 0) {
    return null;
  }

  const minValue = Math.min(...values);
  const maxValue = Math.max(...values);
  const valueSpan = maxValue - minValue || Math.max(Math.abs(maxValue), 1);
  const yMin = minValue - valueSpan * 0.08;
  const yMax = maxValue + valueSpan * 0.08;

  const timestamps = records.map((record) => Date.parse(record.datetime));
  const minTime = Math.min(...timestamps);
  const maxTime = Math.max(...timestamps);
  const useTimeAxis = maxTime > minTime;
  const color = FIELD_COLORS[field];

  const xForIndex = (index: number): number => {
    if (records.length === 1) {
      return PADDING.left + PLOT_WIDTH / 2;
    }
    if (useTimeAxis) {
      const ratio = (timestamps[index] - minTime) / (maxTime - minTime);
      return PADDING.left + ratio * PLOT_WIDTH;
    }
    return PADDING.left + (index / (records.length - 1)) * PLOT_WIDTH;
  };

  const yForValue = (value: number): number => {
    const ratio = (value - yMin) / (yMax - yMin);
    return PADDING.top + (1 - ratio) * PLOT_HEIGHT;
  };

  const gridLines = [0, 1, 2].map((step) => {
    const ratio = step / 2;
    return {
      y: PADDING.top + ratio * PLOT_HEIGHT,
      value: yMax - ratio * (yMax - yMin),
    };
  });

  const tickIndices = Array.from(
    new Set([0, Math.floor((records.length - 1) / 2), records.length - 1]),
  ).filter((index) => index >= 0 && index < records.length);

  let path = "";
  let penDown = false;
  records.forEach((record, index) => {
    const value = record[field];
    if (!isFiniteNumber(value)) {
      penDown = false;
      return;
    }
    const x = xForIndex(index);
    const y = yForValue(value);
    path += `${penDown ? "L" : "M"} ${x.toFixed(2)} ${y.toFixed(2)} `;
    penDown = true;
  });

  return (
    <div className="chart-panel">
      <div className="chart-panel-header">
        <span className="legend-item">
          <span className="legend-dot" style={{ backgroundColor: color }} />
          {FIELD_LABELS[field]}
        </span>
        <span className="chart-range">
          {formatAxisValue(minValue)} … {formatAxisValue(maxValue)}
        </span>
      </div>
      <svg
        className="chart-svg"
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={`${FIELD_LABELS[field]} time series`}
      >
        {gridLines.map((line, index) => (
          <g key={index}>
            <line
              x1={PADDING.left}
              x2={WIDTH - PADDING.right}
              y1={line.y}
              y2={line.y}
              className="chart-grid-line"
            />
            <text
              x={PADDING.left - 8}
              y={line.y + 4}
              textAnchor="end"
              className="chart-axis-label"
            >
              {formatAxisValue(line.value)}
            </text>
          </g>
        ))}

        {tickIndices.map((index) => (
          <text
            key={index}
            x={xForIndex(index)}
            y={HEIGHT - 8}
            textAnchor="middle"
            className="chart-axis-label"
          >
            {formatTimestamp(records[index].datetime)}
          </text>
        ))}

        <path
          d={path}
          fill="none"
          stroke={color}
          strokeWidth={2.3}
          strokeLinejoin="round"
          strokeLinecap="round"
        />
        {records.map((record, index) => {
          const value = record[field];
          if (!isFiniteNumber(value)) {
            return null;
          }
          return (
            <circle
              key={index}
              cx={xForIndex(index)}
              cy={yForValue(value)}
              r={2.4}
              fill={color}
            >
              <title>
                {FIELD_LABELS[field]}: {value.toFixed(2)} at {record.datetime}
              </title>
            </circle>
          );
        })}
      </svg>
    </div>
  );
}

export function WeatherChart({ records, fields }: WeatherChartProps) {
  const activeFields = fields.filter((field) =>
    records.some((record) => isFiniteNumber(record[field])),
  );
  if (records.length === 0 || activeFields.length === 0) {
    return (
      <div className="chart-placeholder">
        No numeric data available for the selected fields.
      </div>
    );
  }

  return (
    <div className="chart-wrapper">
      <div className="chart-panels">
        {activeFields.map((field) => (
          <WeatherFieldPanel key={field} field={field} records={records} />
        ))}
      </div>
    </div>
  );
}
