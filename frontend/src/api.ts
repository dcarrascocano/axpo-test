import type {
  QueryParams,
  RefreshResponse,
  WeatherResponse,
} from "./types";

interface ApiErrorPayload {
  error?: {
    code?: string;
    message?: string;
    details?: Array<{
      location?: string[];
      message?: string;
      type?: string;
    }>;
  };
}

async function extractErrorMessage(response: Response): Promise<string> {
  try {
    const payload = (await response.json()) as ApiErrorPayload;
    const error = payload.error;
    if (!error) {
      return `HTTP ${response.status}`;
    }
    const base = `${error.code ?? "error"}: ${error.message ?? "Request failed"}`;
    if (error.details && error.details.length > 0) {
      const details = error.details
        .map((detail) => {
          const location = detail.location?.join(".") ?? "";
          return location ? `${location}: ${detail.message ?? ""}` : detail.message ?? "";
        })
        .join("; ");
      return `${base} (${details})`;
    }
    return base;
  } catch {
    return `HTTP ${response.status} ${response.statusText}`;
  }
}

export async function fetchWeather(
  query: QueryParams,
): Promise<WeatherResponse> {
  const params = new URLSearchParams();
  params.set("start", query.start);
  params.set("end", query.end);
  for (const station of query.stations) {
    params.append("station", station);
  }
  params.set("aggregation", query.aggregation);
  for (const field of query.fields) {
    params.append("fields", field);
  }
  const response = await fetch(`/weather?${params.toString()}`);
  if (!response.ok) {
    throw new Error(await extractErrorMessage(response));
  }
  return (await response.json()) as WeatherResponse;
}

export async function triggerRefresh(): Promise<RefreshResponse> {
  const response = await fetch("/weather/refresh", { method: "POST" });
  if (!response.ok) {
    throw new Error(await extractErrorMessage(response));
  }
  return (await response.json()) as RefreshResponse;
}
