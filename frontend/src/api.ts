// The one place the UI talks to the backend. Types mirror app/schemas/*.py.

export type CompanyListItem = {
  ticker: string;
  name: string;
  themes: string[];
  brief_stored: boolean;
};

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
    author: string | null;
    screen: string | null;
    special: string | null;
    unusual_event: string | null;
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

export const listCompanies = (apiKey: string) =>
  request<CompanyListItem[]>("GET", "/companies", apiKey);

/** A company that has a stored valuation: the newest one, without the report itself. */
export type StoredValuationSummary = {
  ticker: string;
  company_name: string;
  stored_at: string;
  as_of: string;
  ai: boolean;
  customized: boolean;
};

/** The companies with a stored valuation, most recently stored first (the ticker suggestions). */
export const listValuations = (apiKey: string) =>
  request<StoredValuationSummary[]>("GET", "/valuations", apiKey);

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
export const getValuationMarkdown = (
  ticker: string,
  apiKey: string,
  mode: "full" | "short",
  body: ValuationRequest = {},
) =>
  requestText(
    "POST",
    `/companies/${encodeURIComponent(ticker)}/valuation?format=markdown&mode=${mode}`,
    apiKey,
    body,
  );

/** The Markdown of a finished job's report. It reads the stored report: no second model run. */
export const getJobMarkdown = (jobId: string, apiKey: string) =>
  requestText("GET", `/valuation-jobs/${encodeURIComponent(jobId)}/markdown`, apiKey);

async function requestText(
  method: "GET" | "POST",
  path: string,
  apiKey: string,
  body?: unknown,
): Promise<string> {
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
  if (!response.ok) throw new ApiError(await errorMessage(response), response.status);
  return response.text();
}


// The cited brief (app/schemas/brief.py): sections whose every statement carries a citation to a
// 10-K passage (found by retrieval) or to an XBRL figure.
export type BriefCitation = {
  kind: "filing_chunk" | "xbrl_fact";
  label: string;
  excerpt: string | null;
};

export type BriefItem = { text: string; citations: BriefCitation[] };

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
  input_tokens: number;
  output_tokens: number;
};

/** The brief of the latest stored 10-K. With the default extractive generator no model is called. */
export const getBrief = (ticker: string, apiKey: string) =>
  request<Brief>("POST", `/companies/${encodeURIComponent(ticker)}/brief`, apiKey);

/** Download, split, embed and store the latest 10-K and its figures. Safe to repeat. */
export async function ingestFiling(ticker: string, apiKey: string): Promise<void> {
  const path = `/companies/${encodeURIComponent(ticker)}`;
  await request("POST", `${path}/filings/ingest`, apiKey);
  await request("POST", `${path}/financials/ingest`, apiKey);
}

// A report built in the background (app/routers/valuation_jobs.py): poll it for the stage and the
// running cost of the Claude step, then it carries the report.
export type JobStage = { id: string; label: string; state: "done" | "active" | "failed" | "pending" };

export type ValuationJob = {
  id: string;
  ticker: string;
  ai: boolean;
  status: "running" | "done" | "error";
  stage: string;
  stages: JobStage[];
  cost_usd: number;
  budget_usd: number;
  searches: number;
  calls: Record<string, number>;
  elapsed_seconds: number;
  error: string | null;
  /** Today's stored valuation was shown: nothing was built and nothing was spent. */
  reused: boolean;
  stored_at: string | null;
  report: ValuationReport | null;
};

export const startValuationJob = (
  ticker: string,
  apiKey: string,
  mode: "full" | "short",
  ai: boolean,
  body: ValuationRequest = {},
  rebuild = false,
) =>
  request<ValuationJob>("POST", "/valuation-jobs", apiKey, {
    ticker,
    mode,
    ai,
    rebuild,
    request: body,
  });

export const getValuationJob = (jobId: string, apiKey: string) =>
  request<ValuationJob>("GET", `/valuation-jobs/${encodeURIComponent(jobId)}`, apiKey);

// The agent (app/schemas/agent.py): it picks tools, calls them, and answers.
export type AskResult = {
  status: "ok" | "max_steps" | "model_error";
  answer: string;
  error: string | null;
  run_id: string;
  model_calls: number;
  input_tokens: number;
  output_tokens: number;
  tool_calls: { name: string; args: Record<string, unknown>; ok: boolean | null }[];
};

export const askAgent = (question: string, apiKey: string) =>
  request<AskResult>("POST", "/agent/ask", apiKey, { question });
