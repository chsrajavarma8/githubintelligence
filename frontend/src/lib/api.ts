import type { ErrorHelp } from "./types";

// Thin typed client for the local FastAPI backend. All requests are same-origin (/api, proxied by Vite in dev).

export class ApiError extends Error {
  status: number;
  code?: string;
  help?: ErrorHelp;
  constructor(status: number, message: string, code?: string, help?: ErrorHelp) {
    super(message);
    this.status = status;
    this.code = code;
    this.help = help;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, `Cannot reach the local backend (${method} /api${path}).`, "backend_unreachable", {
      code: "backend_unreachable", title: "The app's backend is not responding", message: `No response from ${method} /api${path}`,
      explanation: "The page could not connect to the local API server. It is stopped, restarting, or running on another port.",
      steps: ["Start the app again from the project folder.", "Keep that terminal window open while you use the app.", "Then reload this page."],
      example: "Windows:  .\\start.ps1\nLinux:    ./start.sh", link: null, retryable: true,
    });
  }
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const d = data as { detail?: unknown; code?: string; help?: ErrorHelp } | null;
    const msg =
      typeof d?.detail === "string"
        ? d.detail
        : Array.isArray(d?.detail)
          ? (d!.detail as { loc?: string[]; msg: string }[]).map((x) => (x.loc?.length ? `${x.loc.slice(1).join(".")}: ` : "") + x.msg).join("; ")
          : `${method} /api${path} failed with HTTP ${res.status}${res.statusText ? ` ${res.statusText}` : ""}${text && !data ? `: ${text.slice(0, 200)}` : ""}`;
    // 405, or FastAPI's generic 404, means the server has no such route: it is older than this page.
    if (res.status === 405 || (res.status === 404 && (d?.detail === "Not Found" || !d))) {
      throw new ApiError(res.status, msg, "backend_outdated", {
        code: "backend_outdated", title: "The app needs a restart", message: msg,
        explanation: "This page was updated but the app's server is still running the previous version, so it does not know this action yet.",
        steps: ["Close the terminal window running the app (or press Ctrl+C in it).", "Start it again.", "Reload this page and try again."],
        example: "Windows:  .\\start.ps1\nLinux:    ./start.sh", link: null, retryable: true,
      });
    }
    throw new ApiError(res.status, msg, d?.code, d?.help);
  }
  return data as T;
}

export const api = {
  get: <T>(p: string) => request<T>("GET", p),
  post: <T>(p: string, body: unknown = {}) => request<T>("POST", p, body),
  put: <T>(p: string, body: unknown) => request<T>("PUT", p, body),
  del: <T>(p: string) => request<T>("DELETE", p),
};

export function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") u.set(k, String(v));
  }
  const s = u.toString();
  return s ? `?${s}` : "";
}
