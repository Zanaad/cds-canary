import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <header className="flex h-12 items-center gap-3 border-b border-border bg-panel px-4">
      <span className="font-semibold">CDS Canary</span>
      <span className="rounded border border-text px-2 py-0.5 font-mono text-xs font-semibold">
        SIMULATION — NOT FOR CLINICAL USE
      </span>
    </header>
  </StrictMode>,
);
