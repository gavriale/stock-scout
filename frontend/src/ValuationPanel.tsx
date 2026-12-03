import { useEffect, useRef, useState } from "react";
import {
  ApiError,
  getValuation,
  getValuationMarkdown,
  type ValuationReport,
  type ValuationRequest,
} from "./api";
import { links } from "./nav";
import { useSession } from "./session";
import ValuationView from "./ValuationView";

type View =
  | { kind: "idle" }
  | { kind: "building"; ticker: string }
  | { kind: "ready"; report: ValuationReport }
  | { kind: "error"; message: string };

type Mode = "full" | "short";

/** The request body from the optional fields; throws a message the person can act on. */
function parseRequest(price: string, overrides: string): ValuationRequest {
  const body: ValuationRequest = {};
  if (price.trim()) {
    const value = Number(price);
    if (!Number.isFinite(value) || value <= 0) throw new Error("The price must be a positive number.");
    body.price = value;
  }
  if (overrides.trim()) {
    try {
      const parsed = JSON.parse(overrides);
      if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) throw new Error();
      body.overrides = parsed;
    } catch {
      throw new Error('The overrides must be a JSON object, e.g. {"A2": {"value": 0.12, "reason": "..."}}.');
    }
  }
  return body;
}

function download(filename: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export default function ValuationPage({ initialTicker }: { initialTicker?: string }) {
  const { apiKey, companies } = useSession();
  const [ticker, setTicker] = useState(initialTicker ?? "");
  const [mode, setMode] = useState<Mode>("full");
  const [price, setPrice] = useState("");
  const [overrides, setOverrides] = useState("");
  const [view, setView] = useState<View>({ kind: "idle" });
  const key = apiKey.trim();
  const clean = ticker.trim().toUpperCase();
  const busy = view.kind === "building";
  const canBuild = !busy && key.length > 0 && clean.length > 0;

  async function build(forTicker: string) {
    let body: ValuationRequest;
    try {
      body = parseRequest(price, overrides);
    } catch (e) {
      setView({ kind: "error", message: (e as Error).message });
      return;
    }
    setView({ kind: "building", ticker: forTicker });
    try {
      setView({ kind: "ready", report: await getValuation(forTicker, key, mode, body) });
    } catch (e) {
      setView({ kind: "error", message: e instanceof ApiError ? e.message : "Something went wrong." });
    }
  }

  // A link such as #/valuation/TSLA builds that report at once. It costs no model tokens.
  const opened = useRef<string | null>(null);
  useEffect(() => {
    if (!initialTicker || !key || opened.current === initialTicker) return;
    opened.current = initialTicker;
    setTicker(initialTicker);
    void build(initialTicker);
    // `build` is recreated every render; only a new ticker or key should trigger this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialTicker, key]);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!canBuild) return;
    window.location.hash = links.valuationOf(clean);
    opened.current = clean;
    void build(clean);
  }

  async function save() {
    if (view.kind !== "ready") return;
    try {
      const text = await getValuationMarkdown(view.report.ticker, key, mode, parseRequest(price, overrides));
      download(`${view.report.ticker}-${view.report.as_of}.md`, text);
    } catch (e) {
      setView({ kind: "error", message: e instanceof Error ? e.message : "Something went wrong." });
    }
  }

  return (
    <div className="page">
      <div className="page-head">
        <h1>Valuation</h1>
      </div>
      <p className="lead muted">
        A worked solution, step by step: history, assumptions, DCF, reverse DCF, scenarios, moat,
        management and Graham's test. Every number is arithmetic on SEC's figures and the price, so
        building a report spends no model tokens. Research lead, not investment advice.
      </p>

      {!key && (
        <div className="notice">
          Add your API key in <a href={links.settings}>Settings</a> to build reports.
        </div>
      )}

      <form className="toolbar" onSubmit={submit}>
        <input
          aria-label="Ticker"
          list="valuation-tickers"
          autoComplete="off"
          placeholder="Ticker, for example LEU"
          value={ticker}
          onChange={(e) => setTicker(e.target.value)}
        />
        <datalist id="valuation-tickers">
          {companies.map((c) => (
            <option key={c.ticker} value={c.ticker}>
              {c.name}
            </option>
          ))}
        </datalist>
        <select aria-label="Version" value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
          <option value="full">Full</option>
          <option value="short">Short (derivations only)</option>
        </select>
        <button type="submit" className="btn solid" disabled={!canBuild}>
          {busy ? "Building…" : "Build report"}
        </button>
      </form>

      <details className="advanced">
        <summary>Price and assumption overrides (optional)</summary>
        <div className="advanced-body">
          <label>
            Price to use instead of the quote
            <input
              aria-label="Price"
              inputMode="decimal"
              placeholder="e.g. 400"
              value={price}
              onChange={(e) => setPrice(e.target.value)}
            />
          </label>
          <label>
            Assumption overrides (JSON; a value outside its usual range needs a reason of 30+ characters)
            <textarea
              aria-label="Overrides"
              rows={4}
              placeholder='{"A2": {"value": 0.12, "reason": "Cut the 5-year growth because margins eroded."}}'
              value={overrides}
              onChange={(e) => setOverrides(e.target.value)}
            />
          </label>
        </div>
      </details>

      {view.kind === "building" && (
        <p className="notice" aria-live="polite">
          Reading SEC and the price for {view.ticker}…
        </p>
      )}
      {view.kind === "error" && (
        <p className="notice bad" role="alert">
          {view.message}
        </p>
      )}
      {view.kind === "ready" && (
        <>
          <div className="actions">
            <button type="button" className="btn outline" onClick={save}>
              Download Markdown
            </button>
            <span className="muted">
              Stages built: {view.report.stages_built.join(", ")} · as of {view.report.as_of}
            </span>
          </div>
          <ValuationView report={view.report} />
        </>
      )}
    </div>
  );
}
