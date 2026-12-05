import { useState } from "react";
import ReactMarkdown from "react-markdown";
import { ApiError, askAgent, type AskResult } from "./api";
import { links } from "./nav";
import { useSession } from "./session";

type View =
  | { kind: "idle" }
  | { kind: "asking" }
  | { kind: "answered"; result: AskResult }
  | { kind: "error"; message: string };

/** Questions that need both the company's 10-K and its stored valuation. The ticker is filled in
 * from the companies that have a stored valuation, so every suggestion can be answered. */
const QUESTIONS: ((ticker: string) => string)[] = [
  (t) => `What are the main risks in ${t}'s 10-K, and does its valuation account for them?`,
  (t) => `Does ${t}'s 10-K support the growth rate its valuation assumes?`,
  (t) =>
    `How do ${t}'s balance sheet and debt in its 10-K affect the margin of safety in its valuation?`,
];

export function suggestions(tickers: string[]): string[] {
  if (tickers.length === 0) return [];
  return QUESTIONS.map((question, i) => question(tickers[i % tickers.length]));
}

const TOOL_STATE = (ok: boolean | null) => (ok === null ? "stopped" : ok ? "ok" : "failed");

export default function AskPage() {
  const { apiKey, valuations } = useSession();
  const examples = suggestions(valuations.map((v) => v.ticker));
  const [question, setQuestion] = useState("");
  const [view, setView] = useState<View>({ kind: "idle" });
  const key = apiKey.trim();
  const busy = view.kind === "asking";
  const canAsk = !busy && key.length > 0 && question.trim().length >= 3;

  async function ask(event: React.FormEvent) {
    event.preventDefault();
    if (!canAsk) return;
    setView({ kind: "asking" });
    try {
      setView({ kind: "answered", result: await askAgent(question.trim(), key) });
    } catch (e) {
      setView({ kind: "error", message: e instanceof ApiError ? e.message : "Something went wrong." });
    }
  }

  return (
    <div className="page">
      <div className="page-head">
        <h1>Ask</h1>
      </div>
      <p className="lead muted">
        A tool-calling agent answers through this service's own API. For a company that has a
        valuation it can read the stored valuation and the 10-K (it downloads and stores the 10-K,
        then reads a cited brief of it), and relate the two. It decides which tools to call, reads
        what they return and answers; the tools it called are listed under the answer. It uses
        model tokens on every step, and ingesting a 10-K writes to the database. Research lead,
        not investment advice.
      </p>

      {!key && (
        <div className="notice">
          Add your API key in <a href={links.settings}>Settings</a> to ask.
        </div>
      )}

      <form className="form" onSubmit={ask}>
        <textarea
          aria-label="Question"
          rows={3}
          maxLength={1000}
          placeholder="Ask about a company's 10-K and its valuation"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        {examples.length > 0 ? (
          <div className="chips">
            {examples.map((example) => (
              <button key={example} type="button" className="chip" onClick={() => setQuestion(example)}>
                {example}
              </button>
            ))}
          </div>
        ) : (
          <p className="muted">
            Questions about a company's 10-K and its valuation need a stored valuation: build one on
            the <a href={links.valuation}>Valuation</a> page first, and suggestions appear here.
          </p>
        )}
        <div className="actions">
          <button type="submit" className="btn solid" disabled={!canAsk}>
            {busy ? "Asking…" : "Ask"}
          </button>
        </div>
      </form>

      {view.kind === "asking" && (
        <p className="notice" aria-live="polite">
          The agent is working: each tool call is a real request…
        </p>
      )}
      {view.kind === "error" && (
        <p className="notice bad" role="alert">
          {view.message}
        </p>
      )}
      {view.kind === "answered" && (
        <>
          <section className="panel" aria-label="Answer">
            <h3 className="panel-title">
              Answer
              <span className={view.result.status === "ok" ? "tag ok" : "tag bad"}>
                {view.result.status}
              </span>
            </h3>
            {/* The model writes Markdown (**bold**, "- " bullets): render it, never raw HTML. */}
            <div className="markdown">
              <ReactMarkdown>{view.result.answer || "(no answer)"}</ReactMarkdown>
            </div>
            {view.result.error && <p className="muted">{view.result.error}</p>}
            <p className="muted">
              {view.result.model_calls} model call(s) · {view.result.input_tokens} tokens in,{" "}
              {view.result.output_tokens} out
            </p>
          </section>
          <section className="panel" aria-label="Tools the agent called">
            <h3 className="panel-title">Tools the agent called</h3>
            {view.result.tool_calls.length === 0 ? (
              <p className="muted">It answered without calling a tool.</p>
            ) : (
              <ol className="numbered">
                {view.result.tool_calls.map((call, i) => (
                  <li key={i}>
                    <code>{call.name}</code>{" "}
                    <span className="muted">{JSON.stringify(call.args)}</span>{" "}
                    <span className={call.ok ? "tag ok" : "tag bad"}>{TOOL_STATE(call.ok)}</span>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </>
      )}
    </div>
  );
}
