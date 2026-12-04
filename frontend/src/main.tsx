import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Layout } from "@/components/Layout";
import { Chaos } from "@/pages/Chaos";
import { Evaluation } from "@/pages/Evaluation";
import { IncidentDetail } from "@/pages/IncidentDetail";
import { Incidents } from "@/pages/Incidents";
import { Overview } from "@/pages/Overview";
import { RuleDetail } from "@/pages/RuleDetail";
import { Rules } from "@/pages/Rules";
import { useStreamConnection } from "@/stream/store";
import "./index.css";

// Data refreshes on SSE events (stream/store.ts), not on timers or focus.
const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: 1, refetchOnWindowFocus: false, staleTime: Infinity },
  },
});

function App() {
  useStreamConnection();
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Overview />} />
        <Route path="rules" element={<Rules />} />
        <Route path="rules/:id" element={<RuleDetail />} />
        <Route path="incidents" element={<Incidents />} />
        <Route path="incidents/:id" element={<IncidentDetail />} />
        <Route path="chaos" element={<Chaos />} />
        <Route path="evaluation" element={<Evaluation />} />
      </Route>
    </Routes>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
