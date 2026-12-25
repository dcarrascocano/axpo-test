export type Aggregation = "none" | "hourly" | "daily" | "monthly";

export type WeatherField = "temperature" | "pressure" | "wind_speed";

export interface WeatherRecord {
  datetime: string;
  temperature?: number | null;
  pressure?: number | null;
  wind_speed?: number | null;
}

export interface StationError {
  code: string;
  message: string;
}

export interface StationResult {
  station: string;
  data: WeatherRecord[];
  error?: StationError;
}

export interface WeatherResponse {
  aggregation: Aggregation;
  results: StationResult[];
}

export interface RefreshResponse {
  status: "completed" | "skipped";
  refreshed_blocks: number;
  failed_blocks: number;
  lookback_days: number;
  stations: string[];
}

export interface QueryParams {
  start: string;
  end: string;
  stations: string[];
  aggregation: Aggregation;
  fields: WeatherField[];
}

export interface StationOption {
  id: string;
  label: string;
}

export const ALL_FIELDS: WeatherField[] = [
  "temperature",
  "pressure",
  "wind_speed",
];

export const STATION_OPTIONS: StationOption[] = [
  { id: "89064", label: "Juan Carlos I (JCI)" },
  { id: "89070", label: "Gabriel de Castilla (GdC)" },
];

export const FIELD_LABELS: Record<WeatherField, string> = {
  temperature: "Temperature (°C)",
  pressure: "Pressure (hPa)",
  wind_speed: "Wind speed (m/s)",
};

export const FIELD_COLORS: Record<WeatherField, string> = {
  temperature: "#dc2626",
  pressure: "#2563eb",
  wind_speed: "#0f766e",
};

export const AGGREGATION_OPTIONS: Aggregation[] = [
  "none",
  "hourly",
  "daily",
  "monthly",
];

export const INITIAL_QUERY: QueryParams = {
  start: "2025-01-15T00:00:00",
  end: "2025-01-16T00:00:00",
  stations: ["89064", "89070"],
  aggregation: "hourly",
  fields: [...ALL_FIELDS],
};
