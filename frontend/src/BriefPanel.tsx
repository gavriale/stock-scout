import { useEffect, useRef, useState } from "react";
import {
  ApiError,
  buildProfile,
  getProfile,
  type Brief,
  type ProfileBuilt,
  type ProfileStatus,
} from "./api";
import BriefView from "./BriefView";
import { links } from "./nav";
import { useSession } from "./session";

// What the page is showing. `confirm` is where nothing has been spent yet: the person sees what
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
    <section className="panel" aria-live="polite">
      <h2 className="panel-title">No stored brief for {status.ticker} yet</h2>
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
        <button type="button" className="btn solid" onClick={onBuild}>
          Build brief
        </button>
        <button type="button" className="btn outline" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </section>
  );
}

function BuiltNote({ result }: { result: ProfileBuilt }) {
  const { brief, steps_run } = result;
  if (steps_run.length === 0) {
    return (
      <p className="notice ok">
        Stored brief, written {formatDate(brief.generated_at)}. Showing it cost nothing.
      </p>
    );
  }
  const ranBrief = steps_run.some((s) => s.code === "brief");
  return (
    <p className="notice">
      Built just now ({steps_run.map((s) => s.code).join(", ")}).
      {ranBrief && brief.generator !== "extractive"
        ? ` Writing it used ${tokens(brief.input_tokens)} input and ${tokens(brief.output_tokens)} output tokens; it is stored now, so showing it again is free.`
        : ""}
    </p>
  );
}

export default function BriefsPage({ initialTicker }: { initialTicker?: string }) {
  const { apiKey, companies, refreshCompanies } = useSession();
  const [ticker, setTicker] = useState(initialTicker ?? "");
  const [view, setView] = useState<View>({ kind: "idle" });
  const key = apiKey.trim();

  const clean = ticker.trim().toUpperCase();
  const busy = view.kind === "checking" || view.kind === "building";
  const canGet = !busy && key.length > 0 && clean.length > 0;

  function fail(e: unknown) {
    setView({ kind: "error", message: e instanceof ApiError ? e.message : "Something went wrong." });
  }

  async function check(forTicker: string) {
    setView({ kind: "checking", ticker: forTicker });
    try {
      const status = await getProfile(forTicker, key);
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
      const result = await buildProfile(forTicker, key);
      setView({ kind: "built", result });
      refreshCompanies(); // the suggestions say which briefs are stored; keep them right
    } catch (e) {
      fail(e);
    }
  }

  // A link such as #/briefs/PL (from the dashboard or the search box) opens that company at once.
  // The check is free, so doing it automatically spends nothing.
  const checked = useRef<string | null>(null);
  useEffect(() => {
    if (!initialTicker || !key || checked.current === initialTicker) return;
    checked.current = initialTicker;
    setTicker(initialTicker);
    void check(initialTicker);
    // `check` is recreated every render; only a new ticker or key should trigger this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialTicker, key]);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!canGet) return;
    window.location.hash = links.brief(clean); // keeps the address in step with what is shown
    checked.current = clean;
    void check(clean);
  }

  return (
    <div className="page narrow">
      <div className="page-head">
        <h1>Briefs</h1>
      </div>
      <p className="lead muted">
        A stored brief opens straight away and costs nothing. If there isn't one, you'll see what
        building it involves before anything is spent.
      </p>

      {!key && (
        <div className="notice">
          Add your API key in <a href={links.settings}>Settings</a> to get briefs.
        </div>
      )}

      <form className="toolbar" onSubmit={submit}>
        <input
          id="ticker"
          aria-label="Ticker"
          list="known-tickers"
          autoComplete="off"
          placeholder="Ticker, for example PL"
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
        <button type="submit" className="btn solid" disabled={!canGet}>
          {view.kind === "checking" ? "Checking…" : "Get brief"}
        </button>
      </form>

      {view.kind === "error" && (
        <p className="notice bad" role="alert">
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
        <p className="panel" aria-live="polite">
          Building the brief for {view.ticker}. This can take up to a minute.
        </p>
      )}
      {view.kind === "stored" && (
        <>
          <p className="notice ok">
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
