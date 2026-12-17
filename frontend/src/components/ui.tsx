import {
  Children, createContext, forwardRef, isValidElement, useCallback, useContext, useEffect, useId, useRef, useState,
  type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes,
} from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import {
  AlertTriangle, Check, ChevronDown, ChevronLeft, ChevronRight, CircleAlert, CircleCheck, Copy, Info, Loader2,
  OctagonAlert, X,
} from "lucide-react";
import { cn } from "@/lib/format";
import type { ErrorHelp, Severity } from "@/lib/types";

// --- Motion helpers -----------------------------------------------------------------------
/** Keeps an element mounted while its exit animation plays. */
export function usePresence(open: boolean, exitMs = 150) {
  const [mounted, setMounted] = useState(open);
  const [closing, setClosing] = useState(false);
  useEffect(() => {
    if (open) {
      setMounted(true);
      setClosing(false);
      return;
    }
    if (!mounted) return;
    setClosing(true);
    const t = setTimeout(() => { setMounted(false); setClosing(false); }, exitMs);
    return () => clearTimeout(t);
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  return { mounted, closing };
}

export function useClickOutside(ref: React.RefObject<HTMLElement | null>, onOutside: () => void, active = true) {
  useEffect(() => {
    if (!active) return;
    const h = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && onOutside();
    const k = (e: KeyboardEvent) => e.key === "Escape" && onOutside();
    document.addEventListener("mousedown", h);
    document.addEventListener("keydown", k);
    return () => { document.removeEventListener("mousedown", h); document.removeEventListener("keydown", k); };
  }, [ref, onOutside, active]);
}

// --- Button -------------------------------------------------------------------------------
type Variant = "primary" | "secondary" | "ghost" | "danger" | "soft";
export const Button = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md" | "icon"; loading?: boolean }>(
  ({ className, variant = "secondary", size = "md", loading, disabled, children, ...p }, ref) => (
    <button
      ref={ref}
      disabled={disabled || loading}
      className={cn(
        "inline-flex items-center justify-center gap-1.5 rounded-lg font-semibold whitespace-nowrap cursor-pointer select-none",
        "transition-[background-color,color,border-color,box-shadow,transform] duration-150 active:scale-[0.97]",
        "disabled:opacity-50 disabled:cursor-not-allowed disabled:active:scale-100",
        size === "sm" && "h-8 px-3 text-sm",
        size === "md" && "h-10 px-4 text-[15px]",
        size === "icon" && "size-9 p-0",
        variant === "primary" && "bg-accent text-accent-fg shadow-[var(--shadow)] hover:brightness-110",
        variant === "secondary" && "border border-border-strong/60 bg-surface text-fg hover:bg-surface-2 hover:border-border-strong",
        variant === "soft" && "bg-accent-soft text-fg hover:bg-sand/60",
        variant === "ghost" && "text-muted hover:bg-surface-2 hover:text-fg",
        variant === "danger" && "border border-critical/50 text-critical hover:bg-critical hover:text-surface",
        className,
      )}
      {...p}
    >
      {loading && <Loader2 className="size-4 animate-spin" />}
      {children}
    </button>
  ),
);

// --- Inputs ------------------------------------------------------------------------------
const field = "rounded-lg border border-border bg-surface text-fg placeholder:text-subtle transition-[border-color,box-shadow] duration-150 hover:border-border-strong focus:outline-none focus:border-accent focus:ring-2 focus:ring-accent/25";

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(({ className, ...p }, ref) => (
  <input ref={ref} className={cn("h-10 w-full px-3 text-[15px]", field, className)} {...p} />
));

/** Native select restyled (keeps keyboard + mobile behaviour) with a custom chevron. */
// Custom dropdown with the same API as a native <select> (value, onChange(e) with e.target.value, <option> children).
type Opt = { value: string; label: ReactNode; text: string; disabled?: boolean };
function textOf(n: ReactNode): string {
  if (n == null || typeof n === "boolean") return "";
  if (typeof n === "string" || typeof n === "number") return String(n);
  if (Array.isArray(n)) return n.map(textOf).join("");
  if (isValidElement(n)) return textOf((n.props as { children?: ReactNode }).children);
  return "";
}
function collectOptions(children: ReactNode, out: Opt[] = []): Opt[] {
  Children.forEach(children, (c) => {
    if (!isValidElement(c)) return;
    const props = c.props as { value?: string | number; children?: ReactNode; disabled?: boolean };
    if (c.type === "option") {
      const label = props.children;
      out.push({ value: String(props.value ?? textOf(label)), label, text: textOf(label), disabled: props.disabled });
    } else if (props.children) collectOptions(props.children, out);
  });
  return out;
}

export function Select({ className, children, value, onChange, disabled, ...p }: SelectHTMLAttributes<HTMLSelectElement>) {
  const options = collectOptions(children);
  const current = String(value ?? options[0]?.value ?? "");
  const selected = options.find((o) => o.value === current) ?? options[0];
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [query, setQuery] = useState("");
  const [pos, setPos] = useState<{ left: number; top?: number; bottom?: number; width: number; maxH: number } | null>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  const listId = useId();
  const searchable = options.length > 8;
  const shown = query ? options.filter((o) => o.text.toLowerCase().includes(query.toLowerCase())) : options;
  const { mounted, closing } = usePresence(open, 120);
  const typed = useRef({ s: "", t: 0 });

  const place = useCallback(() => {
    const r = btn.current?.getBoundingClientRect();
    if (!r) return;
    const below = window.innerHeight - r.bottom - 12, above = r.top - 12;
    const up = below < 220 && above > below;
    const width = Math.max(r.width, 200);
    const left = Math.min(r.left, window.innerWidth - width - 8);
    setPos(up ? { left, bottom: window.innerHeight - r.top + 6, width, maxH: Math.min(320, above) }
              : { left, top: r.bottom + 6, width, maxH: Math.min(320, below) });
  }, []);
  const openList = () => {
    if (disabled) return;
    place();
    setQuery("");
    setActive(Math.max(0, options.findIndex((o) => o.value === current)));
    setOpen(true);
  };
  const close = (focus = true) => { setOpen(false); if (focus) btn.current?.focus(); };
  const choose = (o: Opt | undefined) => {
    if (!o || o.disabled) return;
    if (o.value !== current) onChange?.({ target: { value: o.value }, currentTarget: { value: o.value } } as unknown as React.ChangeEvent<HTMLSelectElement>);
    close();
  };
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!btn.current?.contains(t) && !pop.current?.contains(t)) close(false);
    };
    const onMove = (e: Event) => { if (!pop.current?.contains(e.target as Node)) place(); };
    document.addEventListener("mousedown", onDoc);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", onMove, true);
    return () => { document.removeEventListener("mousedown", onDoc); window.removeEventListener("resize", place); window.removeEventListener("scroll", onMove, true); };
  }, [open, place]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (open) pop.current?.querySelector<HTMLElement>(`[data-idx="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active, open]);

  const onKey = (e: React.KeyboardEvent) => {
    const move = (d: number) => {
      e.preventDefault();
      if (!open) return openList();
      let i = active;
      for (let k = 0; k < shown.length; k++) { i = (i + d + shown.length) % shown.length; if (!shown[i].disabled) break; }
      setActive(i);
    };
    if (e.key === "ArrowDown") move(1);
    else if (e.key === "ArrowUp") move(-1);
    else if (e.key === "Home" && open) { e.preventDefault(); setActive(0); }
    else if (e.key === "End" && open) { e.preventDefault(); setActive(shown.length - 1); }
    else if (e.key === "Enter" || (e.key === " " && !searchable)) { e.preventDefault(); open ? choose(shown[active]) : openList(); }
    else if (e.key === "Escape" && open) { e.preventDefault(); close(); }
    else if (e.key === "Tab" && open) close(false);
    else if (!searchable && e.key.length === 1 && /\S/.test(e.key)) {
      const now = Date.now();
      typed.current = { s: (now - typed.current.t < 700 ? typed.current.s : "") + e.key.toLowerCase(), t: now };
      const i = shown.findIndex((o) => o.text.toLowerCase().startsWith(typed.current.s));
      if (i >= 0) { setActive(i); if (!open) choose(shown[i]); }
    }
  };

  return (
    <span className={cn("relative inline-flex", className?.includes("w-full") && "w-full")}>
      <button
        ref={btn} type="button" disabled={disabled} onClick={() => (open ? close() : openList())} onKeyDown={onKey}
        aria-haspopup="listbox" aria-expanded={open} aria-controls={open ? listId : undefined}
        aria-label={p["aria-label"] ? `${p["aria-label"]}: ${selected?.text ?? ""}` : undefined} title={p.title}
        className={cn("h-10 inline-flex items-center gap-2 pl-3 pr-9 text-[15px] text-left cursor-pointer disabled:cursor-default disabled:opacity-60 whitespace-nowrap", field,
          open && "border-accent ring-2 ring-accent/25", className)}>
        <span className="truncate">{selected?.label ?? ""}</span>
      </button>
      <ChevronDown className={cn("pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 size-4 text-muted transition-transform duration-200", open && "rotate-180")} />
      {mounted && pos && createPortal(
        <div ref={pop} onKeyDown={onKey}
          style={{ position: "fixed", left: pos.left, top: pos.top, bottom: pos.bottom, minWidth: pos.width, maxWidth: Math.max(pos.width, 360) }}
          className={cn("z-[95] rounded-xl border bg-surface text-fg shadow-[var(--shadow-pop)] overflow-hidden", closing ? "anim-pop-out" : "anim-pop-in")}>
          {searchable && (
            <div className="p-2 border-b">
              <input autoFocus value={query} onChange={(e) => { setQuery(e.target.value); setActive(0); }} placeholder="Type to filter…" aria-label="Filter options"
                className={cn("h-9 w-full px-3 text-[15px]", field)} />
            </div>
          )}
          <ul id={listId} role="listbox" aria-label={p["aria-label"]} className="overflow-auto py-1" style={{ maxHeight: pos.maxH - (searchable ? 54 : 0) }}>
            {shown.length === 0 && <li className="px-3.5 py-2 text-[15px] text-muted">No matches</li>}
            {shown.map((o, i) => {
              const sel = o.value === current;
              return (
                <li key={o.value + i} data-idx={i} role="option" aria-selected={sel} aria-disabled={o.disabled}
                  onMouseEnter={() => setActive(i)} onMouseDown={(e) => e.preventDefault()} onClick={() => choose(o)}
                  className={cn("mx-1 flex items-center gap-2 rounded-md px-2.5 py-2 text-[15px] cursor-pointer transition-colors duration-100",
                    i === active && "bg-surface-2", sel && "font-bold", o.disabled && "opacity-50 cursor-default")}>
                  <Check className={cn("size-4 shrink-0 text-accent transition-opacity", sel ? "opacity-100" : "opacity-0")} />
                  <span className="truncate">{o.label}</span>
                </li>
              );
            })}
          </ul>
        </div>,
        document.body,
      )}
    </span>
  );
}

export function Checkbox({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: ReactNode; disabled?: boolean }) {
  return (
    <label className={cn("inline-flex items-center gap-2 text-[15px] select-none", disabled ? "opacity-60" : "cursor-pointer")}>
      <button
        type="button" role="checkbox" aria-checked={checked} disabled={disabled} onClick={() => onChange(!checked)}
        className={cn("grid place-items-center size-[18px] rounded border transition-colors duration-150",
          checked ? "bg-accent border-accent text-accent-fg" : "bg-surface border-border-strong")}
      >
        <Check className={cn("size-3 transition-transform duration-150", checked ? "scale-100" : "scale-0")} strokeWidth={3} />
      </button>
      {label}
    </label>
  );
}

export function Toggle({ checked, onChange, label, description, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; description?: ReactNode; disabled?: boolean }) {
  return (
    <label className={cn("flex items-start justify-between gap-4 py-3", disabled ? "opacity-60" : "cursor-pointer")}>
      <span>
        <span className="block text-[15px] font-semibold">{label}</span>
        {description && <span className="block text-sm text-muted mt-0.5">{description}</span>}
      </span>
      <button
        type="button" role="switch" aria-checked={checked} aria-label={label} disabled={disabled} onClick={() => onChange(!checked)}
        className={cn("relative mt-0.5 h-6 w-11 shrink-0 rounded-full transition-colors duration-200", checked ? "bg-accent" : "bg-border")}
      >
        <span className={cn("absolute top-0.5 size-5 rounded-full bg-surface shadow transition-[left] duration-200 ease-[var(--ease-out-soft)]", checked ? "left-[22px]" : "left-0.5")} />
      </button>
    </label>
  );
}

// --- Layout primitives -------------------------------------------------------------------
export function Card({ className, children, ...p }: { className?: string; children: ReactNode } & React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("rounded-xl border bg-surface shadow-[var(--shadow)]", className)} {...p}>{children}</div>;
}

export function CardHeader({ title, description, actions, className, icon: Icon }: { title: ReactNode; description?: ReactNode; actions?: ReactNode; className?: string; icon?: typeof Info }) {
  return (
    <div className={cn("flex flex-wrap items-start justify-between gap-3 px-5 pt-5 pb-3", className)}>
      <div className="min-w-0 flex items-start gap-2.5">
        {Icon && <span className="mt-0.5 grid place-items-center size-7 rounded-lg bg-accent-soft text-muted shrink-0"><Icon className="size-4" /></span>}
        <div className="min-w-0">
          <h3 className="text-lg font-bold leading-tight">{title}</h3>
          {description && <p className="text-sm text-muted mt-0.5">{description}</p>}
        </div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2 shrink-0 max-w-full">{actions}</div>}
    </div>
  );
}

export function PageHeader({ title, description, actions, eyebrow }: { title: string; description?: ReactNode; actions?: ReactNode; eyebrow?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4 mb-6">
      <div className="min-w-0">
        {eyebrow && <div className="text-sm font-semibold uppercase tracking-wider text-subtle mb-1">{eyebrow}</div>}
        <h1 className="text-3xl font-bold tracking-tight">{title}</h1>
        {description && <p className="text-[15px] text-muted mt-1.5 max-w-3xl">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export type Tone = "neutral" | "accent" | "good" | "warning" | "serious" | "critical" | "outline";
export function Badge({ children, tone = "neutral", className, title }: { children: ReactNode; tone?: Tone; className?: string; title?: string }) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[13px] font-semibold leading-5 whitespace-nowrap",
        tone === "neutral" && "bg-surface-2 text-muted",
        tone === "outline" && "border border-border-strong/70 text-muted",
        tone === "accent" && "bg-accent-soft text-fg",
        tone === "good" && "border border-good/50 bg-good/12 text-fg",
        tone === "warning" && "bg-sand/55 text-fg",
        tone === "serious" && "bg-serious text-surface",
        tone === "critical" && "bg-critical text-surface",
        className,
      )}
    >
      {children}
    </span>
  );
}

export const SEVERITY: Record<Severity, { tone: Tone; Icon: typeof Info; text: string; rank: number }> = {
  critical: { tone: "critical", Icon: OctagonAlert, text: "Critical", rank: 4 },
  high: { tone: "serious", Icon: AlertTriangle, text: "High", rank: 3 },
  medium: { tone: "warning", Icon: CircleAlert, text: "Medium", rank: 2 },
  low: { tone: "outline", Icon: Info, text: "Low", rank: 1 },
};
/** Severity always ships with icon + label, never colour alone. */
export function SeverityBadge({ severity }: { severity: Severity | string }) {
  const s = SEVERITY[severity as Severity] ?? SEVERITY.low;
  return (
    <Badge tone={s.tone}>
      <s.Icon className="size-3.5" />
      {s.text}
    </Badge>
  );
}

export function scoreTone(v: number | null | undefined): Tone {
  if (v === null || v === undefined) return "neutral";
  return v >= 80 ? "good" : v >= 60 ? "warning" : v >= 40 ? "serious" : "critical";
}
export const scoreWord = (v: number) => (v >= 80 ? "Good" : v >= 60 ? "Fair" : v >= 40 ? "Weak" : "Poor");

export function ScoreBadge({ value, className }: { value: number | null | undefined; className?: string }) {
  if (value === null || value === undefined) return <Badge className={className}>Not analysed</Badge>;
  return (
    <Badge tone={scoreTone(value)} className={cn("tabular", className)} title={scoreWord(value)}>
      {Math.round(value)} · {scoreWord(value)}
    </Badge>
  );
}

/** Horizontal meter with the value as text next to it. */
export function ScoreBar({ label, value, hint }: { label: string; value: number | null | undefined; hint?: string }) {
  return (
    <div className="grid grid-cols-[minmax(0,10rem)_1fr_2.5rem] items-center gap-3 py-1.5" title={hint}>
      <span className="text-[15px] text-muted truncate">{label}</span>
      <div className="h-2 rounded-full bg-surface-2 overflow-hidden">
        {value !== null && value !== undefined && (
          <div className="h-full rounded-full transition-[width] duration-700 ease-[var(--ease-out-soft)]" style={{ width: `${Math.max(2, value)}%`, background: "var(--series-1)" }} />
        )}
      </div>
      <span className="text-[15px] font-bold tabular text-right">{value === null || value === undefined ? "—" : Math.round(value)}</span>
    </div>
  );
}

export function ProgressBar({ value, label, className }: { value?: number | null; label?: string; className?: string }) {
  const indeterminate = value === null || value === undefined;
  return (
    <div className={cn("h-1.5 w-full rounded-full bg-surface-2 overflow-hidden", className)} role="progressbar"
      aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={indeterminate ? undefined : Math.round(value! * 100)}>
      <div className={cn("h-full rounded-full bg-accent", indeterminate ? "w-2/5 progress-indeterminate" : "transition-[width] duration-500 ease-[var(--ease-out-soft)]")}
        style={indeterminate ? undefined : { width: `${Math.max(3, Math.min(100, value! * 100))}%` }} />
    </div>
  );
}

export function Stat({ label, value, sub, href, icon: Icon }: { label: string; value: ReactNode; sub?: ReactNode; href?: string; icon?: typeof Info }) {
  const inner = (
    <>
      <div className="flex items-center gap-1.5 text-sm text-muted">{Icon && <Icon className="size-4" />}{label}</div>
      <div className="mt-1 text-2xl font-bold tabular tracking-tight">{value}</div>
      {sub && <div className="mt-0.5 text-sm text-subtle">{sub}</div>}
    </>
  );
  return href ? (
    <a href={href} target="_blank" rel="noreferrer" className="block px-5 py-4 hover:bg-surface-2 rounded-xl transition-colors">{inner}</a>
  ) : (
    <div className="px-5 py-4">{inner}</div>
  );
}

// --- States -------------------------------------------------------------------------------
export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn("size-4 animate-spin text-muted", className)} />;
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="space-y-3 py-6" aria-busy="true" aria-label={label}>
      <Skeleton className="h-5 w-1/3" />
      <Skeleton className="h-4 w-2/3" />
      <Skeleton className="h-4 w-1/2" />
      <span className="sr-only">{label}</span>
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("skeleton rounded-md", className)} />;
}

export function EmptyState({ icon: Icon = Info, title, description, action }: { icon?: typeof Info; title: string; description?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-12 px-6 anim-fade-in">
      <span className="grid place-items-center size-12 rounded-full bg-accent-soft mb-3"><Icon className="size-6 text-muted" /></span>
      <div className="text-lg font-bold">{title}</div>
      {description && <div className="text-[15px] text-muted mt-1 max-w-md">{description}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/** Full explanation of an error: what happened, why, numbered fix steps, a code example and the right link. */
export function ErrorHelpPanel({ help, onRetry, retryLabel = "Try again", retrying, className }: {
  help: ErrorHelp; onRetry?: () => void; retryLabel?: string; retrying?: boolean; className?: string;
}) {
  return (
    <div className={cn("rounded-xl border border-critical/40 bg-surface p-4 sm:p-5 text-[15px] anim-fade-in", className)} role="alert">
      <div className="flex items-start gap-3">
        <OctagonAlert className="size-5 text-critical mt-0.5 shrink-0" />
        <div className="flex-1 min-w-0">
          <div className="font-bold text-base">{help.title}</div>
          <code className="mt-1 block text-sm text-muted break-words">{help.message}</code>
          <p className="mt-2 leading-relaxed">{help.explanation}</p>
        </div>
      </div>
      <div className="mt-3 grid gap-4 md:grid-cols-2 md:pl-8">
        <div>
          <div className="text-sm font-bold uppercase tracking-wider text-subtle mb-1.5">How to fix it</div>
          <ol className="space-y-1.5">
            {help.steps.map((s, i) => (
              <li key={i} className="flex gap-2.5"><span className="grid place-items-center size-6 shrink-0 rounded-full bg-surface-2 text-sm font-bold tabular">{i + 1}</span><span className="pt-0.5">{s}</span></li>
            ))}
          </ol>
        </div>
        {help.example && (
          <div className="min-w-0">
            <div className="text-sm font-bold uppercase tracking-wider text-subtle mb-1.5">Example</div>
            <div className="relative">
              <pre className="rounded-lg border bg-surface-2 px-4 py-3 pr-12 text-sm font-semibold whitespace-pre-wrap break-words">{help.example}</pre>
              <CopyButton text={help.example} label="Copy example" className="absolute top-1.5 right-1.5" />
            </div>
          </div>
        )}
      </div>
      {(onRetry || help.link) && (
        <div className="mt-4 flex flex-wrap gap-2 md:pl-8">
          {onRetry && <Button variant="primary" size="sm" onClick={onRetry} loading={retrying}>{retryLabel}</Button>}
          {help.link && <a href={help.link.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg border text-sm font-semibold hover:bg-surface-2 transition-colors">{help.link.label} ↗</a>}
        </div>
      )}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const msg = error instanceof Error ? error.message : String(error);
  const help = (error as { help?: ErrorHelp } | null)?.help;
  if (help) return <ErrorHelpPanel help={{ ...help, message: msg }} onRetry={onRetry} />;
  return (
    <div className="flex items-start gap-3 rounded-xl border border-critical/40 bg-surface p-4 text-[15px] anim-fade-in" role="alert">
      <OctagonAlert className="size-5 text-critical mt-0.5 shrink-0" />
      <div className="flex-1">
        <div className="font-bold">Something went wrong</div>
        <div className="text-muted mt-0.5 break-words">{msg}</div>
      </div>
      {onRetry && <Button size="sm" onClick={onRetry}>Retry</Button>}
    </div>
  );
}

export function Notice({ tone = "info", children, className }: { tone?: "info" | "warning" | "good" | "danger"; children: ReactNode; className?: string }) {
  const Icon = tone === "warning" ? AlertTriangle : tone === "danger" ? OctagonAlert : tone === "good" ? CircleCheck : Info;
  return (
    <div className={cn("flex items-start gap-2.5 rounded-xl border p-3.5 text-[15px] anim-fade-in",
      tone === "warning" && "border-taupe bg-sand/35",
      tone === "danger" && "border-critical/60 bg-sand/45",
      tone === "info" && "border-border bg-accent-soft/70",
      tone === "good" && "border-good/50 bg-good/10", className)}>
      <Icon className={cn("size-4.5 mt-0.5 shrink-0", tone === "danger" ? "text-critical" : "text-muted")} />
      <div className="flex-1 min-w-0">{children}</div>
    </div>
  );
}

// --- Collapse / disclosure ----------------------------------------------------------------
export function Collapse({ open, children, className }: { open: boolean; children: ReactNode; className?: string }) {
  return (
    <div className="collapse-grid" data-open={open} aria-hidden={!open}>
      <div className={className}>{children}</div>
    </div>
  );
}

// --- Dropdown menu ------------------------------------------------------------------------
export function Dropdown({ trigger, children, align = "right", className, open: controlled, onOpenChange, label }: {
  trigger: (p: { open: boolean; toggle: () => void }) => ReactNode;
  children: ReactNode | ((close: () => void) => ReactNode);
  align?: "left" | "right"; className?: string; open?: boolean; onOpenChange?: (o: boolean) => void; label?: string;
}) {
  const [inner, setInner] = useState(false);
  const open = controlled ?? inner;
  const setOpen = useCallback((o: boolean) => (onOpenChange ? onOpenChange(o) : setInner(o)), [onOpenChange]);
  const ref = useRef<HTMLDivElement>(null);
  const close = useCallback(() => setOpen(false), [setOpen]);
  useClickOutside(ref, close, open);
  const { mounted, closing } = usePresence(open, 120);
  return (
    <div ref={ref} className="relative">
      {trigger({ open, toggle: () => setOpen(!open) })}
      {mounted && (
        <div role="menu" aria-label={label}
          className={cn("absolute z-50 mt-2 min-w-56 rounded-xl border bg-surface text-fg shadow-[var(--shadow-pop)] overflow-hidden",
            align === "right" ? "right-0" : "left-0", closing ? "anim-pop-out" : "anim-pop-in", className)}>
          {typeof children === "function" ? children(close) : children}
        </div>
      )}
    </div>
  );
}

export function MenuItem({ icon: Icon, children, onClick, href, to, danger }: { icon?: typeof Info; children: ReactNode; onClick?: () => void; href?: string; to?: string; danger?: boolean }) {
  const cls = cn("flex w-full items-center gap-2.5 px-3.5 py-2.5 text-[15px] text-left cursor-pointer transition-colors hover:bg-surface-2", danger && "text-critical");
  const content = <>{Icon && <Icon className="size-4 text-muted shrink-0" />}{children}</>;
  if (href) return <a role="menuitem" href={href} target="_blank" rel="noreferrer" className={cls} onClick={onClick}>{content}</a>;
  if (to) return <Link role="menuitem" to={to} className={cls} onClick={onClick}>{content}</Link>;
  return <button role="menuitem" type="button" className={cls} onClick={onClick}>{content}</button>;
}

// --- Modal ---------------------------------------------------------------------------------
export function Modal({ open, onClose, title, children, footer, size = "md" }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; footer?: ReactNode; size?: "md" | "lg" }) {
  const { mounted, closing } = usePresence(open, 150);
  const id = useId();
  useEffect(() => {
    if (!open) return;
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", k);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.removeEventListener("keydown", k); document.body.style.overflow = prev; };
  }, [open, onClose]);
  if (!mounted) return null;
  return createPortal(
    <div className="fixed inset-0 z-[70] flex items-end sm:items-center justify-center p-0 sm:p-6">
      <div className={cn("absolute inset-0 bg-espresso/45 backdrop-blur-[2px]", closing ? "anim-fade-out" : "anim-fade-in")} onClick={onClose} />
      <div role="dialog" aria-modal="true" aria-labelledby={id}
        className={cn("relative w-full rounded-t-2xl sm:rounded-2xl border bg-surface shadow-[var(--shadow-pop)] max-h-[90vh] flex flex-col",
          size === "lg" ? "sm:max-w-3xl" : "sm:max-w-lg", closing ? "anim-modal-out" : "anim-modal-in")}>
        <div className="flex items-center justify-between gap-3 px-5 py-4 border-b">
          <h2 id={id} className="text-xl font-bold">{title}</h2>
          <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close"><X className="size-5" /></Button>
        </div>
        <div className="px-5 py-4 overflow-auto">{children}</div>
        {footer && <div className="flex flex-wrap justify-end gap-2 px-5 py-4 border-t bg-surface-2/50 rounded-b-2xl">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

// --- Toasts --------------------------------------------------------------------------------
type ToastT = { id: number; title: ReactNode; description?: ReactNode; tone?: "info" | "good" | "danger"; action?: { label: string; href: string } };
const ToastCtx = createContext<(t: Omit<ToastT, "id">) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<(ToastT & { leaving?: boolean })[]>([]);
  const remove = useCallback((id: number) => {
    setItems((xs) => xs.map((x) => (x.id === id ? { ...x, leaving: true } : x)));
    setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), 160);
  }, []);
  const push = useCallback((t: Omit<ToastT, "id">) => {
    const id = Date.now() + Math.random();
    setItems((xs) => [...xs.slice(-3), { ...t, id }]);
    setTimeout(() => remove(id), t.tone === "danger" ? 9000 : 5000);
  }, [remove]);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      {createPortal(
        <div className="fixed bottom-4 right-4 left-4 sm:left-auto z-[80] flex flex-col gap-2 sm:w-96" aria-live="polite">
          {items.map((t) => (
            <div key={t.id} className={cn("flex items-start gap-3 rounded-xl border bg-surface p-3.5 shadow-[var(--shadow-pop)]",
              t.leaving ? "anim-fade-out" : "anim-toast-in", t.tone === "danger" && "border-critical/60")}>
              {t.tone === "danger" ? <OctagonAlert className="size-5 text-critical shrink-0" /> : t.tone === "good" ? <CircleCheck className="size-5 text-muted shrink-0" /> : <Info className="size-5 text-muted shrink-0" />}
              <div className="flex-1 min-w-0">
                <div className="font-bold text-[15px]">{t.title}</div>
                {t.description && <div className="text-sm text-muted mt-0.5 break-words">{t.description}</div>}
                {t.action && (t.action.href.startsWith("/")
                  ? <Link to={t.action.href} className="inline-block mt-1.5 text-sm font-semibold underline underline-offset-2">{t.action.label}</Link>
                  : <a href={t.action.href} target="_blank" rel="noreferrer" className="inline-block mt-1.5 text-sm font-semibold underline underline-offset-2">{t.action.label}</a>)}
              </div>
              <button onClick={() => remove(t.id)} aria-label="Dismiss" className="text-subtle hover:text-fg cursor-pointer"><X className="size-4" /></button>
            </div>
          ))}
        </div>,
        document.body,
      )}
    </ToastCtx.Provider>
  );
}

// --- Copy --------------------------------------------------------------------------------
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Fallback for non-secure contexts.
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  }
}

export function CopyButton({ text, label = "Copy", className, showLabel = false }: { text: string; label?: string; className?: string; showLabel?: boolean }) {
  const [done, setDone] = useState(false);
  return (
    <Button
      type="button" size={showLabel ? "sm" : "icon"} variant="ghost" className={cn(!showLabel && "size-8", className)}
      aria-label={done ? "Copied" : `${label}: ${text}`} title={done ? "Copied" : label}
      onClick={async (e) => {
        e.stopPropagation();
        if (await copyText(text)) {
          setDone(true);
          setTimeout(() => setDone(false), 1400);
        }
      }}
    >
      <span className="relative size-4">
        <Copy className={cn("absolute inset-0 size-4 transition-all duration-200", done ? "scale-0 opacity-0" : "scale-100 opacity-100")} />
        <Check className={cn("absolute inset-0 size-4 transition-all duration-200", done ? "scale-100 opacity-100" : "scale-0 opacity-0")} />
      </span>
      {showLabel && (done ? "Copied" : label)}
    </Button>
  );
}

// --- Tabs / pagination --------------------------------------------------------------------
export function Tabs<T extends string>({ tabs, value, onChange, className }: { tabs: { id: T; label: ReactNode; count?: number }[]; value: T; onChange: (v: T) => void; className?: string }) {
  const listRef = useRef<HTMLDivElement>(null);
  const [ind, setInd] = useState<{ left: number; width: number } | null>(null);
  useEffect(() => {
    const el = listRef.current?.querySelector<HTMLElement>(`[data-tab="${value}"]`);
    if (el) {
      setInd({ left: el.offsetLeft, width: el.offsetWidth });
      el.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }, [value, tabs.length]);
  return (
    <div ref={listRef} className={cn("relative flex gap-1 border-b overflow-x-auto no-scrollbar", className)} role="tablist">
      {tabs.map((t) => (
        <button
          key={t.id}
          data-tab={t.id}
          role="tab"
          aria-selected={value === t.id}
          onClick={() => onChange(t.id)}
          className={cn("px-3.5 py-2.5 text-[15px] whitespace-nowrap cursor-pointer transition-colors rounded-t-lg",
            value === t.id ? "text-fg font-bold" : "text-muted hover:text-fg hover:bg-surface-2/70")}
        >
          {t.label}
          {t.count !== undefined && <span className="ml-1.5 rounded-full bg-surface-2 px-1.5 text-sm tabular">{t.count}</span>}
        </button>
      ))}
      {ind && <span className="absolute bottom-0 h-[3px] rounded-full bg-accent transition-all duration-300 ease-[var(--ease-out-soft)]" style={{ left: ind.left, width: ind.width }} />}
    </div>
  );
}

export function Pagination({ page, pageSize, total, onChange }: { page: number; pageSize: number; total: number; onChange: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (total <= pageSize) return null;
  return (
    <div className="flex items-center justify-between gap-3 py-3 text-[15px] text-muted">
      <span className="tabular">
        {(page - 1) * pageSize + 1}–{Math.min(total, page * pageSize)} of {total.toLocaleString()}
      </span>
      <div className="flex items-center gap-1">
        <Button size="icon" variant="ghost" disabled={page <= 1} onClick={() => onChange(page - 1)} aria-label="Previous page">
          <ChevronLeft className="size-4" />
        </Button>
        <span className="tabular px-2">{page} / {pages}</span>
        <Button size="icon" variant="ghost" disabled={page >= pages} onClick={() => onChange(page + 1)} aria-label="Next page">
          <ChevronRight className="size-4" />
        </Button>
      </div>
    </div>
  );
}

export function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function ExtLink({ href, children, className }: { href: string; children: ReactNode; className?: string }) {
  return (
    <a href={href} target="_blank" rel="noreferrer noopener" className={cn("hover:underline underline-offset-2", className)}>
      {children}
    </a>
  );
}

export function List({ items, empty = "None" }: { items?: string[] | null; empty?: string }) {
  if (!items?.length) return <p className="text-[15px] text-subtle">{empty}</p>;
  return (
    <ul className="space-y-1 text-[15px] list-disc pl-5 marker:text-taupe">
      {items.map((i, k) => <li key={k}>{i}</li>)}
    </ul>
  );
}
