import { useEffect, useState } from "react";

// Pages are addressed by the part of the URL after "#", so no router library is needed and a
// page can be linked or bookmarked: #/ (dashboard), #/briefs, #/briefs/PL, #/ask, #/settings.
export type Route =
  | { page: "home" }
  | { page: "briefs"; ticker?: string }
  | { page: "ask" }
  | { page: "settings" };

export function parseHash(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  switch (parts[0]) {
    case "briefs":
      return parts[1] ? { page: "briefs", ticker: decodeURIComponent(parts[1]).toUpperCase() } : { page: "briefs" };
    case "ask":
      return { page: "ask" };
    case "settings":
      return { page: "settings" };
    default:
      return { page: "home" };
  }
}

export const links = {
  home: "#/",
  briefs: "#/briefs",
  brief: (ticker: string) => `#/briefs/${encodeURIComponent(ticker)}`,
  ask: "#/ask",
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
