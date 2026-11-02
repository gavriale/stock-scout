import { useEffect, useState } from "react";
import { ApiError, askAgent, type AskResponse, type ToolCall } from "./api";

const KEY_STORAGE = "stock-scout-api-key";
const MIN_QUESTION_LENGTH = 3; // the backend rejects shorter ones (app/schemas/agent.py)

const EXAMPLES = [
  "Which Space names pass the screen?",
  "Brief me on PL",
  "How does LEU score, and why?",
];

// Reading localStorage can throw (private windows, blocked storage); the page works without it.
function loadKey(): string {
  try {
    return localStorage.getItem(KEY_STORAGE) ?? "";
  } catch {
    return "";
  }
}
function saveKey(key: string): void {
  try {
    localStorage.setItem(KEY_STORAGE, key);
  } catch {
    // ignore
  }
}

function describeArgs(args: Record<string, unknown>): string {
  const parts = Object.entries(args).map(([k, v]) => `${k}: ${String(v)}`);
  return parts.join(", ");
}

function Steps({ calls }: { calls: ToolCall[] }) {
  if (calls.length === 0) return <p className="muted">It answered without using any tool.</p>;
  return (
    <ol className="steps">
      {calls.map((call, i) => (
        <li key={i}>
          <span className="tool">{call.name}</span>
          <span className="args">{describeArgs(call.args)}</span>
          <span className={call.ok === false ? "badge bad" : call.ok === null ? "badge" : "badge ok"}>
            {call.ok === false ? "failed" : call.ok === null ? "not run" : "done"}
          </span>
        </li>
      ))}
    </ol>
  );
}

function Result({ result }: { result: AskResponse }) {
  const heading =
    result.status === "ok"
      ? "Answer"
      : result.status === "max_steps"
        ? "Stopped at the step limit"
        : "The model could not finish";
  return (
    <section className="card" aria-live="polite">
      <h2>{heading}</h2>
      {result.error && <p className="error">{result.error}</p>}
      {result.answer && <p className="answer">{result.answer}</p>}
      <h3>Steps it took</h3>
      <Steps calls={result.tool_calls} />
      <p className="muted usage">
        {result.model_calls} model {result.model_calls === 1 ? "call" : "calls"},{" "}
        {result.input_tokens.toLocaleString()} input and {result.output_tokens.toLocaleString()}{" "}
        output tokens. Run {result.run_id}.
      </p>
    </section>
  );
}

export default function App() {
  const [apiKey, setApiKey] = useState(loadKey);
  const [question, setQuestion] = useState("");
  const [running, setRunning] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [result, setResult] = useState<AskResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  // A visible clock: a run can take a minute, and a silent page looks frozen.
  useEffect(() => {
    if (!running) return;
    setSeconds(0);
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [running]);

  const canAsk =
    !running && apiKey.trim().length > 0 && question.trim().length >= MIN_QUESTION_LENGTH;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!canAsk) return;
    saveKey(apiKey);
    setRunning(true);
    setError(null);
    setResult(null);
    try {
      setResult(await askAgent(question.trim(), apiKey.trim()));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong.");
    } finally {
      setRunning(false);
    }
  }

  return (
    <main>
      <header>
        <h1>Stock Scout</h1>
        <p className="muted">
          Ask in plain words. The agent decides what to fetch, screen and read, then answers with
          its sources. Research leads, not investment advice.
        </p>
      </header>

      <form className="card" onSubmit={submit}>
        <label htmlFor="api-key">API key</label>
        <input
          id="api-key"
          type="password"
          autoComplete="off"
          value={apiKey}
          onChange={(e) => setApiKey(e.target.value)}
        />

        <label htmlFor="question">Your request</label>
        <textarea
          id="question"
          rows={3}
          maxLength={1000}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="For example: Brief me on PL"
        />
        <div className="examples">
          {EXAMPLES.map((example) => (
            <button type="button" key={example} className="chip" onClick={() => setQuestion(example)}>
              {example}
            </button>
          ))}
        </div>

        <div className="actions">
          <button type="submit" disabled={!canAsk}>
            {running ? `Working… ${seconds} s` : "Ask"}
          </button>
          <span className="muted">
            Each request calls Claude and uses tokens; a request that builds a brief used about
            10,000 input tokens in testing.
          </span>
        </div>
      </form>

      {error && (
        <p className="card error" role="alert">
          {error}
        </p>
      )}
      {result && <Result result={result} />}
    </main>
  );
}
