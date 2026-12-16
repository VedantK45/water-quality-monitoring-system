export type Session = { token: string; email: string };

let session: Session | null = null;
let refreshing: Promise<boolean> | null = null;
let changed = (_s: Session | null) => {};

export const subscribe = (fn: typeof changed) => {
  changed = fn;
};

export function setSession(value: Session | null) {
  session = value;
  changed(value);
}

export async function restore(): Promise<boolean> {
  if (!refreshing) {
    refreshing = (async () => {
      const r = await fetch("/api/v1/auth/refresh", { method: "POST" });
      setSession(r.ok ? await r.json() : null);
      return r.ok;
    })().finally(() => {
      refreshing = null;
    });
  }
  return refreshing;
}

async function request(
  path: string,
  method = "GET",
  body?: unknown,
  retry = true,
): Promise<Response> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (session) headers.Authorization = "Bearer " + session.token;

  const r = await fetch("/api/v1" + path, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  if (
    r.status === 401 &&
    retry &&
    !path.startsWith("/auth/") &&
    (await restore())
  ) {
    return request(path, method, body, false);
  }

  if (!r.ok) {
    const error = await r.json().catch(() => ({}));
    throw new Error(
      typeof error.detail === "string"
        ? error.detail
        : `Request failed (${r.status}).`,
    );
  }
  return r;
}

export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  return (await request(path, method, body)).json();
}

export async function reportPdf(id: string): Promise<Blob> {
  return (await request(`/hourly-reports/${encodeURIComponent(id)}/pdf`)).blob();
}

export const parameters = ["tds", "turbidity", "temperature"] as const;
export type Parameter = (typeof parameters)[number];
export type Values = Record<Parameter, number>;

export type Summary = {
  id: string;
  source: string;
  window_start: string;
  window_end: string;
  sample_count: number;
  status: "pending" | "generating" | "failed" | "ready";
  generated_at: string | null;
  error: string | null;
};

export type HourlyStatistics = Record<
  Parameter,
  {
    average: number;
    minimum: number;
    maximum: number;
    standard_deviation: number;
  }
>;

export type HourlyAssessment = {
  summary: string;
  observations: string[];
  recommendations: string[];
  follow_up: string;
};

export type HourlyReport = Summary & {
  statistics: HourlyStatistics | null;
  report: HourlyAssessment | null;
  model: string | null;
};

export type HourlyReportPage = {
  total: number;
  page: number;
  items: Summary[];
};

export type Reading = Values & {
  id: string;
  sample_id: string;
  measured_at: string;
  generated_at: string | null;
  status: "pending" | "failed" | "ready" | "legacy";
  error: string | null;
  model: string | null;
  report: {
    summary: string;
    observations: string[];
    follow_up: string;
  } | null;
};

export type Dashboard = {
  latest: Reading | null;
  trend: (Values & { measured_at: string })[];
  next_fetch: string | null;
  fetch_error: string | null;
  pull_enabled: boolean;
};

export function stamp(s: string | null) {
  return s
    ? new Intl.DateTimeFormat("en-IN", {
        timeZone: "Asia/Kolkata",
        day: "2-digit",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: true,
      }).format(new Date(s)) + " IST"
    : "—";
}
