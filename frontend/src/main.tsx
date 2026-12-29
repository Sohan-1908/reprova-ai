import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router";

import { Dashboard } from "./Dashboard";
import { EvaluationPage } from "./EvaluationPage";
import "./index.css";
import { Layout } from "./Layout";
import { Library } from "./Library";
import { PlanPage } from "./PlanPage";
import { ProjectPage } from "./ProjectPage";
import { ReportPage } from "./ReportPage";
import { RunPage } from "./RunPage";

// The PDF viewer is large, so it is only loaded when a paper is opened.
const PaperPage = lazy(() => import("./PaperPage"));

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: "/", element: <Dashboard /> },
      { path: "/workspaces/:workspaceId", element: <Library /> },
      {
        path: "/papers/:paperId",
        element: (
          <Suspense fallback={<p className="p-6 text-slate-600">Loading…</p>}>
            <PaperPage />
          </Suspense>
        ),
      },
      { path: "/plans/:planId", element: <PlanPage /> },
      { path: "/projects/:projectId", element: <ProjectPage /> },
      { path: "/runs/:runId", element: <RunPage /> },
      { path: "/runs/:runId/report", element: <ReportPage /> },
      { path: "/evaluation", element: <EvaluationPage /> },
      { path: "*", element: <p className="p-6">This page does not exist.</p> },
    ],
  },
]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={new QueryClient()}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
