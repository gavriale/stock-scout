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

const EXAMPLES = [
  "Which themes can you screen?",
  "Which Nuclear Energy names pass the screen?",
  "Give me a brief on LEU.",
];

const TOOL_STATE = (ok: boolean | null) => (ok === null ? "stopped" : ok ? "ok" : "failed");

export default function AskPage() {
  const { apiKey } = useSession();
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
        A tool-calling agent answers through this service's own API. It decides which tools to call
        (list themes, screen a theme, get a score, ingest a 10-K, generate a brief, get a stored valuation), reads what they
        return and answers; the tools it called are listed under the answer. It uses model tokens
        on every step, and screening or ingesting writes to the database. Research lead, not
        investment advice.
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
          placeholder="For example: Which Nuclear Energy names pass the screen?"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <div className="chips">
          {EXAMPLES.map((example) => (
            <button key={example} type="button" className="chip" onClick={() => setQuestion(example)}>
              {example}
            </button>
          ))}
        </div>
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
