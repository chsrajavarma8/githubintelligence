import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, CircleDot, CircleCheck, MessageSquare, Sparkles } from "lucide-react";
import { api, qs } from "@/lib/api";
import { fmtDate, fmtDateTime, label, num, timeAgo } from "@/lib/format";
import type { AiIssue, Issue } from "@/lib/types";
import { PushAllButton } from "@/components/PushAll";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, ExtLink, Input, List, Loading, Notice, PageHeader, Pagination, Select, SeverityBadge, Tabs, useDebounced } from "@/components/ui";

function IssueAI({ issue }: { issue: Issue }) {
  const qc = useQueryClient();
  const run = useMutation({ mutationFn: () => api.post(`/issues/${issue.id}/analyze`), onSuccess: () => qc.invalidateQueries({ queryKey: ["issues"] }) });
  const ai = issue.ai;
  return (
    <div className="px-4 pb-4 pt-1 bg-surface-2/50 text-sm space-y-3">
      <div className="flex items-center gap-2">
        <Button size="sm" onClick={() => run.mutate()} loading={run.isPending}><Sparkles className="size-3.5" />{ai?.root_cause ? "Re-analyse" : "Analyse with AI"}</Button>
        {ai?.analyzed_at && <span className="text-sm text-subtle">Analysed {fmtDateTime(ai.analyzed_at)}</span>}
        {run.isError && <span className="text-sm text-critical">{(run.error as Error).message}</span>}
      </div>
      {!ai && <p className="text-subtle">No AI analysis yet.</p>}
      {ai && (
        <div className="grid gap-3 md:grid-cols-2">
          <div className="md:col-span-2"><div className="text-sm text-muted">Summary</div><p>{ai.summary ?? ai.triage_summary}</p></div>
          {ai.kind && <div><div className="text-sm text-muted">Type · recommended priority</div><p className="flex items-center gap-2">{label(ai.kind)} {ai.recommended_priority && <SeverityBadge severity={ai.recommended_priority} />}{ai.critical && <Badge tone="critical">Critical</Badge>}</p></div>}
          {ai.related?.length > 0 && <div><div className="text-sm text-muted">Related issues</div>{ai.related.map((r: any, i: number) => <p key={i}><Badge tone={r.relation === "duplicate" ? "warning" : "neutral"}>{label(r.relation)}</Badge> {r.numbers.map((n: number) => `#${n}`).join(", ")} — <span className="text-muted">{r.reason}</span></p>)}</div>}
          {ai.root_cause && <div><div className="text-sm text-muted">Probable root cause</div><p>{ai.root_cause}</p></div>}
          {ai.possible_solution && <div><div className="text-sm text-muted">Possible solution</div><p>{ai.possible_solution}</p></div>}
          {ai.implementation_approach && <div><div className="text-sm text-muted">Implementation approach</div><p>{ai.implementation_approach}</p></div>}
          {ai.relevant_files?.length > 0 && <div><div className="text-sm text-muted">Relevant files</div><ul className="font-mono text-sm space-y-0.5">{ai.relevant_files.map((f: string) => <li key={f}>{f}</li>)}</ul></div>}
          {ai.missing_information?.length > 0 && <div><div className="text-sm text-muted">Missing information</div><List items={ai.missing_information} /></div>}
          <p className="md:col-span-2 text-sm text-subtle">AI-generated from the issue text and repository file list{ai.confidence != null ? ` · confidence ${Math.round(ai.confidence * 100)}%` : ""}. Verify before acting.</p>
        </div>
      )}
    </div>
  );
}

function Triage({ repo }: { repo: string }) {
  const qc = useQueryClient();
  const run = useMutation({ mutationFn: () => api.post<any>("/issues/triage", { repo }), onSuccess: () => qc.invalidateQueries({ queryKey: ["issues"] }) });
  const prior = useQuery({ queryKey: ["triage"], queryFn: () => api.get<any[]>("/issues/triage") });
  const data = run.data ?? prior.data?.find((t) => t.repo === repo);
  return (
    <Card className="mb-4">
      <CardHeader title={`AI triage — ${repo}`} description={data?.at ? `Last run ${fmtDateTime(data.at)}` : "Summarise open issues and detect duplicates and similar issues"} actions={<Button size="sm" onClick={() => run.mutate()} loading={run.isPending}><Sparkles className="size-3.5" /> Run triage</Button>} />
      {run.isError && <div className="px-4 pb-3 text-sm text-critical">{(run.error as Error).message}</div>}
      {data && (
        <div className="px-4 pb-4 grid gap-4 md:grid-cols-2 text-sm">
          <div><div className="text-sm text-muted mb-1">Duplicate & similar groups</div>
            {data.groups.length ? <ul className="space-y-1.5">{data.groups.map((g: any, i: number) => <li key={i}><Badge tone={g.relation === "duplicate" ? "warning" : "neutral"}>{label(g.relation)}</Badge> {g.issue_numbers.map((n: number) => `#${n}`).join(", ")} — <span className="text-muted">{g.reason}</span></li>)}</ul> : <p className="text-subtle">None found.</p>}
          </div>
          <div><div className="text-sm text-muted mb-1">Recurring unresolved themes</div><List items={data.unresolved_themes} /></div>
        </div>
      )}
    </Card>
  );
}

function AICreated() {
  const { data, isLoading, error } = useQuery({ queryKey: ["ai-issues"], queryFn: () => api.get<{ items: AiIssue[]; summary: Record<string, number> }>("/issues/ai-created") });
  if (isLoading) return <Card className="p-5"><Loading /></Card>;
  if (error) return <ErrorState error={error} />;
  if (!data?.items.length) return <Card><EmptyState icon={Sparkles} title="No issue-creation attempts yet" description="Critical and high findings become issues automatically during analysis (Settings → AI automation), or create them from findings on a repository page." /></Card>;
  return (
    <Card className="overflow-hidden">
      <CardHeader title="Creation log" description={`${data.summary.created} created · ${data.summary.automatic} automatically · ${data.summary.duplicates} duplicates linked instead of re-created · ${data.summary.failed_open} failed and awaiting retry`} />
      <div className="overflow-x-auto border-t">
        <table className="w-full text-[15px]">
          <thead className="bg-surface-2"><tr className="text-left text-sm text-muted">{["Date", "Repository", "Finding / issue", "Severity", "Trigger", "Result", "GitHub issue"].map((h) => <th key={h} className="px-4 py-2.5 font-semibold whitespace-nowrap">{h}</th>)}</tr></thead>
          <tbody>
            {data.items.map((r) => (
              <tr key={r.id} className="border-t align-top hover:bg-surface-2/50 transition-colors">
                <td className="px-4 py-2.5 whitespace-nowrap text-sm">{fmtDateTime(r.created_at)}</td>
                <td className="px-4 py-2.5 whitespace-nowrap">{r.repo_full_name}</td>
                <td className="px-4 py-2.5 min-w-64">
                  {r.finding_id ? <Link to={`/projects/${r.repo_id}?tab=findings&finding=${r.finding_id}`} className="font-semibold hover:underline underline-offset-2">{r.finding_title ?? r.title}</Link> : r.title}
                  {r.analysis_id && <div className="text-sm text-muted">Analysis #{r.analysis_id}</div>}
                  {r.status !== "created" && r.reason && <div className="text-sm text-muted break-words">{r.reason}</div>}
                </td>
                <td className="px-4 py-2.5">{r.severity ? <SeverityBadge severity={r.severity} /> : "—"}</td>
                <td className="px-4 py-2.5">{label(r.trigger ?? "manual")}</td>
                <td className="px-4 py-2.5"><Badge tone={r.status === "created" ? "accent" : r.status === "failed" ? "critical" : "outline"}>{r.status === "skipped_duplicate" ? "Duplicate linked" : label(r.status)}</Badge></td>
                <td className="px-4 py-2.5 whitespace-nowrap">{r.issue_url ? <ExtLink href={r.issue_url} className="font-semibold underline">#{r.issue_number ?? r.issue_url.split("/").pop()}</ExtLink> : r.status === "failed" && r.finding_id ? <Link to={`/projects/${r.repo_id}?tab=findings&finding=${r.finding_id}`} className="font-semibold underline">Retry</Link> : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

export default function IssuesPage() {
  const [sp, setSp] = useSearchParams();
  type View = "all" | "issues" | "ai";
  const view: View = sp.get("view") === "ai" ? "ai" : sp.get("view") === "issues" ? "issues" : "all";
  const setView = (v: View) => {
    const n = new URLSearchParams(sp);
    v === "all" ? n.delete("view") : n.set("view", v);
    n.delete("page");
    n.delete("focus");
    setSp(n, { replace: true });
  };
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const focus = Number(sp.get("focus") ?? 0);
  const [open, setOpen] = useState<number | null>(focus || null);
  const f = {
    state: sp.get("state") ?? (focus ? "all" : "open"), repo: sp.get("repo") ?? "", label: sp.get("label") ?? "", priority: sp.get("priority") ?? "",
    assignee: sp.get("assignee") ?? "", ai_kind: sp.get("ai_kind") ?? "", sort: sp.get("sort") ?? "updated", page: Number(sp.get("page") ?? 1),
  };
  const set = (k: string, v: string) => {
    const n = new URLSearchParams(sp);
    v ? n.set(k, v) : n.delete(k);
    if (k !== "page") n.delete("page");
    n.delete("focus");
    setSp(n, { replace: true });
  };
  const params = { ...f, q: dq, page_size: 50, origin: view === "ai" ? "ai" : view === "issues" ? "human" : "" };
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["issues", params],
    queryFn: () => api.get<{ items: Issue[]; total: number; labels: string[]; repos: string[]; counts: any; origin_counts: { all: number; human: number; ai: number } }>(`/issues${qs(params)}`),
    placeholderData: (prev) => prev,
  });
  const oc = data?.origin_counts;

  return (
    <div>
      <PageHeader title="Issues" description={data ? `${num(data.counts?.open ?? 0)} open · ${num(data.counts?.closed ?? 0)} closed across your repositories` : "Issues from every accessible repository"}
        actions={<PushAllButton />} />
      <Tabs<View> className="mb-4" value={view} onChange={setView} tabs={[
        { id: "all", label: "All issues", count: oc?.all },
        { id: "issues", label: <span className="inline-flex items-center gap-1.5"><CircleDot className="size-4" /> Issues</span>, count: oc?.human },
        { id: "ai", label: <span className="inline-flex items-center gap-1.5"><Sparkles className="size-4" /> AI-created issues</span>, count: oc?.ai },
      ]} />
      <p className="-mt-2 mb-4 text-sm text-muted">
        {view === "all" && "Every issue synced from your repositories, whoever opened it."}
        {view === "issues" && "Issues opened by people — excludes the ones this app created from findings."}
        {view === "ai" && "Issues this app opened on GitHub from analysis findings. The creation log below also lists duplicates that were linked and attempts that failed."}
      </p>
      {data && !data.origin_counts && (
        <Notice tone="warning" className="mb-4">
          <b>Restart the app to use these tabs.</b> The server running now is an older version that cannot tell AI-created issues from other issues, so every tab shows all issues. Close the app's terminal window (or press Ctrl+C in it), run <code className="code-chip">.\start.bat</code> again, then reload this page.
        </Notice>
      )}
      {(
        <>
          <div className="flex flex-wrap gap-2 mb-4">
            <Input placeholder="Search title or #number" value={q} onChange={(e) => setQ(e.target.value)} className="w-full sm:w-56" aria-label="Search issues" />
            <Select value={f.state} onChange={(e) => set("state", e.target.value)} aria-label="State"><option value="open">Open</option><option value="closed">Closed</option><option value="all">All</option></Select>
            <Select value={f.repo} onChange={(e) => set("repo", e.target.value)} aria-label="Repository"><option value="">All repositories</option>{data?.repos.map((r) => <option key={r} value={r}>{r}</option>)}</Select>
            <Select value={f.label} onChange={(e) => set("label", e.target.value)} aria-label="Label"><option value="">All labels</option>{data?.labels.map((l) => <option key={l} value={l}>{l}</option>)}</Select>
            <Select value={f.priority} onChange={(e) => set("priority", e.target.value)} aria-label="Priority"><option value="">Any priority</option><option value="critical">Critical</option><option value="high">High priority</option><option value="medium">Medium</option><option value="low">Low</option></Select>
            <Select value={f.assignee} onChange={(e) => set("assignee", e.target.value)} aria-label="Assignee"><option value="">Anyone</option><option value="me">Assigned to me</option><option value="unassigned">Unassigned</option></Select>
            <Select value={f.ai_kind} onChange={(e) => set("ai_kind", e.target.value)} aria-label="AI type"><option value="">Any AI type</option>{["bug", "feature_request", "security", "question", "documentation", "maintenance"].map((k) => <option key={k} value={k}>{label(k)}</option>)}</Select>
            <Select value={f.sort} onChange={(e) => set("sort", e.target.value)} aria-label="Sort" className="sm:ml-auto"><option value="updated">Recently updated</option><option value="created">Newest</option><option value="oldest">Oldest</option><option value="comments">Most commented</option></Select>
          </div>
          {f.repo && <Triage repo={f.repo} />}
          {error && <ErrorState error={error} onRetry={refetch} />}
          {isLoading && <Loading />}
          {data && data.items.length === 0 && <Card><EmptyState icon={view === "ai" ? Sparkles : CircleCheck}
            title={view === "ai" ? "No AI-created issues match" : "No issues match"}
            description={view === "ai" ? "New issues appear here as soon as the app creates them. Issues created before this update show up after the next Sync now." : "Try different filters."} /></Card>}
          {data && data.items.length > 0 && (
            <Card>
              <ul className="divide-y">
                {data.items.map((i) => (
                  <li key={i.id}>
                    <div className="flex items-start gap-3 px-4 py-2.5 hover:bg-surface-2/60 cursor-pointer" onClick={() => setOpen(open === i.id ? null : i.id)}>
                      {open === i.id ? <ChevronDown className="size-4 mt-0.5 text-subtle" /> : <ChevronRight className="size-4 mt-0.5 text-subtle" />}
                      {i.state === "open" ? <CircleDot className="size-4 mt-0.5 text-fg" aria-label="Open" /> : <CircleCheck className="size-4 mt-0.5 text-subtle" aria-label="Closed" />}
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <ExtLink href={i.html_url} className="text-sm font-medium"><span onClick={(e) => e.stopPropagation()}>{i.title}</span></ExtLink>
                          {i.ai_created && (i.finding_id
                            ? <Link to={`/projects/${i.repo_id}?tab=findings&finding=${i.finding_id}`} onClick={(e) => e.stopPropagation()} title="Open the finding this issue was created from"><Badge tone="accent"><Sparkles className="size-3" /> AI-created · finding</Badge></Link>
                            : <Badge tone="accent"><Sparkles className="size-3" /> AI-created</Badge>)}
                          {i.labels.map((l) => <Badge key={l} tone="outline">{l}</Badge>)}
                          {i.ai?.kind && <Badge tone="accent"><Sparkles className="size-3" />{label(i.ai.kind)}</Badge>}
                          {i.ai?.related?.some((r: any) => r.relation === "duplicate") && <Badge tone="warning">Possible duplicate</Badge>}
                        </div>
                        <div className="mt-0.5 text-sm text-muted">
                          {i.repo_full_name}#{i.number} · opened {fmtDate(i.created_at)} by {i.author} · updated {timeAgo(i.updated_at)}
                          {i.assignees.length > 0 && ` · assigned to ${i.assignees.join(", ")}`}
                          {i.closed_at && ` · closed ${fmtDate(i.closed_at)}`}
                        </div>
                        {i.ai?.summary && open !== i.id && <div className="mt-1 text-sm text-muted line-clamp-1"><Sparkles className="inline size-3 mr-1" />{i.ai.summary}</div>}
                      </div>
                      <div className="flex items-center gap-3 shrink-0">
                        <SeverityBadge severity={i.ai?.recommended_priority ?? i.priority} />
                        <span className="inline-flex items-center gap-1 text-sm text-muted tabular"><MessageSquare className="size-3" />{i.comments}</span>
                      </div>
                    </div>
                    {open === i.id && <IssueAI issue={i} />}
                  </li>
                ))}
              </ul>
              <div className="px-4"><Pagination page={f.page} pageSize={50} total={data.total} onChange={(p) => set("page", String(p))} /></div>
            </Card>
          )}
          {view === "ai" && <div className="mt-6"><AICreated /></div>}
        </>
      )}
    </div>
  );
}
