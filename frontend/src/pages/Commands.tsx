import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { Navigate, useSearchParams } from "react-router-dom";
import {
  AlertTriangle, BookOpen, ChevronDown, Clock, GraduationCap, Link2, Search, Star, Trash2, X,
} from "lucide-react";
import { cn } from "@/lib/format";
import { BY_ID, CATEGORIES, CATEGORY_LABEL, COMMANDS, WORKFLOW, type GitCommand, type Level } from "@/lib/gitCommands";
import { Badge, Button, Card, CardHeader, Collapse, CopyButton, EmptyState, Input, PageHeader, Select, Tabs, type Tone } from "@/components/ui";

const LEVEL: Record<Level, { label: string; tone: Tone }> = {
  beginner: { label: "Beginner", tone: "outline" },
  intermediate: { label: "Intermediate", tone: "warning" },
  advanced: { label: "Advanced", tone: "serious" },
};

// --- local persistence (favorites + recently viewed) --------------------------------------
function useStoredList(key: string, max = 50): [string[], (fn: (xs: string[]) => string[]) => void] {
  const [list, setList] = useState<string[]>(() => {
    try {
      const v = JSON.parse(localStorage.getItem(key) || "[]");
      return Array.isArray(v) ? v.filter((x) => typeof x === "string" && BY_ID[x]) : [];
    } catch {
      return [];
    }
  });
  const update = useCallback((fn: (xs: string[]) => string[]) => {
    setList((xs) => {
      const next = fn(xs).slice(0, max);
      localStorage.setItem(key, JSON.stringify(next));
      return next;
    });
  }, [key, max]);
  return [list, update];
}

function LevelBadge({ level }: { level: Level }) {
  return <Badge tone={LEVEL[level].tone}>{LEVEL[level].label}</Badge>;
}

function CodeBlock({ code }: { code: string }) {
  return (
    <div className="relative group">
      <pre className="rounded-lg border bg-surface-2 px-4 py-3 pr-12 text-[15px] font-semibold whitespace-pre-wrap break-words">{code}</pre>
      <CopyButton text={code} label="Copy example" className="absolute top-1.5 right-1.5" />
    </div>
  );
}

function Details({ c, onOpen }: { c: GitCommand; onOpen: (id: string) => void }) {
  return (
    <div className="grid gap-4 md:grid-cols-2 p-4 sm:p-5 bg-surface-2/40 border-t">
      <div className="space-y-3">
        <div>
          <div className="text-sm font-bold uppercase tracking-wider text-subtle mb-1">What it does</div>
          <p className="text-[15px] leading-relaxed">{c.description}</p>
        </div>
        <div>
          <div className="text-sm font-bold uppercase tracking-wider text-subtle mb-1">When to use it</div>
          <p className="text-[15px] leading-relaxed">{c.when}</p>
        </div>
        {c.danger && (
          <div className="flex gap-2.5 rounded-lg border border-critical/60 bg-sand/40 p-3" role="note">
            <AlertTriangle className="size-5 text-critical shrink-0 mt-0.5" />
            <div className="text-[15px]"><b>Careful:</b> {c.danger}</div>
          </div>
        )}
      </div>
      <div className="space-y-3 min-w-0">
        <div>
          <div className="text-sm font-bold uppercase tracking-wider text-subtle mb-1">Practical example</div>
          <CodeBlock code={c.example} />
        </div>
        {c.related.length > 0 && (
          <div>
            <div className="text-sm font-bold uppercase tracking-wider text-subtle mb-1.5 flex items-center gap-1"><Link2 className="size-3.5" /> Related commands</div>
            <div className="flex flex-wrap gap-1.5">
              {c.related.map((r) => (
                <button key={r} onClick={() => onOpen(r)} className="rounded-md border bg-surface px-2 py-1 text-sm font-semibold transition-colors hover:border-border-strong hover:bg-accent-soft cursor-pointer" title={BY_ID[r].meaning}>
                  {BY_ID[r].command}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function Reference() {
  const [q, setQ] = useState("");
  const [cat, setCat] = useState<string>("all");
  const [level, setLevel] = useState<string>("all");
  const [onlyFav, setOnlyFav] = useState(false);
  const [onlyDanger, setOnlyDanger] = useState(false);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [favs, setFavs] = useStoredList("ghi-cmd-favorites", 200);
  const [recent, setRecent] = useStoredList("ghi-cmd-recent", 12);

  const touch = useCallback((id: string) => setRecent((xs) => [id, ...xs.filter((x) => x !== id)]), [setRecent]);
  const toggleOpen = (id: string) => {
    setOpen((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else { n.add(id); touch(id); }
      return n;
    });
  };
  const openCommand = (id: string) => {
    // Make sure the command is visible, expand it and scroll to it.
    setQ(""); setLevel("all"); setOnlyFav(false); setOnlyDanger(false); setCat("all");
    setOpen((s) => new Set(s).add(id));
    touch(id);
    requestAnimationFrame(() => setTimeout(() => document.getElementById(`cmd-${id}`)?.scrollIntoView({ behavior: "smooth", block: "center" }), 60));
  };
  // Deep link: /commands?cmd=<id> opens that command.
  const [sp] = useSearchParams();
  const deep = sp.get("cmd");
  useEffect(() => { if (deep && BY_ID[deep]) openCommand(deep); }, [deep]); // eslint-disable-line react-hooks/exhaustive-deps
  const toggleFav = (id: string) => setFavs((xs) => (xs.includes(id) ? xs.filter((x) => x !== id) : [id, ...xs]));

  const terms = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const rows = useMemo(() => COMMANDS.filter((c) =>
    (cat === "all" || c.category === cat) &&
    (level === "all" || c.level === level) &&
    (!onlyFav || favs.includes(c.id)) &&
    (!onlyDanger || !!c.danger) &&
    terms.every((t) => `${c.command} ${c.meaning} ${c.description} ${c.when} ${c.example} ${CATEGORY_LABEL[c.category]}`.toLowerCase().includes(t)),
  ), [cat, level, onlyFav, onlyDanger, favs, terms.join(" ")]); // eslint-disable-line react-hooks/exhaustive-deps

  const counts = useMemo(() => Object.fromEntries(CATEGORIES.map((c) => [c.id, COMMANDS.filter((x) => x.category === c.id).length])), []);
  const groups = CATEGORIES.map((g) => ({ ...g, items: rows.filter((r) => r.category === g.id) })).filter((g) => g.items.length);
  const filtered = q || cat !== "all" || level !== "all" || onlyFav || onlyDanger;

  const actions = (c: GitCommand) => (
    <div className="flex items-center gap-0.5">
      <CopyButton text={c.command} label="Copy command" />
      <Button size="icon" variant="ghost" className="size-8" onClick={(e) => { e.stopPropagation(); toggleFav(c.id); }}
        aria-pressed={favs.includes(c.id)} aria-label={favs.includes(c.id) ? `Remove ${c.command} from favorites` : `Add ${c.command} to favorites`} title={favs.includes(c.id) ? "Remove from favorites" : "Add to favorites"}>
        <Star className={cn("size-4 transition-transform duration-200", favs.includes(c.id) && "fill-current scale-110")} />
      </Button>
      <Button size="icon" variant="ghost" className="size-8" onClick={(e) => { e.stopPropagation(); toggleOpen(c.id); }} aria-expanded={open.has(c.id)} aria-label={`${open.has(c.id) ? "Hide" : "Show"} explanation for ${c.command}`}>
        <ChevronDown className={cn("size-4 transition-transform duration-300", open.has(c.id) && "rotate-180")} />
      </Button>
    </div>
  );

  return (
    <div className="grid gap-6 [&>*]:min-w-0 2xl:grid-cols-[minmax(0,1fr)_18rem]">
      <div className="min-w-0 space-y-4">
        <Card className="p-4 space-y-3">
          <div className="flex flex-wrap gap-2">
            <div className="relative flex-1 min-w-56">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-4 text-subtle pointer-events-none" />
              <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter commands, e.g. undo commit, rebase, secret…" aria-label="Filter commands" className="pl-9 pr-9" />
              {q && <button onClick={() => setQ("")} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-subtle hover:text-fg cursor-pointer" aria-label="Clear filter"><X className="size-4" /></button>}
            </div>
            <Select value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Difficulty">
              <option value="all">All levels</option>
              <option value="beginner">Beginner</option>
              <option value="intermediate">Intermediate</option>
              <option value="advanced">Advanced</option>
            </Select>
            <Button variant={onlyFav ? "primary" : "secondary"} onClick={() => setOnlyFav((v) => !v)} aria-pressed={onlyFav}><Star className={cn("size-4", onlyFav && "fill-current")} /> Favorites</Button>
            <Button variant={onlyDanger ? "primary" : "secondary"} onClick={() => setOnlyDanger((v) => !v)} aria-pressed={onlyDanger}><AlertTriangle className="size-4" /> Dangerous</Button>
          </div>
          <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Categories">
            {[{ id: "all", label: "All" }, ...CATEGORIES].map((c) => (
              <button key={c.id} role="tab" aria-selected={cat === c.id} onClick={() => setCat(c.id)}
                className={cn("shrink-0 rounded-full border px-3 py-1 text-sm transition-colors cursor-pointer",
                  cat === c.id ? "bg-accent text-accent-fg border-accent font-bold" : "text-muted hover:text-fg hover:border-border-strong hover:bg-surface-2")}>
                {c.label} <span className="tabular opacity-75">{c.id === "all" ? COMMANDS.length : counts[c.id]}</span>
              </button>
            ))}
          </div>
          <div className="flex items-center justify-between text-sm text-muted">
            <span>Showing <b className="text-fg tabular">{rows.length}</b> of {COMMANDS.length} commands · built in, works offline</span>
            {filtered && <button className="font-semibold underline underline-offset-2 cursor-pointer" onClick={() => { setQ(""); setCat("all"); setLevel("all"); setOnlyFav(false); setOnlyDanger(false); }}>Reset filters</button>}
          </div>
        </Card>

        {rows.length === 0 ? (
          <Card><EmptyState icon={Search} title="No matching commands" description={onlyFav ? "You have no favorites matching these filters. Use the star on any command to add it." : "Try a different word, such as “undo”, “branch” or “workflow”."} /></Card>
        ) : (
          <>
            {/* Table (tablet and desktop) */}
            <Card className="hidden md:block overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[980px] text-[15px] border-collapse">
                  <thead>
                    <tr className="text-left bg-surface-2 text-sm uppercase tracking-wider text-muted">
                      <th className="px-4 py-3 font-bold w-[19%]">Command</th>
                      <th className="px-4 py-3 font-bold w-[13%]">Meaning</th>
                      <th className="px-4 py-3 font-bold">Description</th>
                      <th className="px-4 py-3 font-bold w-[22%]">Example</th>
                      <th className="px-4 py-3 font-bold w-[9%]">Category</th>
                      <th className="px-2 py-3 w-[7.5rem]"><span className="sr-only">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {groups.map((g) => (
                      <Fragment key={g.id}>
                        {cat === "all" && (
                          <tr className="bg-accent-soft/70 border-t"><td colSpan={6} className="px-4 py-2 font-bold">{g.label} <span className="text-sm text-muted font-normal">· {g.items.length}</span></td></tr>
                        )}
                        {g.items.map((c) => (
                          <Fragment key={c.id}>
                            <tr id={`cmd-${c.id}`} onClick={() => toggleOpen(c.id)}
                              className={cn("border-t align-top cursor-pointer transition-colors hover:bg-surface-2/70", open.has(c.id) && "bg-surface-2/60")}>
                              <td className="px-4 py-3">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <code className="code-chip">{c.command}</code>
                                  {c.danger && <span title="Dangerous: read the warning" className="inline-flex"><AlertTriangle className="size-4 text-critical" aria-label="Dangerous command" /></span>}
                                </div>
                                <div className="mt-1.5"><LevelBadge level={c.level} /></div>
                              </td>
                              <td className="px-4 py-3 font-semibold">{c.meaning}</td>
                              <td className="px-4 py-3 text-muted leading-relaxed">{c.description}</td>
                              <td className="px-4 py-3"><code className="block text-sm font-semibold whitespace-pre-wrap break-words line-clamp-3">{c.example}</code></td>
                              <td className="px-4 py-3 text-sm text-muted">{CATEGORY_LABEL[c.category]}</td>
                              <td className="px-2 py-2">{actions(c)}</td>
                            </tr>
                            <tr aria-hidden={!open.has(c.id)}>
                              <td colSpan={6} className="p-0">
                                <Collapse open={open.has(c.id)}><Details c={c} onOpen={openCommand} /></Collapse>
                              </td>
                            </tr>
                          </Fragment>
                        ))}
                      </Fragment>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>

            {/* Cards (mobile) */}
            <div className="md:hidden space-y-3">
              {rows.map((c) => (
                <Card key={c.id} id={`cmd-${c.id}`} className="overflow-hidden">
                  <div className="p-4" onClick={() => toggleOpen(c.id)}>
                    <div className="flex items-start justify-between gap-2">
                      <code className="code-chip">{c.command}</code>
                      {actions(c)}
                    </div>
                    <div className="mt-2 font-bold">{c.meaning}</div>
                    <p className="text-[15px] text-muted mt-1">{c.description}</p>
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      <LevelBadge level={c.level} />
                      <Badge>{CATEGORY_LABEL[c.category]}</Badge>
                      {c.danger && <Badge tone="critical"><AlertTriangle className="size-3.5" /> Dangerous</Badge>}
                    </div>
                  </div>
                  <Collapse open={open.has(c.id)}><Details c={c} onOpen={openCommand} /></Collapse>
                </Card>
              ))}
            </div>
          </>
        )}
      </div>

      <aside className="order-first 2xl:order-none grid gap-4 sm:grid-cols-2 2xl:grid-cols-1 2xl:sticky 2xl:top-24 self-start">
        <Card>
          <CardHeader icon={Star} title="Favorites" description={favs.length ? `${favs.length} saved on this device` : "Star a command to keep it here."}
            actions={favs.length ? <Button size="sm" variant="ghost" onClick={() => setFavs(() => [])} aria-label="Clear favorites"><Trash2 className="size-4" /></Button> : undefined} />
          <ul className="px-3 pb-3 space-y-1 max-h-60 overflow-auto 2xl:max-h-none">
            {favs.map((id) => (
              <li key={id}><button onClick={() => openCommand(id)} className="w-full text-left rounded-lg px-2 py-1.5 hover:bg-surface-2 transition-colors cursor-pointer">
                <div className="text-[15px] font-semibold truncate">{BY_ID[id].command}</div>
                <div className="text-sm text-muted truncate">{BY_ID[id].meaning}</div>
              </button></li>
            ))}
          </ul>
        </Card>
        <Card>
          <CardHeader icon={Clock} title="Recently viewed" description={recent.length ? "Commands you opened or explored" : "Commands you expand appear here."}
            actions={recent.length ? <Button size="sm" variant="ghost" onClick={() => setRecent(() => [])} aria-label="Clear recently viewed"><Trash2 className="size-4" /></Button> : undefined} />
          <ul className="px-3 pb-3 space-y-1 max-h-60 overflow-auto 2xl:max-h-none">
            {recent.map((id) => (
              <li key={id}><button onClick={() => openCommand(id)} className="w-full text-left rounded-lg px-2 py-1.5 hover:bg-surface-2 transition-colors cursor-pointer">
                <div className="text-[15px] font-semibold truncate">{BY_ID[id].command}</div>
                <div className="text-sm text-muted truncate">{CATEGORY_LABEL[BY_ID[id].category]}</div>
              </button></li>
            ))}
          </ul>
        </Card>
      </aside>
    </div>
  );
}

function Workflow() {
  const [active, setActive] = useState(0);
  const step = WORKFLOW[active];
  return (
    <div className="space-y-6">
      <Card className="p-5">
        <h2 className="text-xl font-bold">The complete Git & GitHub workflow</h2>
        <p className="text-[15px] text-muted mt-1 max-w-3xl">From an empty folder to merged code. Select a step to see what it means and the exact commands. Every command links to its full entry in the reference.</p>
        <ol className="mt-5 grid grid-cols-2 sm:grid-cols-5 gap-2" aria-label="Workflow steps">
          {WORKFLOW.map((w, i) => (
            <li key={w.step}>
              <button onClick={() => setActive(i)} aria-current={i === active ? "step" : undefined}
                className={cn("w-full h-full text-left rounded-xl border p-3 transition-all duration-200 cursor-pointer",
                  i === active ? "bg-accent text-accent-fg border-accent shadow-[var(--shadow-pop)]" : i < active ? "bg-accent-soft hover:border-border-strong" : "bg-surface hover:bg-surface-2 hover:border-border-strong")}>
                <div className={cn("text-sm font-bold", i === active ? "opacity-85" : "text-subtle")}>Step {w.step}</div>
                <div className="font-bold leading-tight">{w.title}</div>
              </button>
            </li>
          ))}
        </ol>
      </Card>
      <Card key={active} className="p-5 anim-rise">
        <div className="flex items-start gap-3">
          <span className="grid place-items-center size-10 rounded-full bg-accent text-accent-fg font-bold text-lg shrink-0">{step.step}</span>
          <div className="min-w-0 flex-1">
            <h3 className="text-2xl font-bold">{step.title}</h3>
            <p className="text-base leading-relaxed mt-2 max-w-3xl">{step.explain}</p>
            {step.tip && <p className="mt-3 text-[15px] rounded-lg bg-accent-soft border px-3 py-2"><b>Tip:</b> {step.tip}</p>}
          </div>
        </div>
        <div className="mt-5 grid gap-3 md:grid-cols-2">
          {step.commands.map((id) => {
            const c = BY_ID[id];
            return (
              <div key={id} className="min-w-0 rounded-xl border p-4 bg-surface">
                <div className="flex items-start justify-between gap-2">
                  <code className="code-chip">{c.command}</code>
                  <CopyButton text={c.command} label="Copy command" />
                </div>
                <div className="font-bold mt-2">{c.meaning}</div>
                <p className="text-[15px] text-muted mt-0.5">{c.description}</p>
                <div className="mt-2"><CodeBlock code={c.example} /></div>
                {c.danger && <p className="mt-2 text-sm flex gap-1.5"><AlertTriangle className="size-4 text-critical shrink-0" /> {c.danger}</p>}
              </div>
            );
          })}
        </div>
        <div className="mt-5 flex justify-between">
          <Button disabled={active === 0} onClick={() => setActive((a) => a - 1)}>Previous step</Button>
          <Button variant="primary" disabled={active === WORKFLOW.length - 1} onClick={() => setActive((a) => a + 1)}>Next step</Button>
        </div>
      </Card>
    </div>
  );
}

type TabId = "reference" | "workflow";

export default function CommandsPage() {
  const [sp, setSp] = useSearchParams();
  const tab = (sp.get("tab") === "workflow" ? "workflow" : "reference") as TabId;
  // The account assistant moved to its own page; keep old links working.
  const legacyAsk = sp.get("run");
  const legacy = !!legacyAsk || sp.get("tab") === "assistant";
  const setTab = (t: TabId) => setSp(t === "reference" ? {} : { tab: t }, { replace: true });
  useEffect(() => { window.scrollTo({ top: 0 }); }, [tab]);
  if (legacy) return <Navigate to={legacyAsk ? `/insights?ask=${encodeURIComponent(legacyAsk)}` : "/insights"} replace />;
  return (
    <div>
      <PageHeader eyebrow="Knowledge base" title="Commands"
        description="A built-in reference of Git and GitHub commands — what each one means, when to use it and a practical example — plus a step-by-step workflow guide. Everything here is bundled with the app and works offline." />
      <Tabs<TabId> className="mb-6" value={tab} onChange={setTab} tabs={[
        { id: "reference", label: <span className="inline-flex items-center gap-1.5"><BookOpen className="size-4" /> Command reference</span>, count: COMMANDS.length },
        { id: "workflow", label: <span className="inline-flex items-center gap-1.5"><GraduationCap className="size-4" /> Learn the Git workflow</span> },
      ]} />
      <div key={tab} className="anim-fade-in">
        {tab === "reference" && <Reference />}
        {tab === "workflow" && <Workflow />}
      </div>
    </div>
  );
}
