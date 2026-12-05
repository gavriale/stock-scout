import { useEffect, useRef, useState } from "react";
import { ApiError, getBrief, ingestFiling, type Brief, type BriefSection } from "./api";
import { links } from "./nav";
import { useSession } from "./session";

type View =
  | { kind: "idle" }
  | { kind: "working"; message: string }
  | { kind: "ready"; brief: Brief }
  // `missing` = the server has no stored 10-K for this ticker yet (404): offer to fetch it.
  | { kind: "error"; message: string; missing: boolean };

function Section({ section }: { section: BriefSection }) {
  const supported = section.status === "supported";
  return (
    <section className="panel" aria-label={section.title}>
      <h3 className="panel-title">
        {section.title}
        <span className={supported ? "tag ok" : "tag bad"}>
          {supported ? "supported" : "not supported"}
        </span>
      </h3>
      {!supported && <p className="muted">{section.reason ?? "The filing does not support this section."}</p>}
      {section.items.map((item, i) => (
        <div key={i} className="brief-item">
          <p>{item.text}</p>
          <ul className="citations">
            {item.citations.map((c, j) => (
              <li key={j}>
                <span className="tag">{c.kind === "filing_chunk" ? "10-K passage" : "XBRL figure"}</span>{" "}
                {c.excerpt ? (
                  <details>
                    <summary>{c.label}</summary>
                    <blockquote>{c.excerpt}</blockquote>
                  </details>
                ) : (
                  c.label
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {section.gaps.length > 0 && (
        <p className="muted">Not reported in the filing: {section.gaps.join(", ")}.</p>
      )}
      {section.dropped_claims > 0 && (
        <p className="muted">{section.dropped_claims} claim(s) dropped for a missing citation.</p>
      )}
    </section>
  );
}

export default function BriefPage({ initialTicker }: { initialTicker?: string }) {
  const { apiKey, valuations } = useSession();
  const [ticker, setTicker] = useState(initialTicker ?? "");
  const [view, setView] = useState<View>({ kind: "idle" });
  const key = apiKey.trim();
  const clean = ticker.trim().toUpperCase();
  const busy = view.kind === "working";
  const canBuild = !busy && key.length > 0 && clean.length > 0;

  async function build(forTicker: string, fetchFirst: boolean) {
    try {
      if (fetchFirst) {
        setView({ kind: "working", message: `Fetching and indexing the 10-K for ${forTicker}…` });
        await ingestFiling(forTicker, key);
      }
      setView({ kind: "working", message: `Retrieving passages for ${forTicker}…` });
      setView({ kind: "ready", brief: await getBrief(forTicker, key) });
    } catch (e) {
      const message = e instanceof ApiError ? e.message : "Something went wrong.";
      setView({ kind: "error", message, missing: e instanceof ApiError && e.status === 404 && !fetchFirst });
    }
  }

  // A link such as #/brief/TSLA builds that brief at once.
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
    window.location.hash = links.briefOf(clean);
    opened.current = clean;
    void build(clean, false);
  }

  return (
    <div className="page">
      <div className="page-head">
        <h1>Brief</h1>
      </div>
      <p className="lead muted">
        A cited summary of a company's latest 10-K, for companies that have a stored valuation (build
        one on the <a href={links.valuation}>Valuation</a> page first). Each section finds its passages by retrieval
        (a vector search over embedded chunks, or a keyword search for revenue drivers), and every
        statement carries a citation: the 10-K passage or the XBRL figure it came from. A section the
        filing cannot support says so. By default no model is called. Research lead, not investment
        advice.
      </p>

      {!key && (
        <div className="notice">
          Add your API key in <a href={links.settings}>Settings</a> to build briefs.
        </div>
      )}

      <form className="toolbar" onSubmit={submit}>
        <input
          aria-label="Ticker"
          list="brief-tickers"
          autoComplete="off"
          placeholder="Ticker of a valued company"
          value={ticker}
          onChange={(e) => setTicker(e.target.value)}
        />
        <datalist id="brief-tickers">
          {valuations.map((v) => (
            <option key={v.ticker} value={v.ticker}>
              {v.company_name}
            </option>
          ))}
        </datalist>
        <button type="submit" className="btn solid" disabled={!canBuild}>
          {busy ? "Building…" : "Build brief"}
        </button>
      </form>

      {view.kind === "working" && (
        <p className="notice" aria-live="polite">
          {view.message}
        </p>
      )}
      {view.kind === "error" && (
        <div className="notice bad" role="alert">
          <p>{view.message}</p>
          {view.missing && (
            <button type="button" className="btn small" onClick={() => void build(clean, true)}>
              Fetch the 10-K and retry
            </button>
          )}
        </div>
      )}
      {view.kind === "ready" && (
        <>
          <p className="muted">
            {view.brief.ticker} · filing {view.brief.accession_number} ({view.brief.filing_date}) ·
            written by {view.brief.generator}
            {view.brief.cached ? " (stored copy)" : ""}
          </p>
          <p className="notice">{view.brief.data_notice}</p>
          {view.brief.sections.map((s) => (
            <Section key={s.id} section={s} />
          ))}
          <p className="muted">{view.brief.disclaimer}</p>
        </>
      )}
    </div>
  );
}
