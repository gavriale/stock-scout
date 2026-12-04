import type { ReactNode } from "react";
import type { ReportBlock, ReportStep, ReportTable, ValuationReport } from "./api";

// Report text carries two bits of inline markup: **bold** and `code`. Everything else is plain.
function Inline({ text }: { text: string }): ReactNode {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).filter((p) => p !== "");
  return (
    <>
      {parts.map((part, i) => {
        if (part.startsWith("**") && part.endsWith("**")) return <b key={i}>{part.slice(2, -2)}</b>;
        if (part.startsWith("`") && part.endsWith("`")) return <code key={i}>{part.slice(1, -1)}</code>;
        return <span key={i}>{part}</span>;
      })}
    </>
  );
}

function Table({ table }: { table: ReportTable }) {
  return (
    <div className="table-wrap">
      {table.title && <p className="table-title">{table.title}</p>}
      <table className="report-table">
        <thead>
          <tr>
            {table.header.map((h, i) => (
              <th key={i}>
                <Inline text={h} />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, r) => (
            <tr key={r}>
              {row.map((cell, c) => (
                <td key={c}>
                  <Inline text={cell} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {table.note && <p className="muted">{table.note}</p>}
    </div>
  );
}

function Block({ block, nested }: { block: ReportBlock; nested: boolean }) {
  return (
    <div className="report-block">
      {nested && (
        <h3>
          {block.id} {block.title}
        </h3>
      )}
      <p>
        <b>What we do:</b> {block.what_we_do}
      </p>
      {block.why && (
        <p>
          <b>Why:</b> {block.why}
        </p>
      )}
      {block.formula && (
        <p>
          <b>Formula:</b> <code>{block.formula}</code>
        </p>
      )}
      {block.substitution.length > 0 && (
        <>
          <p>
            <b>Substitution:</b>
          </p>
          <ul>
            {block.substitution.map((line, i) => (
              <li key={i}>
                <Inline text={line} />
              </li>
            ))}
          </ul>
        </>
      )}
      {block.headline && (
        <p className="result-line">
          <b>Result:</b> <b>{block.headline}</b>
        </p>
      )}
      {block.tables.map((t, i) => (
        <Table key={i} table={t} />
      ))}
      {block.bullets.length > 0 && (
        <ul>
          {block.bullets.map((line, i) => (
            <li key={i}>
              <Inline text={line} />
            </li>
          ))}
        </ul>
      )}
      {block.what_it_means && (
        <p>
          <b>What it means:</b> {block.what_it_means}
        </p>
      )}
      {block.pitfall && (
        <p>
          <b>Pitfall:</b> {block.pitfall}
        </p>
      )}
      {nested && block.transition && (
        <p className="next-line">
          <b>Next:</b> {block.transition}
        </p>
      )}
    </div>
  );
}

function Step({ step }: { step: ReportStep }) {
  const nested = step.blocks.length > 1;
  return (
    <section className="panel report-step" aria-labelledby={`step-${step.id}`}>
      <h2 id={`step-${step.id}`} className="panel-title">
        {step.title}
      </h2>
      {step.blocks.map((b) => (
        <Block key={b.id} block={b} nested={nested} />
      ))}
      {step.tables.map((t, i) => (
        <Table key={i} table={t} />
      ))}
      {step.bullets.length > 0 && (
        <ul>
          {step.bullets.map((line, i) => (
            <li key={i}>
              <Inline text={line} />
            </li>
          ))}
        </ul>
      )}
      {step.paragraph && <p>{step.paragraph}</p>}
      {step.transition && (
        <p className="next-line">
          <b>Next:</b> {step.transition}
        </p>
      )}
    </section>
  );
}

/** The valuation report as a page: the same document the Markdown version prints. */
export default function ValuationView({ report }: { report: ValuationReport }) {
  const { opening } = report;
  return (
    <article className="report">
      <section className="panel report-opening" aria-labelledby="opening">
        <h2 id="opening" className="panel-title">
          {report.ticker} — Valuation Report
        </h2>
        <p className="muted">
          {report.as_of}
          {opening.author ? ` · ${opening.author}` : ""}
        </p>
        <p>
          <b>Bottom line:</b> {opening.bottom_line}
        </p>
        {opening.disclosure && (
          <p>
            <b>Disclosure:</b> {opening.disclosure}
          </p>
        )}
        <h3>Opening</h3>
        {opening.screen && (
          <p>
            <Inline text={opening.screen} />
          </p>
        )}
        {opening.about && (
          <p>
            <b>What the company does:</b> {opening.about}
          </p>
        )}
        {opening.special && (
          <p>
            <b>What&apos;s special about this case:</b> {opening.special}
          </p>
        )}
        {opening.unusual_event && (
          <p>
            <b>Unusual event:</b> {opening.unusual_event}
          </p>
        )}
      </section>
      {report.steps.map((step) => (
        <Step key={step.id} step={step} />
      ))}
      {report.glossary.length > 0 && (
        <section className="panel">
          <h2 className="panel-title">Glossary</h2>
          <Table table={{ header: ["Term", "Definition"], rows: report.glossary, title: null, note: null }} />
        </section>
      )}
      {report.notes.length > 0 && (
        <section className="panel">
          <h2 className="panel-title">Notes</h2>
          <ul>
            {report.notes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </section>
      )}
      {report.sources.length > 0 && (
        <section className="panel">
          <h2 className="panel-title">Sources</h2>
          <ul>
            {report.sources.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
