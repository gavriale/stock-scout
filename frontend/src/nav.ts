import { useEffect, useState } from "react";

// Pages are addressed by the part of the URL after "#", so no router library is needed and a
// report can be linked or bookmarked: #/ or #/valuation (the form), #/valuation/TSLA (a report),
// #/brief/TSLA (the cited brief), #/ask (the agent), #/settings (the API key).
export type Route =
  | { page: "valuation"; ticker?: string }
  | { page: "brief"; ticker?: string }
  | { page: "ask" }
  | { page: "settings" };

export function parseHash(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  switch (parts[0]) {
    case "settings":
      return { page: "settings" };
    case "valuation":
      return parts[1]
        ? { page: "valuation", ticker: decodeURIComponent(parts[1]).toUpperCase() }
        : { page: "valuation" };
    case "ask":
      return { page: "ask" };
    case "brief":
      return parts[1]
        ? { page: "brief", ticker: decodeURIComponent(parts[1]).toUpperCase() }
        : { page: "brief" };
    default:
      return { page: "valuation" };
  }
}

export const links = {
  valuation: "#/valuation",
  valuationOf: (ticker: string) => `#/valuation/${encodeURIComponent(ticker)}`,
  ask: "#/ask",
  brief: "#/brief",
  briefOf: (ticker: string) => `#/brief/${encodeURIComponent(ticker)}`,
  settings: "#/settings",
};

export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(() => parseHash(window.location.hash));
  useEffect(() => {
    const onChange = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}
