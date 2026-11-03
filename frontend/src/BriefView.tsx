import type { Brief, BriefItem, BriefSection } from "./api";

function Sources({ item }: { item: BriefItem }) {
  const count = item.citations.length;
  return (
    <details className="sources">
      <summary>
        {count} {count === 1 ? "source" : "sources"}
      </summary>
      <ul>
        {item.citations.map((c, i) => (
          <li key={i}>
            <span className="source-label">{c.label}</span>
            {c.kind === "filing_chunk" && c.excerpt && <blockquote>{c.excerpt}…</blockquote>}
          </li>
        ))}
      </ul>
    </details>
  );
}

function Section({ section }: { section: BriefSection }) {
  const supported = section.status === "supported";
  return (
    <section className="card brief-section">
      <h3 className="section-title">
        {section.title}
        <span className={supported ? "badge ok" : "badge bad"}>
          {supported ? "supported" : "not supported"}
        </span>
      </h3>
      {!supported && <p className="muted">{section.reason}</p>}
      <ul className="claims">
        {section.items.map((item, i) => (
          <li key={i}>
            <p>{item.text}</p>
            <Sources item={item} />
          </li>
        ))}
      </ul>
      {section.gaps.length > 0 && (
        <p className="muted">Not reported in the filing: {section.gaps.join(", ")}.</p>
      )}
    </section>
  );
}

export default function BriefView({ brief }: { brief: Brief }) {
  return (
    <article className="brief">
      <header>
        <h2>
          {brief.ticker} <span className="muted">brief</span>
        </h2>
        <p className="muted">
          Written by {brief.generator} from the 10-K filed {brief.filing_date} ({brief.accession_number}).
        </p>
        <p className="muted">{brief.data_notice}</p>
      </header>
      {brief.sections.map((s) => (
        <Section key={s.id} section={s} />
      ))}
      <p className="muted disclaimer">{brief.disclaimer}</p>
    </article>
  );
}
