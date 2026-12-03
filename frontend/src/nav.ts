import { useEffect, useState } from "react";

// Pages are addressed by the part of the URL after "#", so no router library is needed and a
// report can be linked or bookmarked: #/ or #/valuation (the form), #/valuation/TSLA (a report),
// #/settings (the API key).
export type Route = { page: "valuation"; ticker?: string } | { page: "settings" };

export function parseHash(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  switch (parts[0]) {
    case "settings":
      return { page: "settings" };
    case "valuation":
      return parts[1]
        ? { page: "valuation", ticker: decodeURIComponent(parts[1]).toUpperCase() }
        : { page: "valuation" };
    default:
      return { page: "valuation" };
  }
}

export const links = {
  valuation: "#/valuation",
  valuationOf: (ticker: string) => `#/valuation/${encodeURIComponent(ticker)}`,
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
