import { useState } from "react";
import AskPanel from "./AskPanel";
import BriefPanel from "./BriefPanel";

const KEY_STORAGE = "stock-scout-api-key";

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

export default function App() {
  const [apiKey, setApiKey] = useState(loadKey);

  function changeKey(value: string) {
    setApiKey(value);
    saveKey(value);
  }

  return (
    <main>
      <header>
        <h1>Stock Scout</h1>
        <p className="muted">
          Research leads from public filings and market data, with sources. Not investment advice.
        </p>
      </header>

      <section className="card">
        <label htmlFor="api-key">API key</label>
        <input
          id="api-key"
          type="password"
          autoComplete="off"
          value={apiKey}
          onChange={(e) => changeKey(e.target.value)}
        />
      </section>

      <BriefPanel apiKey={apiKey} />
      <AskPanel apiKey={apiKey} />
    </main>
  );
}
