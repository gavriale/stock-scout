// The one place the UI talks to the backend. Types mirror app/schemas/*.py.

export type ToolCall = {
  name: string;
  args: Record<string, unknown>;
  ok: boolean | null; // null: the model asked for it but the step limit stopped it first
};

export type AskResponse = {
  status: "ok" | "max_steps" | "model_error";
  answer: string;
  error: string | null;
  run_id: string;
  model_calls: number;
  input_tokens: number;
  output_tokens: number;
  tool_calls: ToolCall[];
};

export type Citation = {
  kind: "filing_chunk" | "xbrl_fact";
  label: string;
  excerpt: string | null;
  metric: string | null;
  period_end: string | null;
};

export type BriefItem = { text: string; citations: Citation[] };

export type BriefSection = {
  id: string;
  title: string;
  status: "supported" | "not_supported";
  items: BriefItem[];
  reason: string | null;
  gaps: string[];
  dropped_claims: number;
};

export type Brief = {
  ticker: string;
  accession_number: string;
  filing_date: string;
  generator: string;
  disclaimer: string;
  data_notice: string;
  sections: BriefSection[];
  cached: boolean;
  generated_at: string | null;
  input_tokens: number;
  output_tokens: number;
};

export type ProfileStep = { code: "screen" | "filing" | "financials" | "brief"; text: string };

export type ProfileStatus = {
  ticker: string;
  name: string;
  state: "stored" | "missing";
  brief: Brief | null;
  steps_needed: ProfileStep[];
  generator: string;
  estimated_input_tokens: number;
  estimated_output_tokens: number;
};

export type ProfileBuilt = { steps_run: ProfileStep[]; brief: Brief };

export type CompanyListItem = {
  ticker: string;
  name: string;
  themes: string[];
  brief_stored: boolean;
};

export type Theme = { id: number; slug: string; name: string };

export type ScreenRow = {
  ticker: string;
  name: string;
  score: number;
  status: string; // "active" or "rejected"
  computed_at: string;
};

export type LatestScreen = { theme: string; results: ScreenRow[] };

// The valuation report as a document (app/schemas/valuation.py): steps made of blocks, blocks made
// of text lines and tables. Cells and lines arrive already formatted.
export type ReportTable = { header: string[]; rows: string[][]; title: string | null; note: string | null };

export type ReportBlock = {
  id: string;
  title: string;
  what_we_do: string;
  why: string;
  formula: string | null;
  substitution: string[];
  results: Record<string, unknown>;
  transition: string;
  headline: string | null;
  what_it_means: string | null;
  pitfall: string | null;
  tables: ReportTable[];
  bullets: string[];
};

export type ReportStep = {
  id: string;
  title: string;
  blocks: ReportBlock[];
  tables: ReportTable[];
  bullets: string[];
  paragraph: string | null;
  transition: string | null;
};

export type ValuationReport = {
  ticker: string;
  company_name: string;
  as_of: string;
  opening: {
    bottom_line: string;
    flow: string;
    about: string | null;
    disclaimer: string;
    disclosure: string | null;
  };
  steps: ReportStep[];
  glossary: string[][];
  sources: string[];
  notes: string[];
  stages_built: string[];
};

/** What a person can set when building the report: assumption overrides by ID, a price. */
export type ValuationRequest = {
  price?: number;
  overrides?: Record<string, { value: number; reason?: string }>;
};

/** A failed request, with a message that is safe to show the person. */
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

// The backend reports errors as {"error": {"type": ..., "message": ...}}.
async function errorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body?.error?.message === "string") return body.error.message;
    if (typeof body?.detail === "string") return body.detail;
  } catch {
    // not JSON: fall through
  }
  return `The server answered ${response.status}.`;
}

async function request<T>(
  method: "GET" | "POST",
  path: string,
  apiKey: string,
  body?: unknown,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers: { "Content-Type": "application/json", "X-API-Key": apiKey },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Could not reach the server. Is it running?", 0);
  }
  if (response.status === 401 || response.status === 403) {
    throw new ApiError("The server rejected the API key.", response.status);
  }
  if (!response.ok) {
    throw new ApiError(await errorMessage(response), response.status);
  }
  return (await response.json()) as T;
}

export const askAgent = (question: string, apiKey: string) =>
  request<AskResponse>("POST", "/agent/ask", apiKey, { question });

export const listCompanies = (apiKey: string) =>
  request<CompanyListItem[]>("GET", "/companies", apiKey);

/** Free: is a brief stored for this company, and if not, what would building one involve? */
export const getProfile = (ticker: string, apiKey: string) =>
  request<ProfileStatus>("GET", `/companies/${encodeURIComponent(ticker)}/profile`, apiKey);

/** Builds whatever is missing and returns the brief. Costs model tokens only if none is stored. */
export const buildProfile = (ticker: string, apiKey: string) =>
  request<ProfileBuilt>("POST", `/companies/${encodeURIComponent(ticker)}/profile`, apiKey);

/** The valuation report. No model call: arithmetic on SEC's numbers and the price. */
export const getValuation = (
  ticker: string,
  apiKey: string,
  mode: "full" | "short",
  body: ValuationRequest = {},
) =>
  request<ValuationReport>(
    "POST",
    `/companies/${encodeURIComponent(ticker)}/valuation?mode=${mode}`,
    apiKey,
    body,
  );

/** The same report as Markdown text, for saving. */
export async function getValuationMarkdown(
  ticker: string,
  apiKey: string,
  mode: "full" | "short",
  body: ValuationRequest = {},
): Promise<string> {
  let response: Response;
  try {
    response = await fetch(
      `/companies/${encodeURIComponent(ticker)}/valuation?format=markdown&mode=${mode}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-API-Key": apiKey },
        body: JSON.stringify(body),
      },
    );
  } catch {
    throw new ApiError("Could not reach the server. Is it running?", 0);
  }
  if (response.status === 401 || response.status === 403) {
    throw new ApiError("The server rejected the API key.", response.status);
  }
  if (!response.ok) throw new ApiError(await errorMessage(response), response.status);
  return response.text();
}

export const listThemes = (apiKey: string) =>
  request<{ items: Theme[] }>("GET", "/themes", apiKey).then((page) => page.items);

/** The stored results of the theme's latest screen. Does not run a screen. */
export const latestScreen = (slug: string, apiKey: string) =>
  request<LatestScreen>("GET", `/themes/${encodeURIComponent(slug)}/screen/latest`, apiKey);
