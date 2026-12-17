import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Archive, ExternalLink, Flag, GitBranch, GitFork, Lock, RotateCcw, Star, CircleDot, FolderGit2 } from "lucide-react";
import { api, qs } from "@/lib/api";
import { fmtDate, num, size, timeAgo } from "@/lib/format";
import type { Repo } from "@/lib/types";
import { Badge, Button, Card, EmptyState, ErrorState, Input, PageHeader, Pagination, ScoreBadge, Select, Skeleton, useDebounced } from "@/components/ui";
import { JobProgress } from "@/components/JobProgress";
import { PushAllButton } from "@/components/PushAll";

const STATUS_LABEL: Record<string, { text: string; tone: "good" | "warning" | "critical" | "neutral" | "accent" }> = {
  completed: { text: "Analysed", tone: "good" },
  partial: { text: "Partially analysed", tone: "warning" },
  running: { text: "Analysing…", tone: "accent" },
  failed: { text: "Flagged · analysis failed", tone: "critical" },
  pending: { text: "Not analysed", tone: "neutral" },
};

export function AnalysisStatus({ status, error }: { status: string | null; error?: string | null }) {
  const s = STATUS_LABEL[status ?? "pending"] ?? STATUS_LABEL.pending;
  return <Badge tone={s.tone} title={error ?? undefined}>{status === "failed" && <Flag className="size-3" />}{s.text}</Badge>;
}

function RepoCard({ r }: { r: Repo }) {
  return (
    <Card className="flex flex-col p-4 hover:border-accent/40 transition-colors">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <Link to={`/projects/${r.id}`} className="font-semibold hover:text-accent break-all">{r.full_name}</Link>
          <div className="mt-1 flex flex-wrap gap-1.5">
            <Badge tone="outline">{r.private ? <><Lock className="size-3" /> Private</> : "Public"}</Badge>
            {!!r.fork && <Badge tone="outline"><GitFork className="size-3" /> Fork</Badge>}
            {!!r.archived && <Badge tone="outline"><Archive className="size-3" /> Archived</Badge>}
            <AnalysisStatus status={r.analysis_status} error={r.analysis_error} />
            {!!r.critical_count && <Badge tone="critical">{r.critical_count} critical</Badge>}
          </div>
        </div>
        <a href={r.html_url} target="_blank" rel="noreferrer" className="text-subtle hover:text-fg" aria-label="Open on GitHub"><ExternalLink className="size-4" /></a>
      </div>
      {r.analysis_status === "failed" && (
        <Link to={`/projects/${r.id}`} className="mt-2 block rounded-lg border border-critical/30 bg-surface-2/60 px-3 py-2 text-sm hover:border-critical/60 transition-colors">
          <span className="font-bold">{r.analysis_error_detail?.title ?? "Analysis failed"}</span>
          <span className="block text-muted line-clamp-2">{r.analysis_error ?? "No reason was recorded."}</span>
          <span className="font-semibold underline underline-offset-2">See how to fix it</span>
        </Link>
      )}
      <p className="mt-2 text-sm text-muted line-clamp-2 min-h-10">{r.description || <span className="text-subtle italic">No description</span>}</p>
      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted tabular">
        {r.language && <span className="inline-flex items-center gap-1"><span className="size-2 rounded-full" style={{ background: "var(--series-1)" }} />{r.language}</span>}
        <span className="inline-flex items-center gap-1" title="Stars"><Star className="size-3" />{num(r.stars)}</span>
        <span className="inline-flex items-center gap-1" title="Forks"><GitFork className="size-3" />{num(r.forks)}</span>
        <span className="inline-flex items-center gap-1" title="Open issues and PRs"><CircleDot className="size-3" />{num(r.open_issues)}</span>
        <span className="inline-flex items-center gap-1" title="Branches"><GitBranch className="size-3" />{num(r.branch_count)}</span>
        <span title="Repository size">{size(r.size_kb)}</span>
      </div>
      <div className="mt-3 pt-3 border-t flex items-end justify-between gap-2 text-sm text-subtle">
        <div className="space-y-0.5">
          <div>Last commit {timeAgo(r.last_commit_at ?? r.pushed_at)}</div>
          <div>Updated {fmtDate(r.updated_at)} · Created {fmtDate(r.created_at)}</div>
        </div>
        {r.health_score != null && <ScoreBadge value={r.health_score} />}
      </div>
    </Card>
  );
}

export default function ProjectsPage() {
  const [sp, setSp] = useSearchParams();
  const [q, setQ] = useState(sp.get("q") ?? "");
  const dq = useDebounced(q);
  const [jobId, setJobId] = useState<string | null>(null);
  const f = {
    visibility: sp.get("visibility") ?? "", type: sp.get("type") ?? "", language: sp.get("language") ?? "",
    status: sp.get("status") ?? "", flag: sp.get("flag") ?? "", sort: sp.get("sort") ?? "updated", page: Number(sp.get("page") ?? 1),
  };
  const set = (k: string, v: string) => {
    const n = new URLSearchParams(sp);
    v ? n.set(k, v) : n.delete(k);
    if (k !== "page") n.delete("page");
    setSp(n, { replace: true });
  };
  const params = {
    q: dq, visibility: f.visibility, language: f.language, status: f.status, flag: f.flag, sort: f.sort, page: f.page, page_size: 24,
    archived: f.type === "archived" ? true : undefined, fork: f.type === "fork" ? true : f.type === "source" ? false : undefined,
  };
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["repos", params], queryFn: () => api.get<{ items: Repo[]; total: number; languages: string[]; flagged: number }>(`/repos${qs(params)}`) });
  const analyze = useMutation({
    mutationFn: (mode: "pending" | "all" | "flagged") =>
      api.post<{ job_id: string }>(`/repos/analyze-all${qs({ only_pending: mode === "pending", only_flagged: mode === "flagged" })}`),
    onSuccess: (r) => setJobId(r.job_id),
  });
  const flagged = data?.flagged ?? 0;

  return (
    <div>
      <PageHeader
        title="Projects"
        description="Every repository your token can access, with analysis status and health."
        actions={
          <>
            <PushAllButton variant="secondary" />
            {flagged > 0 && <Button onClick={() => analyze.mutate("flagged")} loading={analyze.isPending && analyze.variables === "flagged"}><RotateCcw className="size-4" /> Re-analyse flagged ({flagged})</Button>}
            <Button onClick={() => analyze.mutate("pending")} loading={analyze.isPending && analyze.variables === "pending"}>Analyse pending</Button>
            <Button variant="primary" onClick={() => analyze.mutate("all")} loading={analyze.isPending && analyze.variables === "all"}>Analyse all</Button>
          </>
        }
      />
      {analyze.isError && <div className="mb-3"><ErrorState error={analyze.error} /></div>}
      {jobId && <JobProgress jobId={jobId} invalidate={[["repos"]]} className="mb-4" />}
      {flagged > 0 && f.status !== "flagged" && (
        <div className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-critical/40 bg-surface px-4 py-3 anim-fade-in" role="status">
          <Flag className="size-5 text-critical shrink-0" />
          <div className="flex-1 min-w-56 text-[15px]">
            <b>{flagged} repositor{flagged === 1 ? "y is" : "ies are"} flagged</b>: the last analysis failed. Each card says why and how to fix it; other repositories were still analysed.
          </div>
          <Button size="sm" variant="secondary" onClick={() => set("status", "flagged")}>Show flagged</Button>
          <Button size="sm" variant="primary" onClick={() => analyze.mutate("flagged")} loading={analyze.isPending && analyze.variables === "flagged"}><RotateCcw className="size-4" /> Re-analyse flagged</Button>
        </div>
      )}

      <div className="flex flex-wrap gap-2 mb-4">
        <Input placeholder="Search name, description, topic…" value={q} onChange={(e) => { setQ(e.target.value); set("page", ""); }} className="w-full sm:w-64" aria-label="Search repositories" />
        <Select value={f.visibility} onChange={(e) => set("visibility", e.target.value)} aria-label="Visibility">
          <option value="">Public & private</option><option value="public">Public</option><option value="private">Private</option>
        </Select>
        <Select value={f.type} onChange={(e) => set("type", e.target.value)} aria-label="Type">
          <option value="">All types</option><option value="source">Sources (not forks)</option><option value="fork">Forked</option><option value="archived">Archived</option>
        </Select>
        <Select value={f.language} onChange={(e) => set("language", e.target.value)} aria-label="Language">
          <option value="">All languages</option>
          {data?.languages.map((l) => <option key={l} value={l}>{l}</option>)}
        </Select>
        <Select value={f.flag} onChange={(e) => set("flag", e.target.value)} aria-label="Condition">
          <option value="">Any condition</option><option value="recent">Recently updated (30d)</option><option value="starred">Starred</option>
          <option value="needs_improvement">Needs improvement (&lt; 60)</option><option value="critical">Critical issues</option>
        </Select>
        <Select value={f.status} onChange={(e) => set("status", e.target.value)} aria-label="Analysis status">
          <option value="">Any analysis status</option><option value="completed">Analysis completed</option><option value="pending">Analysis pending</option>
          <option value="partial">Partial</option><option value="flagged">Flagged (analysis failed)</option><option value="running">Running</option>
        </Select>
        <Select value={f.sort} onChange={(e) => set("sort", e.target.value)} aria-label="Sort" className="sm:ml-auto">
          <option value="updated">Recently updated</option><option value="stars">Most starred</option><option value="health">Healthiest</option>
          <option value="health_asc">Least healthy</option><option value="created">Newest</option><option value="issues">Most open issues</option>
          <option value="size">Largest</option><option value="name">Name</option>
        </Select>
      </div>

      {error && <ErrorState error={error} onRetry={refetch} />}
      {isLoading && <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-52" />)}</div>}
      {data && data.items.length === 0 && (
        <Card><EmptyState icon={FolderGit2} title="No repositories match" description={data.total === 0 && !dq && !f.visibility && !f.type ? "Sync GitHub to load your repositories." : "Try different filters."} /></Card>
      )}
      {data && data.items.length > 0 && (
        <>
          <div className="text-sm text-muted mb-2 tabular">{num(data.total)} repositories</div>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">{data.items.map((r) => <RepoCard key={r.id} r={r} />)}</div>
          <Pagination page={f.page} pageSize={24} total={data.total} onChange={(p) => set("page", String(p))} />
        </>
      )}
    </div>
  );
}
