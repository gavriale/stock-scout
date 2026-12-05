import { useEffect, useRef, useState } from "react";
import {
  ApiError,
  getJobMarkdown,
  getValuation,
  getValuationJob,
  getValuationMarkdown,
  startValuationJob,
  type ValuationJob,
  type ValuationReport,
  type ValuationRequest,
} from "./api";
import { links } from "./nav";
import { useSession } from "./session";
import ValuationView from "./ValuationView";

type View =
  | { kind: "idle" }
  | { kind: "building"; ticker: string }
  | { kind: "running"; job: ValuationJob }
  // `jobId` is set when the report came from a background job: its Markdown is read from the job.
  | { kind: "ready"; report: ValuationReport; jobId?: string; job?: ValuationJob }
  | { kind: "error"; message: string };

type Mode = "full" | "short";

const POLL_MS = 1000;
const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));
const STATE_MARK = { done: "✓", active: "…", failed: "✗", pending: "·" } as const;

/** "today at 09:38" style text for a stored report's timestamp. */
function when(iso: string | null): string {
  if (!iso) return "earlier";
  const at = new Date(iso);
  const sameDay = at.toDateString() === new Date().toDateString();
  const time = at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return sameDay ? `today at ${time}` : `on ${at.toLocaleDateString()} at ${time}`;
}

/** Which stage the Claude step is in and what it has cost so far, as the job reports it. */
function Progress({ job }: { job: ValuationJob }) {
  const calls = Object.entries(job.calls)
    .map(([stage, n]) => `${stage} ${n}`)
    .join(", ");
  return (
    <div className="panel" aria-live="polite" aria-label="Progress">
      <ol className="stages">
        {job.stages.map((stage) => (
          <li key={stage.id} className={`stage ${stage.state}`}>
            <span aria-hidden="true">{STATE_MARK[stage.state]}</span> {stage.label}
            <span className="sr-only"> ({stage.state})</span>
          </li>
        ))}
      </ol>
      {job.ai && (
        <p className="muted">
          Running cost ${job.cost_usd.toFixed(4)} of ${job.budget_usd.toFixed(2)} cap ·{" "}
          {job.searches} web search(es) · model calls: {calls || "none yet"} ·{" "}
          {Math.round(job.elapsed_seconds)} s
        </p>
      )}
    </div>
  );
}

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
  const { apiKey, valuations, refreshValuations } = useSession();
  const [ticker, setTicker] = useState(initialTicker ?? "");
  const [mode, setMode] = useState<Mode>("full");
  const [price, setPrice] = useState("");
  const [overrides, setOverrides] = useState("");
  const [aiOn, setAiOn] = useState(true);
  // Build again even if a recent stored report could be shown (it is spent money, so it is opt-in).
  const [forceRebuild, setForceRebuild] = useState(false);
  const [view, setView] = useState<View>({ kind: "idle" });
  const key = apiKey.trim();
  const clean = ticker.trim().toUpperCase();
  const busy = view.kind === "building" || view.kind === "running";
  const canBuild = !busy && key.length > 0 && clean.length > 0;

  // Only the newest build may update the page (a slow earlier one is ignored).
  const latest = useRef(0);

  async function build(forTicker: string, withAi: boolean, rebuild = false) {
    let body: ValuationRequest;
    try {
      body = parseRequest(price, overrides);
    } catch (e) {
      setView({ kind: "error", message: (e as Error).message });
      return;
    }
    const mine = ++latest.current;
    const current = () => latest.current === mine;
    setView({ kind: "building", ticker: forTicker });
    try {
      if (!withAi) {
        const report = await getValuation(forTicker, key, mode, body);
        if (current()) setView({ kind: "ready", report });
        refreshValuations(); // the report is stored now: it belongs in the suggestions
        return;
      }
      let job = await startValuationJob(forTicker, key, mode, true, body, rebuild);
      while (job.status === "running") {
        if (!current()) return;
        setView({ kind: "running", job });
        await sleep(POLL_MS);
        job = await getValuationJob(job.id, key);
      }
      if (!current()) return;
      if (job.status === "error" || !job.report) {
        setView({ kind: "error", message: job.error ?? "The report could not be built." });
      } else {
        setView({ kind: "ready", report: job.report, jobId: job.id, job });
        refreshValuations();
      }
    } catch (e) {
      if (current()) {
        setView({ kind: "error", message: e instanceof ApiError ? e.message : "Something went wrong." });
      }
    }
  }

  // A link such as #/valuation/TSLA builds that report at once, without the AI analysis, so
  // following a link never spends money.
  const opened = useRef<string | null>(null);
  useEffect(() => {
    if (!initialTicker || !key || opened.current === initialTicker) return;
    opened.current = initialTicker;
    setTicker(initialTicker);
    void build(initialTicker, false);
    // `build` is recreated every render; only a new ticker or key should trigger this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialTicker, key]);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!canBuild) return;
    window.location.hash = links.valuationOf(clean);
    opened.current = clean;
    void build(clean, aiOn, aiOn && forceRebuild);
  }

  async function save() {
    if (view.kind !== "ready") return;
    try {
      const text = view.jobId
        ? await getJobMarkdown(view.jobId, key)
        : await getValuationMarkdown(view.report.ticker, key, mode, parseRequest(price, overrides));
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
        management and Graham's test. Every number is arithmetic on SEC's figures and the price.
        With the AI analysis on, a research agent also searches the 10-K and the web, adjusts the
        assumptions within their ranges and writes the text, and every number in its text is checked
        against the computed ones; that spends money, shown as it goes. Research lead, not
        investment advice.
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
          {valuations.map((v) => (
            <option key={v.ticker} value={v.ticker}>
              {v.company_name}
            </option>
          ))}
        </datalist>
        <select aria-label="Version" value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
          <option value="full">Full</option>
          <option value="short">Short (derivations only)</option>
        </select>
        <label className="check">
          <input
            type="checkbox"
            checked={aiOn}
            onChange={(e) => setAiOn(e.target.checked)}
          />
          AI analysis
        </label>
        <label className="check" title="Ignore a stored report of the last 30 days and build a new one">
          <input
            type="checkbox"
            checked={aiOn && forceRebuild}
            disabled={!aiOn}
            onChange={(e) => setForceRebuild(e.target.checked)}
          />
          Rebuild
        </label>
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
      {view.kind === "running" && <Progress job={view.job} />}
      {view.kind === "error" && (
        <p className="notice bad" role="alert">
          {view.message}
        </p>
      )}
      {view.kind === "ready" && (
        <>
          {view.job?.reused ? (
            <p className="notice" role="status">
              Showing the report stored {when(view.job.stored_at)}: nothing was rebuilt and nothing
              was spent.{" "}
              <button
                type="button"
                className="btn small"
                disabled={!canBuild}
                onClick={() => void build(view.report.ticker, true, true)}
              >
                Rebuild with AI
              </button>
            </p>
          ) : (
            view.job && <Progress job={view.job} />
          )}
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
