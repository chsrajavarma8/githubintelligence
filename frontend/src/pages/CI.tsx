import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, CircleCheck, CircleX, ExternalLink, Loader2, Repeat, Sparkles, Workflow } from "lucide-react";
import { api, qs } from "@/lib/api";
import { cn, fmtDateTime, label, timeAgo } from "@/lib/format";
import type { CISummary, WorkflowRun } from "@/lib/types";
import {
  Badge, Button, Card, CardHeader, EmptyState, ErrorState, ExtLink, List, Loading, Modal, Notice, PageHeader, Pagination,
  Select, Stat,
} from "@/components/ui";

const FAILED = ["failure", "timed_out", "startup_failure"];

function dur(s: number | null | undefined) {
  if (!s) return "—";
  return s < 60 ? `${s}s` : s < 3600 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
}

function Result({ r }: { r: Pick<WorkflowRun, "status" | "conclusion"> }) {
  if (r.status !== "completed") return <Badge tone="outline"><Loader2 className="size-3.5 animate-spin" /> {label(r.status)}</Badge>;
  if (r.conclusion === "success") return <Badge tone="good"><CircleCheck className="size-3.5" /> Passed</Badge>;
  if (FAILED.includes(r.conclusion ?? "")) return <Badge tone="critical"><CircleX className="size-3.5" /> {r.conclusion === "failure" ? "Failed" : label(r.conclusion)}</Badge>;
  return <Badge>{label(r.conclusion)}</Badge>;
}

function Explain({ run, onClose }: { run: WorkflowRun | null; onClose: () => void }) {
  const qc = useQueryClient();
  const detail = useQuery({ queryKey: ["ci-run", run?.id], queryFn: () => api.get<WorkflowRun>(`/ci/runs/${run!.id}`), enabled: !!run });
  const explain = useMutation({
    mutationFn: () => api.post(`/ci/runs/${run!.id}/explain`),
    onSuccess: () => { detail.refetch(); qc.invalidateQueries({ queryKey: ["ci-runs"] }); },
  });
  const r = detail.data ?? run;
  const ai = r?.ai;
  const failed = FAILED.includes(r?.conclusion ?? "");
  return (
    <Modal open={!!run} onClose={onClose} size="lg" title={r ? <>{r.workflow_name} #{r.run_number} · <span className="font-normal">{r.repo_full_name}</span></> : ""}
      footer={<>
        <Button onClick={onClose}>Close</Button>
        {r && <Button variant="secondary" onClick={() => window.open(r.html_url, "_blank", "noopener")}><ExternalLink className="size-4" /> Open on GitHub</Button>}
        {failed && <Button variant="primary" loading={explain.isPending} onClick={() => explain.mutate()}><Sparkles className="size-4" /> {ai ? "Explain again" : "Explain failure"}</Button>}
      </>}>
      {r && (
        <div className="space-y-4 text-[15px]">
          <div className="flex flex-wrap gap-2 items-center"><Result r={r} /><Badge tone="outline">{r.event}</Badge><Badge tone="outline">{r.branch}</Badge>
            <span className="text-sm text-muted">{fmtDateTime(r.created_at)} · {dur(r.duration_s)}{r.run_attempt > 1 ? ` · attempt ${r.run_attempt}` : ""}</span></div>
          {!failed && <Notice>This run did not fail, so there is nothing to explain.</Notice>}
          {failed && !ai && !explain.isPending && <Notice>Gemini reads the last {300} lines of the failed job's log (secrets redacted) and explains what went wrong.</Notice>}
          {explain.isPending && <Loading label="Reading the job log…" />}
          {explain.error && <ErrorState error={explain.error} />}
          {ai && !explain.isPending && (
            <div className="space-y-3">
              <p className="text-base font-bold">{ai.summary}</p>
              <div className="flex flex-wrap gap-2"><Badge tone="accent">{label(ai.category)}</Badge>{ai.is_flaky && <Badge tone="warning"><Repeat className="size-3.5" /> Probably flaky: re-run first</Badge>}
                <Badge tone="outline">{Math.round(ai.confidence * 100)}% confidence</Badge></div>
              <div><div className="text-sm font-bold uppercase tracking-wider text-subtle">Failing step</div>{ai.job && <span>{ai.job} → </span>}<b>{ai.failing_step}</b>{ai.job_url && <> · <ExtLink href={ai.job_url} className="underline">job log</ExtLink></>}</div>
              <div><div className="text-sm font-bold uppercase tracking-wider text-subtle">Root cause</div>{ai.root_cause}</div>
              <div><div className="text-sm font-bold uppercase tracking-wider text-subtle">How to fix it</div><List items={ai.fix_steps} /></div>
              {ai.likely_files.length > 0 && <div><div className="text-sm font-bold uppercase tracking-wider text-subtle">Files mentioned in the log</div><List items={ai.likely_files} /></div>}
              <p className="text-sm text-muted">AI estimate from {fmtDateTime(ai.analyzed_at)}. Check it against the log.</p>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}

export default function CIPage() {
  const [sp, setSp] = useSearchParams();
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); v ? n.set(k, v) : n.delete(k); if (k !== "page") n.delete("page"); if (k !== "run") n.delete("run"); setSp(n, { replace: true }); };
  const f = { repo_id: sp.get("repo") ?? "", conclusion: sp.get("result") ?? "", page: Number(sp.get("page") ?? 1) };
  const days = Number(sp.get("days") ?? 30);
  const summary = useQuery({ queryKey: ["ci-summary", days], queryFn: () => api.get<CISummary>(`/ci/summary?days=${days}`) });
  const params = { repo_id: f.repo_id, conclusion: f.conclusion, page: f.page, page_size: 50 };
  const runs = useQuery({ queryKey: ["ci-runs", params], queryFn: () => api.get<{ items: WorkflowRun[]; total: number }>(`/ci/runs${qs(params)}`) });
  const repos = useQuery({ queryKey: ["repos", "names"], queryFn: () => api.get<{ items: { id: number; full_name: string }[] }>("/repos?page_size=200&sort=name") });
  const runId = Number(sp.get("run") ?? 0);
  const focus = runs.data?.items.find((r) => r.id === runId) ?? (runId ? ({ id: runId } as WorkflowRun) : null);
  const s = summary.data;
  const workflows = (s?.workflows ?? []).filter((w) => !f.repo_id || String(w.repo_id) === f.repo_id);

  return (
    <div>
      <PageHeader title="CI / Actions" eyebrow="Monitoring"
        description="GitHub Actions runs from every monitored repository: what is failing now, success rates, flaky workflows, and an AI explanation of any failure. Read-only."
        actions={<Select value={String(days)} onChange={(e) => set("days", e.target.value)} aria-label="Period"><option value="7">Last 7 days</option><option value="30">Last 30 days</option><option value="90">Last 90 days</option></Select>} />
      {summary.error && <ErrorState error={summary.error} onRetry={summary.refetch} />}
      {s && (
        <div className="grid gap-3 grid-cols-2 lg:grid-cols-5 mb-5">
          <Stat icon={Activity} label="Runs" value={s.runs} sub={`${s.repos} repositories`} />
          <Stat icon={CircleCheck} label="Success rate" value={s.success_rate == null ? "—" : `${s.success_rate}%`} sub={`${s.success} passed · ${s.failed} failed`} />
          <Stat icon={CircleX} label="Failing now" value={s.failing_now} sub="workflows whose last run failed" />
          <Stat icon={Repeat} label="Flaky" value={s.flaky} sub="failed then passed on the same commit" />
          <Stat icon={Loader2} label="In progress" value={s.in_progress} sub={`${s.workflow_count} workflows`} />
        </div>
      )}
      {s && s.runs === 0 && s.in_progress === 0 && (
        <Card className="mb-5"><EmptyState icon={Workflow} title="No workflow runs yet" description="Runs are fetched on every sync. If your repositories use GitHub Actions and nothing appears, give the token Actions: read (fine-grained) or the repo scope (classic), then press Sync." /></Card>
      )}
      {workflows.length > 0 && (
        <Card className="mb-5 overflow-hidden">
          <CardHeader icon={Workflow} title="Workflows" description="Worst first. Flaky means the same commit both failed and passed." />
          <div className="overflow-x-auto"><table className="w-full text-[15px]">
            <thead className="text-left text-sm text-subtle border-y"><tr><th className="px-5 py-2">Workflow</th><th className="px-3">Last run</th><th className="px-3">Success</th><th className="px-3">Runs</th><th className="px-3">Avg time</th><th className="px-3" /></tr></thead>
            <tbody className="divide-y">{workflows.map((w) => (
              <tr key={`${w.repo_id}-${w.workflow_id}`} className="hover:bg-surface-2/60">
                <td className="px-5 py-2.5"><div className="font-bold">{w.workflow_name}</div><div className="text-sm text-muted">{w.repo_full_name}</div></td>
                <td className="px-3"><Result r={{ status: "completed", conclusion: w.last_conclusion }} /> <span className="text-sm text-muted">{timeAgo(w.last_run_at)}</span></td>
                <td className="px-3 font-bold">{w.success_rate == null ? "—" : `${w.success_rate}%`}{w.flaky && <Badge tone="warning" className="ml-2">Flaky ×{w.flaky_commits}</Badge>}</td>
                <td className="px-3">{w.runs}</td><td className="px-3">{dur(w.avg_duration_s)}</td>
                <td className="px-3 text-right whitespace-nowrap">{FAILED.includes(w.last_conclusion ?? "") && <Button size="sm" variant="soft" onClick={() => set("run", String(w.last_run_id))}><Sparkles className="size-4" /> Why did it fail?</Button>}</td>
              </tr>))}</tbody>
          </table></div>
        </Card>
      )}
      <Card className="p-4 mb-3 flex flex-wrap gap-2">
        <Select value={f.repo_id} onChange={(e) => set("repo", e.target.value)} aria-label="Repository" className="max-w-72"><option value="">All repositories</option>{repos.data?.items.map((r) => <option key={r.id} value={r.id}>{r.full_name}</option>)}</Select>
        <Select value={f.conclusion} onChange={(e) => set("result", e.target.value)} aria-label="Result"><option value="">All results</option><option value="failed">Failed</option><option value="success">Passed</option><option value="cancelled">Cancelled</option><option value="running">In progress</option></Select>
      </Card>
      {runs.error && <ErrorState error={runs.error} onRetry={runs.refetch} />}
      {runs.isLoading && <Card className="p-5"><Loading /></Card>}
      {runs.data && runs.data.items.length > 0 && (
        <Card className="overflow-hidden">
          <ul className="divide-y">{runs.data.items.map((r) => (
            <li key={r.id}>
              <button onClick={() => set("run", String(r.id))} className={cn("w-full text-left px-5 py-3 flex flex-wrap items-center gap-3 hover:bg-surface-2/60 cursor-pointer", runId === r.id && "bg-accent-soft/50")}>
                <Result r={r} />
                <div className="min-w-0 flex-1"><div className="font-bold truncate">{r.workflow_name} #{r.run_number}</div>
                  <div className="text-sm text-muted truncate">{r.repo_full_name} · {r.branch} · {r.event}{r.actor ? ` · ${r.actor}` : ""}</div></div>
                {r.ai && <Badge tone="accent"><Sparkles className="size-3.5" /> Explained</Badge>}
                <span className="text-sm text-muted" title={fmtDateTime(r.created_at)}>{timeAgo(r.created_at)} · {dur(r.duration_s)}</span>
              </button>
            </li>))}</ul>
          <div className="px-4"><Pagination page={f.page} pageSize={50} total={runs.data.total} onChange={(p) => set("page", String(p))} /></div>
        </Card>
      )}
      {runs.data && runs.data.items.length === 0 && s && s.runs > 0 && <Card><EmptyState title="No runs match these filters" /></Card>}
      <Explain run={focus} onClose={() => set("run", "")} />
    </div>
  );
}
