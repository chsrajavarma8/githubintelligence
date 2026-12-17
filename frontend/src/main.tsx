import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./App";
import { BrowserRouter } from "react-router-dom";
import { ToastProvider } from "./components/ui";
import "./index.css";

// Apply the saved theme before the first paint to avoid a flash.
const saved = localStorage.getItem("ghi-theme") || "light";
document.documentElement.dataset.theme =
  saved === "dark" || (saved === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches) ? "dark" : "light";

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 15_000, retry: 1, refetchOnWindowFocus: false } },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <ToastProvider>
          <App />
        </ToastProvider>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
