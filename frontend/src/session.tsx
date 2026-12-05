import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { listValuations, type StoredValuationSummary } from "./api";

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

type Session = {
  apiKey: string;
  setApiKey: (key: string) => void;
  /** Companies that have a stored valuation, newest first: the Valuation page's suggestions. */
  valuations: StoredValuationSummary[];
  /** Ask the server again (call it after a report was built, so it shows up in the list). */
  refreshValuations: () => void;
};

const SessionContext = createContext<Session | null>(null);

/** The API key and the stored valuations, shared by every page. */
export function SessionProvider({ children }: { children: ReactNode }) {
  const [apiKey, setKey] = useState(loadKey);
  const [valuations, setValuations] = useState<StoredValuationSummary[]>([]);
  const [valuationsVersion, setValuationsVersion] = useState(0);

  const setApiKey = useCallback((key: string) => {
    setKey(key);
    saveKey(key);
  }, []);

  // Best effort: the pages work without suggestions, so a failure is not shown.
  useEffect(() => {
    const key = apiKey.trim();
    if (!key) return;
    let cancelled = false;
    listValuations(key)
      .then((rows) => !cancelled && Array.isArray(rows) && setValuations(rows))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [apiKey, valuationsVersion]);

  const refreshValuations = useCallback(() => setValuationsVersion((v) => v + 1), []);

  return (
    <SessionContext.Provider
      value={{ apiKey, setApiKey, valuations, refreshValuations }}
    >
      {children}
    </SessionContext.Provider>
  );
}

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession must be used inside SessionProvider");
  return session;
}
