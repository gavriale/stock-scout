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

