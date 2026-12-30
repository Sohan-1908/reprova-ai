import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { NavLink, Link, Outlet } from "react-router";

import { DEMO, getHealth } from "./api";

function SystemStatus() {
  const health = useQuery({ queryKey: ["health"], queryFn: getHealth, refetchInterval: 10_000 });
  const [dot, text] = health.isPending
    ? ["bg-band-muted", "Checking system…"]
    : health.isError
      ? ["bg-band-run", "API or database unavailable"]
      : ["bg-band-paper", "System ready"];
  return (
    <span className="flex items-center gap-2 text-sm text-band-muted">
      <span aria-hidden className={`size-2 rounded-full ${dot}`} />
      {/* Short of space on a phone, but a problem must stay readable. */}
      <span className={health.isError ? "text-band-run" : "sr-only sm:not-sr-only"}>{text}</span>
    </span>
  );
}

/** index.html sets the theme before the first paint: the last choice, or else the system's. */
function ThemeSwitch() {
  const [dark, setDark] = useState(document.documentElement.dataset.theme === "dark");
  return (
    <button
      type="button"
      onClick={() => {
        const theme = dark ? "light" : "dark";
        document.documentElement.dataset.theme = theme;
        localStorage.setItem("theme", theme);
        setDark(!dark);
      }}
      className="rounded-md border border-band-line px-2.5 py-1 text-sm text-band-muted transition-colors hover:text-band-ink"
    >
      {dark ? "Light" : "Dark"}
      <span className="sr-only"> theme</span>
    </button>
  );
}

export function Layout() {
  return (
    <div className="flex min-h-screen flex-col bg-canvas text-ink print:bg-white">
      <header className="on-band h-14 shrink-0 border-b border-band-line bg-band text-band-ink [&_:focus-visible]:outline-band-paper print:hidden">
        <div className="flex h-full items-center justify-between gap-3 px-4 sm:px-6">
          <nav className="flex items-center gap-4 sm:gap-6">
            <Link to="/" className="flex items-center gap-2 text-lg font-bold tracking-tight">
              <svg viewBox="0 0 34 24" aria-hidden className="h-5">
                <circle cx="12" cy="12" r="10" strokeWidth="3" className="fill-none stroke-mark-paper" />
                <circle cx="22" cy="12" r="10" strokeWidth="3" className="fill-none stroke-mark-run" />
              </svg>
              Reprova AI
            </Link>
            <NavLink
              to="/evaluation"
              className={({ isActive }) =>
                `text-sm font-medium hover:text-band-ink ${isActive ? "text-band-ink" : "text-band-muted"}`
              }
            >
              Evaluation
            </NavLink>
          </nav>
          <div className="flex items-center gap-3 sm:gap-4">
            {!DEMO && <SystemStatus />}
            <ThemeSwitch />
          </div>
        </div>
      </header>
      {DEMO && (
        <p className="border-b border-line bg-accent-tint px-4 py-2 text-center text-sm print:hidden">
          Online demo: a recorded run, read-only.{" "}
          <a href={import.meta.env.VITE_REPO_URL} className="font-medium text-accent underline">
            Run Reprova on your computer
          </a>{" "}
          to use your own papers.
        </p>
      )}
      <Outlet />
    </div>
  );
}
