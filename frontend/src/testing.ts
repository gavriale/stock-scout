import { vi } from "vitest";

/** A canned JSON reply. */
export function reply(body: unknown, status = 200): Promise<Response> {
  return Promise.resolve(new Response(JSON.stringify(body), { status }));
}

type Handler = (init?: RequestInit) => Promise<Response>;

/**
 * Replaces `fetch` with a router: each key is "METHOD /path" and maps to a handler. A request
 * nobody registered fails the test loudly instead of silently returning the wrong thing.
 * Returns the mock so a test can look at the calls.
 */
export function routeFetch(routes: Record<string, Handler>) {
  // The two lists every page loads at start are empty unless a test says otherwise.
  const all: Record<string, Handler> = {
    "GET /companies": () => reply([]),
    "GET /valuations": () => reply([]),
    ...routes,
  };
  return vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const key = `${init?.method ?? "GET"} ${String(input)}`;
    const handler = all[key];
    if (!handler) throw new Error(`Unexpected request: ${key}`);
    return handler(init);
  });
}
