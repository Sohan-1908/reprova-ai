import { useQuery } from "@tanstack/react-query";
import { Link, Outlet } from "react-router";

import { getHealth } from "./api";

function SystemStatus() {
  const health = useQuery({ queryKey: ["health"], queryFn: getHealth, refetchInterval: 10_000 });
  if (health.isPending) return <span className="text-sm text-slate-600">Checking system…</span>;
  return health.isError ? (
    <span className="text-sm font-medium text-red-700">API or database unavailable</span>
  ) : (
    <span className="text-sm font-medium text-emerald-700">System ready</span>
  );
}

export function Layout() {
  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900 print:bg-white">
      <header className="border-b border-slate-200 bg-white print:hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-3">
          <nav className="flex items-baseline gap-5">
            <Link to="/" className="text-lg font-semibold">
              Reprova AI
            </Link>
            <Link to="/evaluation" className="text-indigo-700 hover:underline">
              Evaluation
            </Link>
          </nav>
          <SystemStatus />
        </div>
      </header>
      <Outlet />
    </div>
  );
}
