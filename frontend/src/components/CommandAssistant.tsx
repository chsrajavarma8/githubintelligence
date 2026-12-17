import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bookmark, BookmarkCheck, ChartColumn, CornerDownLeft, FileText, GitPullRequest, History, MessageSquareText, Play, ShieldAlert, Trash2, Wrench,
} from "lucide-react";
import { api } from "@/lib/api";
import { cn, fmtDateTime, label } from "@/lib/format";
import type { CommandResult } from "@/lib/types";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, Notice } from "./ui";
import { JobProgress } from "./JobProgress";

/** Predefined questions, grouped. Each maps to a fixed, read-only action on the backend (no shell execution). */
const QUESTION_GROUPS: { title: string; icon: typeof Wrench; questions: { q: string; note?: string }[] }[] = [
  { title: "Attention & health", icon: Wrench, questions: [
    { q: "Show projects that need immediate attention." }, { q: "Compare my projects based on technical quality." },
    { q: "Generate an improvement roadmap for my projects." }] },
  { title: "Security & dependencies", icon: ShieldAlert, questions: [
    { q: "Find repositories with security problems." }, { q: "Find all repositories with outdated dependencies." }] },
  { title: "Documentation & potential", icon: FileText, questions: [
    { q: "Find repositories without proper documentation." }, { q: "Find potential open-source projects from my repositories." }] },
  { title: "Issues & pull requests", icon: GitPullRequest, questions: [
    { q: "Show all unanswered pull request comments." }, { q: "Show all issues created by AI." }] },
  { title: "Analysis & reports", icon: ChartColumn, questions: [
    { q: "Give me a weekly GitHub activity report." }, { q: "Analyze my most popular repository.", note: "starts an analysis" },
    { q: "Analyze all my repositories.", note: "starts an analysis" }] },
];

function Cell({ v, k }: { v: any; k: string }) {
  if (v === null || v === undefined || v === "") return <span className="text-subtle">—</span>;
  if (k === "severity" || k === "priority") return <Badge tone={v === "critical" ? "critical" : v === "high" ? "serious" : v === "medium" ? "warning" : "neutral"}>{label(String(v))}</Badge>;
  if (k === "verified") return <span>{v ? "Yes" : "No"}</span>;
  if (typeof v === "string" && /^https?:\/\//.test(v)) return <a href={v} target="_blank" rel="noreferrer" className="text-accent hover:underline">Open</a>;
  if (typeof v === "string" && /^\d{4}-\d\d-\d\dT/.test(v)) return <span className="whitespace-nowrap">{fmtDateTime(v)}</span>;
  if (typeof v === "number") return <span className="tabular">{Number.isInteger(v) ? v.toLocaleString() : v.toFixed(1)}</span>;
  return <span>{String(v)}</span>;
}

function ResultView({ r }: { r: CommandResult }) {
  if (r.kind === "job") return (
    <div className="space-y-2">
      <p className="text-sm text-muted">{r.summary}</p>
      {r.job_id && <JobProgress jobId={r.job_id} invalidate={[["repos"]]} />}
      {r.repo_id && <Link to={`/projects/${r.repo_id}`} className="text-sm text-accent hover:underline">Open repository page</Link>}
    </div>
  );
  if (r.kind === "message") return <Notice tone="warning">{r.summary}</Notice>;
  const rows = r.rows ?? [];
  const urlKey = rows[0] && "url" in rows[0] && !r.columns?.some((c) => c.key === "url") ? "url" : null;
  return (
    <div className="space-y-2">
      <p className="text-sm text-muted">{r.summary}</p>
      {rows.length === 0 ? <p className="text-sm text-subtle py-4">No results.</p> : (
        <div className="overflow-x-auto rounded-md border max-h-[480px]">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-surface-2"><tr className="text-left text-sm text-muted">{r.columns!.map((c) => <th key={c.key} className="px-3 py-2 font-medium whitespace-nowrap">{c.label}</th>)}{urlKey && <th className="px-3 py-2" />}</tr></thead>
            <tbody>
              {rows.map((row, i) => (
                <tr key={i} className="border-t align-top">
                  {r.columns!.map((c) => <td key={c.key} className="px-3 py-1.5 max-w-md"><Cell v={row[c.key]} k={c.key} /></td>)}
                  {urlKey && <td className="px-3 py-1.5"><Cell v={row[urlKey]} k="url" /></td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export function CommandAssistant() {
  // Opened from a Home insight tile (?ask=…) or an older link (?run=…): ask that question straight away.
  const qc = useQueryClient();
  const [sp, setSp] = useSearchParams();
  const [text, setText] = useState("");
  const [current, setCurrent] = useState<{ text: string; res: any } | null>(null);
  const autoRan = useRef(false);
  const history = useQuery({ queryKey: ["commands"], queryFn: () => api.get<any[]>("/commands") });
  const saved = useQuery({ queryKey: ["commands", "saved"], queryFn: () => api.get<{ id: number; text: string }[]>("/commands/saved") });
  const run = useMutation({
    mutationFn: (t: string) => api.post<any>("/commands", { text: t }),
    onSuccess: (res, t) => { setCurrent({ text: t, res }); qc.invalidateQueries({ queryKey: ["commands"] }); },
    onError: () => qc.invalidateQueries({ queryKey: ["commands"] }),
  });
  const save = useMutation({ mutationFn: (t: string) => api.post("/commands/saved", { text: t }), onSuccess: () => qc.invalidateQueries({ queryKey: ["commands", "saved"] }) });
  const unsave = useMutation({ mutationFn: (id: number) => api.del(`/commands/saved/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["commands", "saved"] }) });
  const del = useMutation({ mutationFn: (id: number) => api.del(`/commands/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["commands"] }) });

  useEffect(() => {
    const t = sp.get("ask") ?? sp.get("run");
    if (t && !autoRan.current) {
      autoRan.current = true;
      setText(t);
      run.mutate(t);
      setSp((p) => { p.delete("ask"); p.delete("run"); return p; }, { replace: true });
      setTimeout(() => document.getElementById("insight-answer")?.scrollIntoView({ behavior: "smooth", block: "start" }), 400);
    }
  }, [sp]); // eslint-disable-line react-hooks/exhaustive-deps

  const submit = (t: string) => { if (t.trim()) run.mutate(t.trim()); };
  const isSaved = (t: string) => saved.data?.some((s) => s.text === t);

  return (
    <div>
      <Notice className="mb-4">Ask about <b>your own GitHub account</b> in plain language. Answers come from the data synced to this machine; questions marked “starts an analysis” queue one. Nothing here runs shell commands, changes code, or merges, closes or deletes anything.</Notice>
      <Card className="p-5">
        <form onSubmit={(e) => { e.preventDefault(); submit(text); }} className="flex gap-2">
          <div className="relative flex-1">
            <MessageSquareText className="absolute left-3 top-1/2 -translate-y-1/2 size-4 text-subtle" />
            <input value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} placeholder="Ask a question, e.g. Which repositories have security problems?" aria-label="Question"
              className="h-10 w-full rounded-lg border bg-surface pl-9 pr-3 text-[15px] placeholder:text-subtle transition-colors hover:border-border-strong focus:outline-none focus:border-accent focus:ring-2 focus:ring-accent/25" />
          </div>
          <Button variant="primary" type="submit" loading={run.isPending} disabled={!text.trim()} className="h-10"><CornerDownLeft className="size-4" /> Ask</Button>
          <Button type="button" className="h-10" onClick={() => text.trim() && save.mutate(text.trim())} disabled={!text.trim() || isSaved(text.trim())} title="Save question" aria-label="Save question">
            {isSaved(text.trim()) ? <BookmarkCheck className="size-4" /> : <Bookmark className="size-4" />}
          </Button>
        </form>
      </Card>

      <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {QUESTION_GROUPS.map(({ title, icon: Icon, questions }) => (
          <Card key={title} className="p-4">
            <div className="flex items-center gap-2 font-bold text-[15px] mb-2.5">
              <span className="grid place-items-center size-7 rounded-md bg-accent-soft text-accent"><Icon className="size-4" /></span>{title}
            </div>
            <div className="grid gap-1.5">
              {questions.map(({ q, note }) => (
                <button key={q} onClick={() => { setText(q); submit(q); setTimeout(() => document.getElementById("insight-answer")?.scrollIntoView({ behavior: "smooth", block: "start" }), 300); }}
                  className={cn("rounded-lg border px-3 py-2 text-left text-[15px] leading-snug transition-colors cursor-pointer hover:bg-surface-2 hover:border-border-strong",
                    current?.text === q && "border-accent bg-accent-soft/60 font-semibold")}>
                  {q.replace(/\.$/, "")}
                  {note && <span className="block text-sm text-subtle font-normal">{note}</span>}
                </button>
              ))}
            </div>
          </Card>
        ))}
      </div>

      <div id="insight-answer" className="scroll-mt-24" />
      {run.isPending && <Card className="mt-4 p-5"><div className="skeleton h-5 w-1/3 rounded" /><div className="skeleton h-4 w-2/3 rounded mt-3" /><div className="skeleton h-4 w-1/2 rounded mt-2" /></Card>}
      {run.isError && <div className="mt-4"><ErrorState error={run.error} /></div>}
      {current && !run.isPending && (
        <Card className="mt-4 anim-rise">
          <CardHeader title={current.res.result.title} description={<>“{current.text}” → <span className="code-chip">{current.res.action}</span>{current.res.result.interpretation ? ` · ${current.res.result.interpretation}` : ""} {current.res.result.parser === "rules" && <Badge>keyword rules</Badge>}</>} />
          <div className="px-4 pb-4"><ResultView r={current.res.result} /></div>
        </Card>
      )}

      <div className="mt-4 grid gap-4 lg:grid-cols-[1fr_20rem]">
        <Card>
          <CardHeader title={<span className="inline-flex items-center gap-1.5"><History className="size-4" /> History</span>} />
          {history.error && <div className="p-4"><ErrorState error={history.error} /></div>}
          {history.data?.length === 0 && <EmptyState title="No questions yet" description="Pick one above or type your own." />}
          <ul className="divide-y border-t">
            {history.data?.map((h) => (
              <li key={h.id} className="flex items-center gap-3 px-4 py-2 text-sm">
                <Badge tone={h.status === "completed" ? "good" : h.status === "failed" ? "critical" : "accent"}>{label(h.status)}</Badge>
                <button className="truncate text-left hover:text-accent cursor-pointer" onClick={() => h.result && setCurrent({ text: h.text, res: { action: h.action, result: h.result } })} title={h.error ?? "Show result"}>{h.text}</button>
                <span className="ml-auto text-sm text-subtle whitespace-nowrap">{fmtDateTime(h.created_at)}</span>
                <Button size="sm" variant="ghost" onClick={() => { setText(h.text); submit(h.text); }} aria-label="Ask again" title="Ask again"><Play className="size-3.5" /></Button>
                <Button size="sm" variant="ghost" onClick={() => del.mutate(h.id)} aria-label="Delete" title="Delete"><Trash2 className="size-3.5" /></Button>
              </li>
            ))}
          </ul>
        </Card>
        <Card>
          <CardHeader title={<span className="inline-flex items-center gap-1.5"><Bookmark className="size-4" /> Saved</span>} />
          {saved.data?.length === 0 && <p className="px-4 pb-4 text-sm text-subtle">Save questions you ask often with the bookmark button.</p>}
          <ul className="divide-y border-t">
            {saved.data?.map((s) => (
              <li key={s.id} className="flex items-center gap-2 px-4 py-2 text-sm">
                <button className="truncate text-left hover:text-accent cursor-pointer" onClick={() => { setText(s.text); submit(s.text); }}>{s.text}</button>
                <Button size="sm" variant="ghost" className="ml-auto" onClick={() => unsave.mutate(s.id)} aria-label="Remove"><Trash2 className="size-3.5" /></Button>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  );
}
