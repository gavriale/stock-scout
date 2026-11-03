import { useSession } from "./session";

export default function Settings() {
  const { apiKey, setApiKey } = useSession();
  return (
    <div className="page narrow">
      <div className="page-head">
        <h1>Settings</h1>
      </div>
      <section className="panel form">
        <h2 className="panel-title">API key</h2>
        <p className="muted">
          The key this page sends to the server with every request. It is kept in this browser only.
          For local use the default is <code>dev-local-key</code>; it is the same key the API docs
          page asks for.
        </p>
        <label htmlFor="api-key">API key</label>
        <input
          id="api-key"
          type="password"
          autoComplete="off"
          value={apiKey}
          onChange={(e) => setApiKey(e.target.value)}
        />
        <p className="muted">
          This is not your Anthropic key. That one stays on the server and never reaches the page.
        </p>
      </section>
    </div>
  );
}
