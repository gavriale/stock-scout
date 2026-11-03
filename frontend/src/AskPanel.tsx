import { useEffect, useState } from "react";
import { ApiError, askAgent, type AskResponse, type ToolCall } from "./api";
import { links } from "./nav";
import { useSession } from "./session";

const MIN_QUESTION_LENGTH = 3; // the backend rejects shorter ones (app/schemas/agent.py)

const EXAMPLES = [
  "Which Space names pass the screen?",
  "How does LEU score, and why?",
  "Compare PL and RKLB on cash runway",
];

function describeArgs(args: Record<string, unknown>): string {
  return Object.entries(args)
    .map(([k, v]) => `${k}: ${String(v)}`)
    .join(", ");
}

function Steps({ calls }: { calls: ToolCall[] }) {
  if (calls.length === 0) return <p className="muted">It answered without using any tool.</p>;
  return (
    <ol className="steps">
      {calls.map((call, i) => (
        <li key={i}>
          <span className="tool">{call.name}</span>
          <span className="args">{describeArgs(call.args)}</span>
          <span className={call.ok === false ? "tag bad" : call.ok === null ? "tag" : "tag ok"}>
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
    <section className="panel" aria-live="polite">
      <h2 className="panel-title">{heading}</h2>
      {result.error && <p className="error">{result.error}</p>}
      {result.answer && <p className="answer">{result.answer}</p>}
      <h3 className="sub-title">Steps it took</h3>
      <Steps calls={result.tool_calls} />
      <p className="muted usage">
        {result.model_calls} model {result.model_calls === 1 ? "call" : "calls"},{" "}
        {result.input_tokens.toLocaleString()} input and {result.output_tokens.toLocaleString()}{" "}
        output tokens. Run {result.run_id}.
      </p>
    </section>
  );
}

export default function AskPage() {
  const { apiKey } = useSession();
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

  const key = apiKey.trim();
  const canAsk = !running && key.length > 0 && question.trim().length >= MIN_QUESTION_LENGTH;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!canAsk) return;
    setRunning(true);
    setError(null);
    setResult(null);
    try {
      setResult(await askAgent(question.trim(), key));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong.");
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="page narrow">
      <div className="page-head">
        <h1>Ask the agent</h1>
      </div>
      <p className="lead muted">
        For open questions that need several steps. It spends model tokens on every request, even
        when the data is already stored. To read one company's brief, use <a href={links.briefs}>Briefs</a>.
      </p>

      {!key && (
        <div className="notice">
          Add your API key in <a href={links.settings}>Settings</a> to ask questions.
        </div>
      )}

      <form className="panel form" onSubmit={submit}>
        <label htmlFor="question">Your request</label>
        <textarea
          id="question"
          rows={3}
          maxLength={1000}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="For example: Which Space names pass the screen?"
        />
        <div className="chips">
          {EXAMPLES.map((example) => (
            <button type="button" key={example} className="chip" onClick={() => setQuestion(example)}>
              {example}
            </button>
          ))}
        </div>
        <div className="actions">
          <button type="submit" className="btn solid" disabled={!canAsk}>
            {running ? `Working… ${seconds} s` : "Ask"}
          </button>
          <span className="muted">
            A request that built a brief used about 16,700 input and 1,600 output tokens in testing,
            roughly 5 cents.
          </span>
        </div>
      </form>

      {error && (
        <p className="notice bad" role="alert">
          {error}
        </p>
      )}
      {result && <Result result={result} />}
    </div>
  );
}
