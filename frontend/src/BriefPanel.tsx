import { useEffect, useState } from "react";
import {
  ApiError,
  buildProfile,
  getProfile,
  listCompanies,
  type Brief,
  type CompanyListItem,
  type ProfileBuilt,
  type ProfileStatus,
} from "./api";
import BriefView from "./BriefView";

// What the panel is showing. `confirm` is where nothing has been spent yet: the person sees what
// building would involve and decides.
type View =
  | { kind: "idle" }
  | { kind: "checking"; ticker: string }
  | { kind: "stored"; brief: Brief }
  | { kind: "confirm"; status: ProfileStatus }
  | { kind: "building"; ticker: string }
  | { kind: "built"; result: ProfileBuilt }
  | { kind: "error"; message: string };

const formatDate = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "earlier");
const tokens = (n: number) => n.toLocaleString();

function Confirm({
  status,
  onBuild,
  onCancel,
}: {
  status: ProfileStatus;
  onBuild: () => void;
  onCancel: () => void;
}) {
  const free = status.generator === "extractive";
  return (
    <section className="card" aria-live="polite">
      <h2>No stored brief for {status.ticker} yet</h2>
      <p className="muted">{status.name}. Nothing has been spent. Building it will:</p>
      <ol className="numbered">
        {status.steps_needed.map((step) => (
          <li key={step.code}>{step.text}</li>
        ))}
      </ol>
      {free ? (
        <p className="muted">
          The brief provider is set to extractive, so this builds a free brief from quoted passages.
          Nothing is stored, so it is rebuilt each time.
        </p>
      ) : (
        <p>
          Writing the brief uses about <b>{tokens(status.estimated_input_tokens)}</b> input and{" "}
          <b>{tokens(status.estimated_output_tokens)}</b> output tokens (the average of earlier
          briefs). Once stored, showing it again is free.
        </p>
      )}
      <div className="actions">
        <button type="button" className="primary" onClick={onBuild}>
          Build brief
        </button>
        <button type="button" className="secondary" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </section>
  );
}

function BuiltNote({ result }: { result: ProfileBuilt }) {
  const { brief, steps_run } = result;
  if (steps_run.length === 0) {
    return <p className="note ok">Stored brief, written {formatDate(brief.generated_at)}. Showing it cost nothing.</p>;
  }
  const ranBrief = steps_run.some((s) => s.code === "brief");
  return (
    <p className="note">
      Built just now ({steps_run.map((s) => s.code).join(", ")}).
      {ranBrief && brief.generator !== "extractive"
        ? ` Writing it used ${tokens(brief.input_tokens)} input and ${tokens(brief.output_tokens)} output tokens; it is stored now, so showing it again is free.`
        : ""}
    </p>
  );
}

export default function BriefPanel({ apiKey }: { apiKey: string }) {
  const [ticker, setTicker] = useState("");
  const [view, setView] = useState<View>({ kind: "idle" });
  const [companies, setCompanies] = useState<CompanyListItem[]>([]);

  // Suggestions for the ticker box. Best effort: the box works without them.
  useEffect(() => {
    if (!apiKey.trim()) return;
    let cancelled = false;
    listCompanies(apiKey.trim())
      .then((rows) => !cancelled && Array.isArray(rows) && setCompanies(rows))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [apiKey]);

  const clean = ticker.trim().toUpperCase();
  const busy = view.kind === "checking" || view.kind === "building";
  const canGet = !busy && apiKey.trim().length > 0 && clean.length > 0;

  function fail(e: unknown) {
    setView({ kind: "error", message: e instanceof ApiError ? e.message : "Something went wrong." });
  }

  async function check(event: React.FormEvent) {
    event.preventDefault();
    if (!canGet) return;
    setView({ kind: "checking", ticker: clean });
    try {
      const status = await getProfile(clean, apiKey.trim());
      setView(
        status.state === "stored" && status.brief
          ? { kind: "stored", brief: status.brief }
          : { kind: "confirm", status },
      );
    } catch (e) {
      fail(e);
    }
  }

  async function build(forTicker: string) {
    setView({ kind: "building", ticker: forTicker });
    try {
      const result = await buildProfile(forTicker, apiKey.trim());
      setView({ kind: "built", result });
      // The company list says which briefs are stored; refresh it so the suggestions stay right.
      listCompanies(apiKey.trim())
        .then((rows) => Array.isArray(rows) && setCompanies(rows))
        .catch(() => undefined);
    } catch (e) {
      fail(e);
    }
  }

  return (
    <div className="stack">
      <form className="card" onSubmit={check}>
        <h2>Get a brief</h2>
        <label htmlFor="ticker">Ticker</label>
        <div className="row">
          <input
            id="ticker"
            list="known-tickers"
            autoComplete="off"
            placeholder="PL"
            value={ticker}
            onChange={(e) => setTicker(e.target.value)}
          />
          <datalist id="known-tickers">
            {companies.map((c) => (
              <option key={c.ticker} value={c.ticker}>
                {`${c.name} · ${c.themes.join(", ")}${c.brief_stored ? " · stored brief" : ""}`}
              </option>
            ))}
          </datalist>
          <button type="submit" className="primary" disabled={!canGet}>
            {view.kind === "checking" ? "Checking…" : "Get brief"}
          </button>
        </div>
        <p className="muted">
          A stored brief opens straight away and costs nothing. If there isn't one, you'll see what
          building it involves before anything is spent.
        </p>
      </form>

      {view.kind === "error" && (
        <p className="card error" role="alert">
          {view.message}
        </p>
      )}
      {view.kind === "confirm" && (
        <Confirm
          status={view.status}
          onBuild={() => build(view.status.ticker)}
          onCancel={() => setView({ kind: "idle" })}
        />
      )}
      {view.kind === "building" && (
        <p className="card" aria-live="polite">
          Building the brief for {view.ticker}. This can take up to a minute.
        </p>
      )}
      {view.kind === "stored" && (
        <>
          <p className="note ok">
            Stored brief, written {formatDate(view.brief.generated_at)}. Showing it cost nothing.
          </p>
          <BriefView brief={view.brief} />
        </>
      )}
      {view.kind === "built" && (
        <>
          <BuiltNote result={view.result} />
          <BriefView brief={view.result.brief} />
        </>
      )}
    </div>
  );
}
