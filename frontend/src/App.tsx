import { useEffect, useRef, type ReactNode } from "react";
import AskPage from "./AskPanel";
import BriefsPage from "./BriefPanel";
import Dashboard from "./Dashboard";
import { BookIcon, ChatIcon, DocumentIcon, HomeIcon, KeyIcon, Logo, SearchIcon } from "./icons";
import ValuationPage from "./ValuationPanel";
import { links, useRoute, type Route } from "./nav";
import { SessionProvider, useSession } from "./session";
import Settings from "./Settings";

type NavItem = { page: Route["page"]; label: string; href: string; icon: ReactNode };

const MAIN_NAV: NavItem[] = [
  { page: "home", label: "Dashboard", href: links.home, icon: <HomeIcon /> },
  { page: "briefs", label: "Briefs", href: links.briefs, icon: <DocumentIcon /> },
  { page: "valuation", label: "Valuation", href: links.valuation, icon: <BookIcon /> },
  { page: "ask", label: "Ask the agent", href: links.ask, icon: <ChatIcon /> },
];
const ACCOUNT_NAV: NavItem[] = [
  { page: "settings", label: "Settings", href: links.settings, icon: <KeyIcon /> },
];

function Sidebar({ current }: { current: Route["page"] }) {
  const renderItem = (item: NavItem) => (
    <a
      key={item.page}
      href={item.href}
      className={item.page === current ? "nav-item active" : "nav-item"}
      aria-current={item.page === current ? "page" : undefined}
    >
      {item.icon}
      {item.label}
    </a>
  );
  return (
    <nav className="sidebar" aria-label="Main">
      <div className="nav-group">{MAIN_NAV.map(renderItem)}</div>
      <p className="nav-heading">Account</p>
      <div className="nav-group">{ACCOUNT_NAV.map(renderItem)}</div>
      <p className="side-note">Research leads from public data. Not investment advice.</p>
    </nav>
  );
}

function TopBar() {
  const { companies } = useSession();
  const input = useRef<HTMLInputElement>(null);

  // Ctrl+K (or Cmd+K) jumps to the search box, as in the console this layout borrows from.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        input.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  function search(event: React.FormEvent) {
    event.preventDefault();
    const ticker = (input.current?.value ?? "").trim().toUpperCase();
    if (!ticker) return;
    window.location.hash = links.brief(ticker);
    if (input.current) input.current.value = "";
  }

  return (
    <header className="topbar">
      <a className="brand" href={links.home}>
        <Logo /> Stock Scout
      </a>
      <form className="search" onSubmit={search} role="search">
        <SearchIcon />
        <input
          ref={input}
          aria-label="Search tickers"
          list="search-tickers"
          autoComplete="off"
          placeholder="Search tickers…"
        />
        <datalist id="search-tickers">
          {companies.map((c) => (
            <option key={c.ticker} value={c.ticker}>
              {c.name}
            </option>
          ))}
        </datalist>
        <kbd>Ctrl K</kbd>
      </form>
      <a className="top-link" href="/docs" target="_blank" rel="noreferrer">
        <BookIcon /> API docs
      </a>
    </header>
  );
}

function Shell() {
  const route = useRoute();
  return (
    <div className="shell">
      <TopBar />
      <Sidebar current={route.page} />
      <main className="content">
        {route.page === "home" && <Dashboard />}
        {route.page === "briefs" && <BriefsPage initialTicker={route.ticker} />}
        {route.page === "valuation" && <ValuationPage initialTicker={route.ticker} />}
        {route.page === "ask" && <AskPage />}
        {route.page === "settings" && <Settings />}
      </main>
    </div>
  );
}

export default function App() {
  return (
    <SessionProvider>
      <Shell />
    </SessionProvider>
  );
}
