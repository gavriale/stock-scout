import { useEffect, useState } from "react";
import { latestScreen, listThemes, type CompanyListItem, type ScreenRow, type Theme } from "./api";
import { ArrowIcon, BookIcon, ChatIcon, DocumentIcon, ThemeArt } from "./icons";
import { links } from "./nav";
import { useSession } from "./session";

export type ThemeScreen = { theme: Theme; rows: ScreenRow[] };

export type Summary = {
  totalCompanies: number;
  passing: number; // companies "active" in at least one theme
  storedBriefs: number;
  top: (ScreenRow & { theme: string })[]; // best score per company, highest first
  lastScreened: string | null;
};

/** Pure, so it can be tested without a page: everything the stat cards and lists show. */
export function summarize(screens: ThemeScreen[], companies: CompanyListItem[], topCount = 6): Summary {
  const best = new Map<string, ScreenRow & { theme: string }>();
  const active = new Set<string>();
  let last: string | null = null;
  for (const { theme, rows } of screens) {
    for (const row of rows) {
      if (row.status === "active") active.add(row.ticker);
      const current = best.get(row.ticker);
      if (!current || row.score > current.score) best.set(row.ticker, { ...row, theme: theme.name });
      if (!last || row.computed_at > last) last = row.computed_at;
    }
  }
  return {
    totalCompanies: companies.length > 0 ? companies.length : best.size,
    passing: active.size,
    storedBriefs: companies.filter((c) => c.brief_stored).length,
    top: [...best.values()].sort((a, b) => b.score - a.score).slice(0, topCount),
    lastScreened: last,
  };
}

const greeting = (hour: number) =>
  hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";

const TINTS: Record<string, string> = {
  space: "tint-blue",
  ai: "tint-orange",
  "nuclear-energy": "tint-sand",
  "quantum-computing": "tint-lilac",
  "silicon-photonics": "tint-sage",
  robotics: "tint-stone",
};

function Ring({ value, total }: { value: number; total: number }) {
  const r = 26;
  const c = 2 * Math.PI * r;
  const share = total > 0 ? Math.min(1, value / total) : 0;
  return (
    <svg width="68" height="68" viewBox="0 0 68 68" role="img" aria-label={`${value} of ${total}`}>
      <circle cx="34" cy="34" r={r} fill="none" strokeWidth="7" className="ring-track" />
      <circle
        cx="34"
        cy="34"
        r={r}
        fill="none"
        strokeWidth="7"
        strokeLinecap="round"
        className="ring-value"
        strokeDasharray={`${share * c} ${c}`}
        transform="rotate(-90 34 34)"
      />
    </svg>
  );
}

function useScreens(apiKey: string) {
  const [screens, setScreens] = useState<ThemeScreen[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const key = apiKey.trim();
    if (!key) return;
    let cancelled = false;
    setFailed(false);
    listThemes(key)
      .then((themes) =>
        Promise.all(
          themes.map(async (theme) => {
            // A theme that was never screened has no results yet; show it empty.
            const rows = await latestScreen(theme.slug, key)
              .then((r) => r.results)
              .catch(() => []);
            return { theme, rows };
          }),
        ),
      )
      .then((result) => !cancelled && setScreens(result))
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
    };
  }, [apiKey]);

  return { screens, failed };
}

const formatDate = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "never";

function Tag({ children }: { children: string }) {
  return <span className="tag">{children}</span>;
}

export default function Dashboard() {
  const { apiKey, companies } = useSession();
  const { screens, failed } = useScreens(apiKey);
  const summary = screens ? summarize(screens, companies) : null;
  const hasKey = apiKey.trim().length > 0;

  return (
    <div className="page">
      <div className="page-head">
        <h1>{greeting(new Date().getHours())}</h1>
        <div className="head-actions">
          <a className="btn outline" href={links.ask}>
            <ChatIcon /> Ask the agent
          </a>
          <a className="btn solid" href={links.briefs}>
            <DocumentIcon /> Get a brief
          </a>
        </div>
      </div>

      {!hasKey && (
        <div className="notice">
          Add your API key in <a href={links.settings}>Settings</a> to load your data.
        </div>
      )}
      {hasKey && failed && (
        <div className="notice bad">
          Could not load the screens. Check the API key in <a href={links.settings}>Settings</a> and that the
          server is running.
        </div>
      )}

      <div className="stats">
        <section className="panel stat">
          <h2 className="panel-title">Companies tracked</h2>
          <div className="stat-body">
            <span className="big">{summary ? summary.totalCompanies : "—"}</span>
            <a className="btn outline small" href={links.briefs}>
              Browse
            </a>
          </div>
          <p className="muted">{screens ? `across ${screens.length} themes` : " "}</p>
        </section>

        <section className="panel stat">
          <h2 className="panel-title">Passing the screen</h2>
          <div className="stat-body">
            <span className="big">{summary ? summary.passing : "—"}</span>
            {summary && <Ring value={summary.passing} total={summary.totalCompanies} />}
          </div>
          <p className="muted">
            {summary ? `of ${summary.totalCompanies}, active in at least one theme` : " "}
          </p>
        </section>

        <section className="panel stat">
          <h2 className="panel-title">
            Stored briefs <Tag>free to open</Tag>
          </h2>
          <div className="stat-body">
            <span className="big">{summary ? summary.storedBriefs : "—"}</span>
            <a className="btn outline small" href={links.briefs}>
              Open
            </a>
          </div>
          <p className="muted">A stored brief costs no tokens to read again.</p>
        </section>
      </div>

      <section className="panel wide">
        <div className="panel-head">
          <h2 className="panel-title">Highest scores</h2>
          {summary?.lastScreened && <Tag>{`screened ${formatDate(summary.lastScreened)}`}</Tag>}
        </div>
        {summary && summary.top.length > 0 ? (
          <ul className="bars">
            {summary.top.map((row) => (
              <li key={row.ticker}>
                <a className="bar-label" href={links.brief(row.ticker)} title={row.name}>
                  <b>{row.ticker}</b>
                  <span className="muted">{row.theme}</span>
                </a>
                <span className="bar-track">
                  <span className={`bar-fill ${row.status}`} style={{ width: `${Math.max(2, Math.min(100, row.score))}%` }} />
                </span>
                <span className="bar-value">{row.score.toFixed(1)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">{screens ? "No theme has been screened yet." : "Loading…"}</p>
        )}
      </section>

      <h2 className="section-title">Themes</h2>
      <div className="cards four">
        {(screens ?? []).map(({ theme, rows }) => {
          const ranked = [...rows].sort((a, b) => b.score - a.score);
          const passing = rows.filter((r) => r.status === "active").length;
          return (
            <article key={theme.slug} className="card-tinted">
              <div className={`art ${TINTS[theme.slug] ?? "tint-stone"}`}>
                <ThemeArt slug={theme.slug} />
              </div>
              <div className="card-body">
                <h3>{theme.name}</h3>
                <div className="tags">
                  <Tag>{`${rows.length} companies`}</Tag>
                  <Tag>{`${passing} passing`}</Tag>
                </div>
                {ranked.length > 0 && (
                  <div className="tags chips">
                    {ranked.slice(0, 3).map((r) => (
                      <a key={r.ticker} className="chip-link" href={links.brief(r.ticker)}>
                        {r.ticker}
                      </a>
                    ))}
                  </div>
                )}
              </div>
            </article>
          );
        })}
      </div>

      <h2 className="section-title">Where to go next</h2>
      <div className="cards three">
        <article className="panel resource">
          <h3>
            <DocumentIcon /> Briefs
          </h3>
          <p className="muted">Read a cited brief on any company. Stored ones open instantly and cost nothing.</p>
          <a className="btn outline small" href={links.briefs}>
            Get a brief <ArrowIcon />
          </a>
        </article>
        <article className="panel resource">
          <h3>
            <ChatIcon /> Agent
          </h3>
          <p className="muted">
            Ask an open question that needs several steps. It spends model tokens on every request.
          </p>
          <a className="btn outline small" href={links.ask}>
            Ask the agent <ArrowIcon />
          </a>
        </article>
        <article className="panel resource">
          <h3>
            <BookIcon /> API docs
          </h3>
          <p className="muted">Every endpoint the page uses, with a place to try them.</p>
          <a className="btn outline small" href="/docs" target="_blank" rel="noreferrer">
            Open docs <ArrowIcon />
          </a>
        </article>
      </div>
    </div>
  );
}
