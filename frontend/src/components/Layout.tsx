import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bell, Brush, CircleDot, ExternalLink, FolderGit2, GitPullRequest, Home, Menu, Monitor, Moon, PanelLeftClose, PanelLeftOpen,
  RefreshCw, Search, Settings, Sparkles, SquareTerminal, Sun, User, Workflow, X,
} from "lucide-react";
import { api } from "@/lib/api";
import { useStatus } from "@/lib/hooks";
import { cn, timeAgo } from "@/lib/format";
import type { Notification } from "@/lib/types";
import { Button, Dropdown, MenuItem, ProgressBar, SeverityBadge, Spinner, useClickOutside, usePresence } from "./ui";

const NAV = [
  { to: "/", label: "Home", icon: Home, end: true },
  { to: "/projects", label: "Projects", icon: FolderGit2 },
  { to: "/issues", label: "Issues", icon: CircleDot },
  { to: "/pulls", label: "Pull Requests", icon: GitPullRequest },
  { to: "/ci", label: "CI / Actions", icon: Workflow },
  { to: "/cleanup", label: "Cleanup", icon: Brush },
  { to: "/insights", label: "AI insights", icon: Sparkles },
  { to: "/commands", label: "Commands", icon: SquareTerminal },
];

// --- Theme (light / dark / system), stored locally ---------------------------------------
type Theme = "light" | "dark" | "system";
function applyTheme(t: Theme) {
  const dark = t === "dark" || (t === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}
function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem("ghi-theme") as Theme) || "light");
  useEffect(() => {
    applyTheme(theme);
    localStorage.setItem("ghi-theme", theme);
    if (theme !== "system") return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const h = () => applyTheme("system");
    mq.addEventListener("change", h);
    return () => mq.removeEventListener("change", h);
  }, [theme]);
  return [theme, setTheme];
}

function useMedia(query: string) {
  const [match, setMatch] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const h = () => setMatch(mq.matches);
    mq.addEventListener("change", h);
    return () => mq.removeEventListener("change", h);
  }, [query]);
  return match;
}

// --- Global search ---------------------------------------------------------------------------
function GlobalSearch({ onNavigate, className, inputRef }: { onNavigate?: () => void; className?: string; inputRef?: React.RefObject<HTMLInputElement | null> }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const nav = useNavigate();
  const wide = useMedia("(min-width: 640px)");
  useClickOutside(ref, () => setOpen(false), open);
  const { data, isFetching } = useQuery({
    queryKey: ["search", q],
    queryFn: () => api.get<{ repos: any[]; issues: any[]; pulls: any[] }>(`/search?q=${encodeURIComponent(q)}`),
    enabled: q.trim().length >= 2,
  });
  const show = open && q.trim().length >= 2;
  const { mounted, closing } = usePresence(show, 120);
  const go = (path: string) => {
    setOpen(false);
    setQ("");
    onNavigate?.();
    nav(path);
  };
  const empty = data && !data.repos.length && !data.issues.length && !data.pulls.length;
  const row = "w-full text-left px-3.5 py-2 hover:bg-surface-2 text-[15px] flex items-center gap-2 cursor-pointer transition-colors";
  return (
    <div ref={ref} className={cn("relative", className)}>
      <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-4 pointer-events-none text-subtle" />
      <input
        ref={inputRef}
        value={q}
        onChange={(e) => { setQ(e.target.value); setOpen(true); }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => { if (e.key === "Escape") { setOpen(false); (e.target as HTMLInputElement).blur(); } }}
        placeholder={wide ? "Search repositories, issues, PRs…" : "Search…"}
        aria-label="Global search"
        className="h-10 w-full rounded-lg border bg-surface pl-9 pr-12 text-[15px] placeholder:text-subtle transition-[border-color,box-shadow] focus:outline-none focus:border-accent focus:shadow-[0_0_0_3px_var(--accent-soft)]"
      />
      <span className="kbd absolute right-2.5 top-1/2 -translate-y-1/2 pointer-events-none hidden sm:inline-grid" aria-hidden>/</span>
      {mounted && (
        <div className={cn("absolute z-50 mt-2 w-full min-w-72 rounded-xl border bg-surface text-fg shadow-[var(--shadow-pop)] max-h-[60vh] overflow-auto py-1", closing ? "anim-pop-out" : "anim-pop-in")}>
          {isFetching && !data && <div className="p-3"><Spinner /></div>}
          {empty && <div className="px-3.5 py-2 text-[15px] text-muted">No matches</div>}
          {data?.repos.map((r) => (
            <button key={`r${r.id}`} onClick={() => go(`/projects/${r.id}`)} className={row}>
              <FolderGit2 className="size-4 text-subtle shrink-0" /> <span className="truncate">{r.full_name}</span>
            </button>
          ))}
          {data?.issues.map((i) => (
            <button key={`i${i.id}`} onClick={() => go(`/issues?focus=${i.id}`)} className={row}>
              <CircleDot className="size-4 text-subtle shrink-0" /> <span className="truncate">{i.title}</span>
              <span className="ml-auto text-sm text-subtle shrink-0">{i.repo_full_name.split("/")[1]}#{i.number}</span>
            </button>
          ))}
          {data?.pulls.map((p) => (
            <button key={`p${p.id}`} onClick={() => go(`/pulls/${p.id}`)} className={row}>
              <GitPullRequest className="size-4 text-subtle shrink-0" /> <span className="truncate">{p.title}</span>
              <span className="ml-auto text-sm text-subtle shrink-0">{p.repo_full_name.split("/")[1]}#{p.number}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// --- Notifications ------------------------------------------------------------------------
export function useOpenNotification() {
  const nav = useNavigate();
  const qc = useQueryClient();
  return (n: Notification) => {
    if (!n.read) api.post("/notifications/mark", { ids: [n.id], read: true }).then(() => qc.invalidateQueries({ queryKey: ["notifications"] }));
    if (n.link) nav(n.link);
    else if (n.url) window.open(n.url, "_blank", "noopener");
  };
}

function NotificationBell({ unread }: { unread: number }) {
  const [open, setOpen] = useState(false);
  const qc = useQueryClient();
  const openN = useOpenNotification();
  const { data } = useQuery({
    queryKey: ["notifications", "bell"],
    queryFn: () => api.get<{ items: Notification[]; unread: number }>("/notifications?page_size=8"),
    enabled: open,
  });
  const markAll = useMutation({
    mutationFn: () => api.post("/notifications/mark", { ids: null, read: true }),
    onSuccess: () => qc.invalidateQueries(),
  });
  return (
    <Dropdown open={open} onOpenChange={setOpen} label="Notifications" className="w-[26rem] max-w-[calc(100vw-1.5rem)] -right-12 sm:right-0"
      trigger={({ toggle }) => (
        <button onClick={toggle} aria-label={`Notifications, ${unread} unread`} aria-expanded={open}
          className={cn("relative grid place-items-center size-10 rounded-lg hover:bg-surface-2 transition-colors cursor-pointer", open && "bg-surface-2")}>
          <Bell className="size-[18px]" />
          {unread > 0 && (
            <span className="absolute top-0.5 right-0.5 min-w-[18px] h-[18px] px-1 rounded-full bg-accent text-accent-fg text-[12px] font-bold leading-[18px] text-center tabular anim-pop-in">
              {unread > 99 ? "99+" : unread}
            </span>
          )}
        </button>
      )}>
      {(close) => (
        <>
          <div className="flex items-center justify-between px-4 py-3 border-b">
            <span className="text-[15px] font-bold">Notifications</span>
            <Button size="sm" variant="ghost" onClick={() => markAll.mutate()} disabled={!unread}>Mark all read</Button>
          </div>
          <div className="max-h-[60vh] overflow-auto">
            {!data && <div className="p-4 space-y-2"><div className="skeleton h-4 w-2/3 rounded" /><div className="skeleton h-4 w-1/2 rounded" /></div>}
            {data?.items.length === 0 && <div className="p-4 text-[15px] text-muted">No notifications yet.</div>}
            {data?.items.map((n) => (
              <div key={n.id} className={cn("relative border-b last:border-0 transition-colors hover:bg-surface-2", !n.read && "bg-accent-soft/50")}>
                <button onClick={() => { close(); openN(n); }} className="block w-full text-left px-4 py-3 cursor-pointer">
                  <div className="flex items-center gap-2">
                    <SeverityBadge severity={n.priority} />
                    {n.repo_full_name && <span className="text-sm text-muted truncate">{n.repo_full_name}</span>}
                    <span className="text-sm text-subtle ml-auto shrink-0">{timeAgo(n.created_at)}</span>
                  </div>
                  <div className="text-[15px] font-semibold mt-1 line-clamp-2">{n.title}</div>
                </button>
                {n.issue_url && (
                  <a href={n.issue_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 ml-4 mb-2.5 -mt-1 text-sm font-semibold underline underline-offset-2">
                    GitHub issue <ExternalLink className="size-3.5" />
                  </a>
                )}
              </div>
            ))}
          </div>
          <Link to="/notifications" onClick={close} className="block text-center text-[15px] font-semibold py-2.5 border-t hover:bg-surface-2 transition-colors">
            View all notifications
          </Link>
        </>
      )}
    </Dropdown>
  );
}

// --- Sidebar ---------------------------------------------------------------------------------
type NavItem = { to: string; label: string; icon: typeof Home; end?: boolean; count?: number; hint?: string };

function SideLink({ item, collapsed, onNavigate }: { item: NavItem; collapsed: boolean; onNavigate?: () => void }) {
  const { to, label, icon: Icon, end, count, hint } = item;
  return (
    <NavLink to={to} end={end} onClick={onNavigate} title={collapsed ? label : hint}
      className={({ isActive }) => cn(
        "group relative flex items-center gap-3 h-11 rounded-lg text-[15.5px] transition-colors duration-150",
        collapsed ? "justify-center px-0" : "px-3",
        isActive ? "bg-white/12 text-[var(--nav-active)] font-bold" : "text-[var(--nav-muted)] hover:text-[var(--nav-fg)] hover:bg-white/8")}>
      {({ isActive }) => (
        <>
          <span className={cn("absolute left-0 top-2 bottom-2 w-[3px] rounded-r-full bg-[var(--nav-active)] transition-transform duration-300 origin-center", isActive ? "scale-y-100" : "scale-y-0")} />
          <Icon className={cn("size-[19px] shrink-0 transition-transform duration-200", !isActive && "group-hover:scale-110")} />
          {!collapsed && <span className="truncate">{label}</span>}
          {!!count && (collapsed
            ? <span className="absolute top-1.5 right-2 size-2 rounded-full bg-[var(--nav-active)]" aria-label={`${count}`} />
            : <span className={cn("ml-auto rounded-full px-2 text-[13px] font-bold leading-[20px] tabular", isActive ? "bg-[var(--nav-active)] text-espresso" : "bg-white/12 text-[var(--nav-fg)]")}>{count > 99 ? "99+" : count}</span>)}
        </>
      )}
    </NavLink>
  );
}

function StatusRow({ ok, label, detail, collapsed }: { ok: boolean; label: string; detail: string; collapsed: boolean }) {
  return (
    <Link to="/settings" title={`${label}: ${detail}`}
      className={cn("flex items-center gap-2.5 rounded-lg py-1.5 text-sm text-[var(--nav-muted)] hover:text-[var(--nav-fg)] hover:bg-white/8 transition-colors", collapsed ? "justify-center px-0" : "px-3")}>
      <span className={cn("size-2.5 rounded-full shrink-0", ok ? "bg-[var(--nav-active)] shadow-[0_0_0_3px_rgb(229_191_137/0.22)]" : "border-2 border-[var(--nav-muted)]")} />
      {!collapsed && (
        <span className="min-w-0">
          <span className="block font-semibold text-[var(--nav-fg)] leading-tight">{label}</span>
          <span className="block truncate leading-tight">{detail}</span>
        </span>
      )}
      <span className="sr-only">{ok ? "connected" : "not connected"}</span>
    </Link>
  );
}

function Sidebar({ collapsed, onToggle, onNavigate, mobile }: { collapsed: boolean; onToggle?: () => void; onNavigate?: () => void; mobile?: boolean }) {
  const { data: status } = useStatus();
  const account = status?.github.account;
  const ghOk = !!status?.github.configured;
  const aiOk = !!status?.gemini.configured && !!status?.gemini.ai_enabled;
  const job = status?.jobs?.[0];
  const main: NavItem[] = NAV.map((n) => (n.to === "/projects" ? { ...n, count: undefined, hint: `${status?.repos ?? 0} repositories · ${status?.analyzed ?? 0} analysed` } : n));
  const activity: NavItem[] = [
    { to: "/notifications", label: "Notifications", icon: Bell, count: status?.unread_notifications ?? 0, hint: "Problems, created issues and analysis results" },
    { to: "/settings", label: "Settings", icon: Settings, hint: "Connections, automation, privacy and data" },
  ];
  const section = (t: string, first = false) => collapsed
    ? (first ? <div className="h-2" /> : <div className="mx-3 my-2.5 border-t border-white/10" />)
    : <div className="px-3 pt-4 pb-1.5 text-[12.5px] font-bold uppercase tracking-[0.12em] text-[var(--nav-muted)]/80">{t}</div>;

  return (
    <div className="flex h-full flex-col text-[var(--nav-fg)]" style={{ background: "var(--nav-bg)" }}>
      <div className={cn("flex items-center h-16 shrink-0 border-b border-white/10", collapsed ? "justify-center px-2" : "gap-2.5 px-4")}>
        <Link to="/" onClick={onNavigate} className="flex items-center gap-2.5 min-w-0" aria-label="GitHub Intelligence home">
          <span className="grid place-items-center size-9 shrink-0 rounded-lg bg-[var(--nav-active)] text-espresso font-bold text-[15px] shadow-[inset_0_-2px_0_rgb(0_0_0/0.12)]">GI</span>
          {!collapsed && (
            <span className="min-w-0">
              <span className="block font-bold text-[17px] leading-tight truncate">GitHub Intelligence</span>
              <span className="block text-[12.5px] text-[var(--nav-muted)] leading-tight">Local-first repository insight</span>
            </span>
          )}
        </Link>
        {mobile && (
          <button onClick={onNavigate} aria-label="Close menu" className="ml-auto grid place-items-center size-9 rounded-lg hover:bg-white/10 cursor-pointer">
            <X className="size-5" />
          </button>
        )}
      </div>

      <nav className="sidebar-scroll flex-1 overflow-y-auto overflow-x-hidden px-2.5 py-2" aria-label="Main">
        {section("Workspace", true)}
        <div className="grid gap-0.5">{main.map((n) => <SideLink key={n.to} item={n} collapsed={collapsed} onNavigate={onNavigate} />)}</div>
        {section("Activity & setup")}
        <div className="grid gap-0.5">{activity.map((n) => <SideLink key={n.to} item={n} collapsed={collapsed} onNavigate={onNavigate} />)}</div>
      </nav>

      <div className="shrink-0 border-t border-white/10 px-2.5 py-3 space-y-1">
        {job && (
          <div className={cn("rounded-lg bg-white/8 mb-2", collapsed ? "p-2 grid place-items-center" : "px-3 py-2.5")} title={job.message ?? job.label}>
            {collapsed ? <Spinner className="size-4 text-[var(--nav-active)]" /> : (
              <>
                <div className="flex items-center gap-2 text-sm">
                  <Spinner className="size-3.5 text-[var(--nav-active)]" />
                  <span className="truncate font-semibold">{job.label}</span>
                  {job.total ? <span className="ml-auto tabular text-[var(--nav-muted)]">{Math.round((job.progress || 0) * 100)}%</span> : null}
                </div>
                {job.message && <div className="mt-1 text-[13px] text-[var(--nav-muted)] truncate">{job.message}</div>}
                <div className="mt-2 h-1 rounded-full bg-white/12 overflow-hidden">
                  {job.total
                    ? <div className="h-full rounded-full bg-[var(--nav-active)] transition-[width] duration-500" style={{ width: `${Math.round((job.progress || 0) * 100)}%` }} />
                    : <div className="h-full w-1/3 rounded-full bg-[var(--nav-active)] animate-[indeterminate_1.2s_ease-in-out_infinite]" />}
                </div>
              </>
            )}
          </div>
        )}
        <StatusRow ok={ghOk} label="GitHub" collapsed={collapsed} detail={account ? `Connected as ${account.login}` : "Not connected"} />
        <StatusRow ok={aiOk} label="Gemini" collapsed={collapsed} detail={status?.gemini.configured ? (status.gemini.ai_enabled ? status.gemini.model : "AI disabled in privacy settings") : "API key not configured"} />
        {onToggle && (
          <button onClick={onToggle} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className={cn("mt-1 flex w-full items-center gap-2.5 h-9 rounded-lg text-sm text-[var(--nav-muted)] hover:text-[var(--nav-fg)] hover:bg-white/8 transition-colors cursor-pointer", collapsed ? "justify-center" : "px-3")}>
            {collapsed ? <PanelLeftOpen className="size-[18px]" /> : <><PanelLeftClose className="size-[18px]" />Collapse</>}
          </button>
        )}
      </div>
    </div>
  );
}

// --- Layout ----------------------------------------------------------------------------------
const TITLES: [RegExp, string][] = [
  [/^\/$/, "Home"], [/^\/projects\/\d+/, "Project"], [/^\/projects/, "Projects"], [/^\/issues/, "Issues"],
  [/^\/pulls\/\d+/, "Pull request"], [/^\/pulls/, "Pull Requests"], [/^\/insights/, "AI insights"], [/^\/commands/, "Commands"],
  [/^\/notifications/, "Notifications"], [/^\/settings/, "Settings"],
];

export function Layout() {
  const { data: status } = useStatus();
  const qc = useQueryClient();
  const loc = useLocation();
  const [theme, setTheme] = useTheme();
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("ghi-sidebar") === "collapsed");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const drawer = usePresence(drawerOpen, 170);
  const searchRef = useRef<HTMLInputElement>(null);
  const sync = useMutation({
    mutationFn: () => api.post<{ job_id: string }>("/sync"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["status"] }),
  });
  const activeJobs = status?.jobs ?? [];
  const syncing = activeJobs.some((j) => j.kind === "sync" || j.kind === "monitor");
  const account = status?.github.account;
  const job = activeJobs[0];
  const section = TITLES.find(([re]) => re.test(loc.pathname))?.[1] ?? "";

  useEffect(() => localStorage.setItem("ghi-sidebar", collapsed ? "collapsed" : "expanded"), [collapsed]);
  useEffect(() => setDrawerOpen(false), [loc.pathname]);
  useEffect(() => { document.title = section ? `${section} · GitHub Intelligence` : "GitHub Intelligence"; }, [section]);
  // Lock page scroll and close on Escape while the mobile drawer is open.
  useEffect(() => {
    if (!drawerOpen) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setDrawerOpen(false);
    window.addEventListener("keydown", onKey);
    return () => { document.body.style.overflow = prev; window.removeEventListener("keydown", onKey); };
  }, [drawerOpen]);
  // "/" or Ctrl/Cmd+K focuses search; Ctrl/Cmd+B toggles the sidebar.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      const typing = t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName);
      if ((e.key === "/" && !typing) || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k")) {
        e.preventDefault();
        searchRef.current?.focus();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b" && !typing) {
        e.preventDefault();
        setCollapsed((c) => !c);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  // Refresh data views whenever a background job finishes.
  const prevJobs = useRef<number>(0);
  useEffect(() => {
    if (prevJobs.current > activeJobs.length) qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "status" });
    prevJobs.current = activeJobs.length;
  }, [activeJobs.length, qc]);

  return (
    <div className="min-h-full">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-[90] focus:rounded-lg focus:bg-surface focus:px-4 focus:py-2 focus:shadow-[var(--shadow-pop)]">Skip to content</a>

      {/* Desktop sidebar */}
      <aside className={cn("hidden lg:block fixed inset-y-0 left-0 z-40 shadow-[2px_0_16px_-6px_rgb(0_0_0/0.35)] transition-[width] duration-300 ease-[var(--ease-out-soft)]", collapsed ? "w-[4.75rem]" : "w-64")}>
        <Sidebar collapsed={collapsed} onToggle={() => setCollapsed((c) => !c)} />
      </aside>

      {/* Mobile drawer */}
      {drawer.mounted && (
        <div className="lg:hidden fixed inset-0 z-[60]" role="dialog" aria-modal="true" aria-label="Navigation">
          <div className={cn("absolute inset-0 bg-black/45", drawer.closing ? "anim-fade-out" : "anim-fade-in")} onClick={() => setDrawerOpen(false)} />
          <div className={cn("absolute inset-y-0 left-0 w-[17.5rem] max-w-[85vw] shadow-[var(--shadow-pop)]", drawer.closing ? "anim-drawer-out" : "anim-drawer-in")}>
            <Sidebar collapsed={false} mobile onNavigate={() => setDrawerOpen(false)} />
          </div>
        </div>
      )}

      <div className={cn("flex min-h-screen flex-col transition-[padding] duration-300 ease-[var(--ease-out-soft)]", collapsed ? "lg:pl-[4.75rem]" : "lg:pl-64")}>
        <header className="sticky top-0 z-30 border-b bg-[color-mix(in_srgb,var(--bg)_88%,transparent)] backdrop-blur-md">
          <div className="mx-auto max-w-[1440px] h-16 flex items-center gap-2 sm:gap-3 px-4 sm:px-6">
            <button className="lg:hidden grid place-items-center size-10 rounded-lg hover:bg-surface-2 cursor-pointer" onClick={() => setDrawerOpen(true)} aria-label="Open menu" aria-expanded={drawerOpen}>
              <Menu className="size-5" />
            </button>
            <Link to="/" className="lg:hidden grid place-items-center size-9 shrink-0 rounded-lg bg-accent text-accent-fg font-bold text-[15px]" aria-label="Home">GI</Link>
            <GlobalSearch inputRef={searchRef} className="flex-1 min-w-0 max-w-xl" />

            <div className="ml-auto flex items-center gap-1 sm:gap-1.5">
              <button onClick={() => sync.mutate()} disabled={syncing || sync.isPending || !status?.github.configured}
                title={status?.last_sync ? `Last synced ${timeAgo(status.last_sync.at)}` : "Not synced yet"} aria-label="Sync with GitHub now"
                className="hidden sm:grid place-items-center size-10 rounded-lg hover:bg-surface-2 transition-colors cursor-pointer disabled:cursor-default disabled:opacity-60">
                <RefreshCw className={cn("size-[18px]", (syncing || sync.isPending) && "animate-spin")} />
              </button>
              <NotificationBell unread={status?.unread_notifications ?? 0} />
              <Dropdown label="Profile" className="w-72"
                trigger={({ toggle, open }) => (
                  <button onClick={toggle} aria-label="Profile and options" aria-expanded={open}
                    className={cn("ml-0.5 grid place-items-center size-10 rounded-full ring-2 transition-[box-shadow] cursor-pointer overflow-hidden", open ? "ring-accent" : "ring-border hover:ring-accent")}>
                    {account ? <img src={account.avatar_url} alt="" className="size-10 rounded-full" /> : <User className="size-[18px]" />}
                  </button>
                )}>
                {(close) => (
                  <>
                    <div className="px-4 py-3 border-b flex items-center gap-3">
                      {account && <img src={account.avatar_url} alt="" className="size-10 rounded-full border" />}
                      <div className="min-w-0">
                        <div className="font-bold text-[15px] truncate">{account?.login ?? "Not connected"}</div>
                        <div className="text-sm text-muted">Synced {status?.last_sync ? timeAgo(status.last_sync.at) : "never"} · {status?.repos ?? 0} repositories</div>
                      </div>
                    </div>
                    {account && <MenuItem icon={ExternalLink} href={account.html_url} onClick={close}>GitHub profile</MenuItem>}
                    <MenuItem icon={RefreshCw} onClick={() => { close(); sync.mutate(); }}>{syncing ? "Sync in progress…" : "Sync now"}</MenuItem>
                    <MenuItem icon={Bell} to="/notifications" onClick={close}>Notifications</MenuItem>
                    <MenuItem icon={Settings} to="/settings" onClick={close}>Settings</MenuItem>
                    <div className="border-t px-4 py-3">
                      <div className="text-sm text-muted mb-2">Appearance</div>
                      <div className="grid grid-cols-3 gap-1 rounded-lg bg-surface-2 p-1" role="radiogroup" aria-label="Theme">
                        {([["light", Sun, "Light"], ["dark", Moon, "Dark"], ["system", Monitor, "System"]] as const).map(([v, Icon, l]) => (
                          <button key={v} role="radio" aria-checked={theme === v} onClick={() => setTheme(v)}
                            className={cn("flex items-center justify-center gap-1 h-8 rounded-md text-sm cursor-pointer transition-colors", theme === v ? "bg-surface shadow-[var(--shadow)] font-bold" : "text-muted hover:text-fg")}>
                            <Icon className="size-3.5" />{l}
                          </button>
                        ))}
                      </div>
                    </div>
                    <div className="border-t px-4 py-2.5 text-[13px] text-subtle flex flex-wrap gap-x-3 gap-y-1">
                      <span><span className="kbd">/</span> search</span>
                      <span><span className="kbd">Ctrl</span> <span className="kbd">B</span> sidebar</span>
                    </div>
                  </>
                )}
              </Dropdown>
            </div>
          </div>
          {job && <ProgressBar value={job.total ? job.progress : null} label={job.label} className="h-[3px] rounded-none bg-transparent absolute left-0 right-0 -bottom-px" />}
        </header>

        <main id="main" className="flex-1">
          <div key={loc.pathname} className="mx-auto max-w-[1440px] px-4 sm:px-6 py-6 sm:py-8 page-enter">
            {sync.isError && <div className="mb-4 text-[15px] font-semibold">Sync failed: {(sync.error as Error).message}</div>}
            <Outlet />
          </div>
        </main>
        <footer className="border-t py-5 px-4 text-center text-sm text-subtle">
          GitHub Intelligence · local-first · your data stays on this machine
        </footer>
      </div>
    </div>
  );
}
