import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Sparkles, ShieldAlert, FileWarning, PackageX, CircleDot, GitPullRequest, Wrench } from "lucide-react";
import { api } from "@/lib/api";
import { useStatus } from "@/lib/hooks";
import { CATEGORY_LABELS, cn, compact, fmtDate, fmtDateTime, num, timeAgo } from "@/lib/format";
import { Badge, Button, Card, CardHeader, Collapse, EmptyState, ErrorState, Loading, PageHeader, ScoreBadge, ScoreBar, Select, SeverityBadge, Skeleton, Stat, Tabs, Notice } from "@/components/ui";
import { BarList, Bars, ContributionHeatmap, Trend } from "@/components/charts";
import { ConnectCard } from "@/components/ConnectCard";
import { JobProgress } from "@/components/JobProgress";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function AccountStats() {
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["dash", "overview"], queryFn: () => api.get<any>("/dashboard/overview") });
  if (isLoading) return <Skeleton className="h-40" />;
  if (error) return <ErrorState error={error} onRetry={refetch} />;
  if (!data?.account) return null;
  const a = data.account, t = data.totals;
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-4 p-4 border-b">
        <img src={a.avatar_url} alt="" className="size-14 rounded-full border" />
        <div className="min-w-0">
          <div className="text-lg font-semibold">{a.name || a.login}</div>
          <a href={a.html_url} target="_blank" rel="noreferrer" className="text-sm text-muted hover:text-accent inline-flex items-center gap-1">
            {a.html_url.replace("https://", "")} <ExternalLink className="size-3" />
          </a>
          {a.bio && <div className="text-sm text-muted mt-0.5 line-clamp-1">{a.bio}</div>}
        </div>
        <div className="ml-auto text-sm text-subtle">Profile synced {timeAgo(a.synced_at)}</div>
      </div>
      <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-8 divide-y sm:divide-y-0">
        <Stat label="Repositories" value={num(t.repos_accessible)} sub={`${t.repos_owned} owned · ${t.archived} archived`} />
        <Stat label="Public / private" value={`${num(t.public)} / ${num(t.private)}`} sub={`${t.forks_owned} forks owned`} />
        <Stat label="Stars received" value={compact(t.stars_received)} sub="on owned repositories" />
        <Stat label="Forks received" value={compact(t.forks_received)} sub="on owned repositories" />
        <Stat label="Followers" value={num(t.followers)} sub={`${num(t.following)} following`} />
        <Stat label="Commits" value={compact(t.commit_contributions)} sub="commit contributions, all years" />
        <Stat label="Issues" value={`${num(t.issues_open)} open`} sub={`${num(t.issues_closed)} closed · your repositories`} />
        <Stat label="Pull requests" value={t.prs_authored === null ? "—" : num(t.prs_authored)} sub={t.prs_authored === null ? "search unavailable" : `${num(t.prs_authored_merged)} merged · authored by you`} />
      </div>
    </Card>
  );
}

function Contributions() {
  const [year, setYear] = useState<number | undefined>();
  const [view, setView] = useState<"daily" | "weekly" | "monthly" | "yearly">("daily");
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["dash", "contrib", year], queryFn: () => api.get<any>(`/dashboard/contributions${year ? `?year=${year}` : ""}`) });
  if (isLoading) return <Skeleton className="h-64" />;
  if (error) return <ErrorState error={error} onRetry={refetch} />;
  if (!data?.years?.length) return <Card><EmptyState title="No contribution data yet" description="It appears after the first sync." /></Card>;
  const s = data.summary ?? {};
  return (
    <Card>
      <CardHeader
        title="Contribution activity"
        description={`${num(s.total)} contributions in ${data.year}${s.restricted ? ` (incl. ${num(s.restricted)} private)` : ""}`}
        actions={
          <Select value={data.year} onChange={(e) => setYear(Number(e.target.value))} aria-label="Year">
            {data.years.map((y: number) => <option key={y} value={y}>{y}</option>)}
          </Select>
        }
      />
      <div className="px-4">
        <Tabs value={view} onChange={setView} tabs={[{ id: "daily", label: "Daily" }, { id: "weekly", label: "Weekly" }, { id: "monthly", label: "Monthly" }, { id: "yearly", label: "Yearly" }]} />
      </div>
      <div className="p-4">
        {view === "daily" && <ContributionHeatmap days={data.days} year={data.year} />}
        {view === "weekly" && <Bars data={data.weekly} x="week" y="count" unit="contributions" tickFormatter={(w: string) => fmtDate(w)} />}
        {view === "monthly" && <Bars data={data.monthly} x="month" y="count" unit="contributions" tickFormatter={(m: number) => MONTHS[m - 1]} />}
        {view === "yearly" && <Bars data={data.yearly} x="year" y="total" unit="contributions" />}
      </div>
      <div className="grid grid-cols-2 md:grid-cols-5 border-t">
        <Stat label="Commits" value={num(s.commits)} sub={`in ${data.year}`} />
        <Stat label="Pull requests · reviews" value={`${num(s.prs)} · ${num(s.reviews)}`} />
        <Stat label="Current streak" value={`${data.current_streak} day${data.current_streak === 1 ? "" : "s"}`} />
        <Stat label="Longest streak" value={`${data.longest_streak} days`} sub={data.longest_streak_range ? `${fmtDate(data.longest_streak_range[0])} – ${fmtDate(data.longest_streak_range[1])}` : undefined} />
        <Stat label="Most active" value={data.most_active_weekday ?? "—"} sub={data.top_days?.[0] ? `Top day ${fmtDate(data.top_days[0].date)} (${data.top_days[0].count})` : undefined} />
      </div>
    </Card>
  );
}

function RepoList({ rows, metric }: { rows: any[]; metric: (r: any) => React.ReactNode }) {
  if (!rows?.length) return <p className="text-sm text-subtle py-4 px-4">No repositories in this list.</p>;
  return (
    <ul className="divide-y">
      {rows.map((r) => (
        <li key={r.id} className="flex items-center gap-3 px-4 py-2">
          <Link to={`/projects/${r.id}`} className="text-sm font-medium hover:text-accent truncate">{r.full_name}</Link>
          {!!r.private && <Badge tone="outline">Private</Badge>}
          <span className="ml-auto text-sm text-muted tabular shrink-0">{metric(r)}</span>
        </li>
      ))}
    </ul>
  );
}

function RepositoryOverview() {
  const [tab, setTab] = useState("attention");
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["dash", "repos"], queryFn: () => api.get<any>("/dashboard/repos") });
  if (isLoading) return <Skeleton className="h-72" />;
  if (error) return <ErrorState error={error} onRetry={refetch} />;
  const lists: Record<string, { rows: any[]; metric: (r: any) => React.ReactNode }> = {
    attention: { rows: data.needs_attention, metric: (r) => <span className="inline-flex items-center gap-2">{r.high_findings ? `${r.high_findings} high/critical` : ""}<ScoreBadge value={r.health_score} /></span> },
    popular: { rows: data.most_popular, metric: (r) => `★ ${num(r.stars)} · ${num(r.forks)} forks` },
    active: { rows: data.most_active, metric: (r) => (r.commits_90d != null ? `${r.commits_90d} commits / 90d` : `pushed ${timeAgo(r.pushed_at)}`) },
    stale: { rows: data.least_maintained, metric: (r) => `last push ${timeAgo(r.pushed_at)}` },
    created: { rows: data.recently_created, metric: (r) => `created ${fmtDate(r.created_at)}` },
    updated: { rows: data.recently_updated, metric: (r) => `pushed ${timeAgo(r.pushed_at)}` },
  };
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_1.4fr] [&>*]:min-w-0">
      <Card>
        <CardHeader title="Languages" description={`Across ${data.count} repositories, by code size`} />
        <div className="px-4 pb-4">
          {data.languages.length ? <BarList items={data.languages.map((l: any) => ({ label: l.name, value: Math.round(l.share * 1000) / 10 }))} format={(v) => `${v}%`} max={100} /> : <p className="text-sm text-subtle">No language data.</p>}
        </div>
      </Card>
      <Card>
        <CardHeader title="Repositories" description={`${data.count} accessible`} actions={<Link to="/projects" className="text-sm text-accent hover:underline">All projects</Link>} />
        <div className="px-4">
          <Tabs value={tab} onChange={setTab} tabs={[
            { id: "attention", label: "Needs attention" }, { id: "popular", label: "Most popular" }, { id: "active", label: "Most active" },
            { id: "stale", label: "Least maintained" }, { id: "created", label: "Recently created" }, { id: "updated", label: "Recently updated" },
          ]} />
        </div>
        <RepoList {...lists[tab]} />
      </Card>
    </div>
  );
}

type HealthRepo = {
  id: number; full_name: string; private: boolean; overall: number | null; production_readiness: number | null;
  analyzed_at: string | null; status: string; flagged: boolean; scores: Record<string, number | null>;
  open_findings: { critical: number; high: number; medium: number; low: number };
};
type HealthData = {
  analyzed: number; total: number; repos: HealthRepo[]; repo: HealthRepo | null;
  overall: number | null; categories: Record<string, number | null>; history: { day: string; overall: number }[];
};

function HealthOverview() {
  const [repoId, setRepoId] = useState<string>(() => localStorage.getItem("ghi-health-repo") ?? "");
  const [showAll, setShowAll] = useState(false);
  const [order, setOrder] = useState<"least" | "most" | "name">("least");
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["dash", "health", repoId],
    queryFn: () => api.get<HealthData>(`/dashboard/health${repoId ? `?repo_id=${repoId}` : ""}`),
    placeholderData: (prev) => prev,
  });
  const pick = (id: string) => {
    setRepoId(id);
    id ? localStorage.setItem("ghi-health-repo", id) : localStorage.removeItem("ghi-health-repo");
  };
  // A remembered repository that is no longer analysed falls back to the average.
  useEffect(() => { if (data && repoId && !data.repo) pick(""); }, [data, repoId]); // eslint-disable-line react-hooks/exhaustive-deps

  if (isLoading) return <Skeleton className="h-64" />;
  if (error) return <ErrorState error={error} onRetry={refetch} />;
  if (!data) return null;
  if (!data.analyzed) {
    return (
      <Card>
        <CardHeader title="GitHub health" />
        <EmptyState title="No repositories analysed yet" description="Health scores are computed from repository analysis." action={<Link to="/projects"><Button variant="primary" size="sm">Go to Projects</Button></Link>} />
      </Card>
    );
  }
  const r = data.repo;
  const sorted = [...data.repos].sort((a, b) => order === "name" ? a.full_name.localeCompare(b.full_name)
    : order === "most" ? (b.overall ?? -1) - (a.overall ?? -1) : (a.overall ?? 101) - (b.overall ?? 101));
  const byName = [...data.repos].sort((a, b) => a.full_name.localeCompare(b.full_name));
  const sevs = ["critical", "high", "medium", "low"] as const;

  return (
    <Card>
      <CardHeader title="GitHub health"
        description={r ? <>Latest analysis of <b>{r.full_name}</b>{r.analyzed_at ? ` · ${timeAgo(r.analyzed_at)}` : ""}</> : `Average of the latest analysis of ${data.analyzed} of ${data.total} repositories`}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Select value={repoId} onChange={(e) => pick(e.target.value)} aria-label="Repository">
              <option value="">All repositories (average)</option>
              {byName.map((x) => <option key={x.id} value={String(x.id)}>{x.full_name}</option>)}
            </Select>
            <Button variant={showAll ? "soft" : "secondary"} onClick={() => setShowAll((v) => !v)} aria-expanded={showAll}>
              {showAll ? "Hide list" : `View all (${data.analyzed})`}
            </Button>
            <ScoreBadge value={data.overall} className="text-sm" />
          </div>
        } />

      {r && (
        <div className="mx-4 mb-4 flex flex-wrap items-center gap-x-5 gap-y-2 rounded-lg border bg-surface-2/50 px-4 py-3 text-[15px] anim-fade-in">
          <span><span className="text-muted">Health</span> <b className="tabular">{r.overall != null ? Math.round(r.overall) : "—"}</b></span>
          <span><span className="text-muted">Production ready</span> <b className="tabular">{r.production_readiness != null ? `${Math.round(r.production_readiness)}%` : "—"}</b></span>
          <span className="inline-flex flex-wrap items-center gap-1.5"><span className="text-muted">Open findings</span>
            {sevs.map((sv) => r.open_findings[sv] ? <span key={sv} className="inline-flex items-center gap-1"><SeverityBadge severity={sv} /><b className="tabular">{r.open_findings[sv]}</b></span> : null)}
            {!sevs.some((sv) => r.open_findings[sv]) && <b>none</b>}
          </span>
          {r.flagged && <Badge tone="critical">Flagged · last attempt failed</Badge>}
          {r.status === "partial" && <Badge tone="warning">Partial analysis</Badge>}
          <span className="ml-auto flex gap-2">
            <Link to={`/projects/${r.id}?tab=findings`}><Button size="sm" variant="ghost">Findings</Button></Link>
            <Link to={`/projects/${r.id}`}><Button size="sm" variant="primary">Open repository</Button></Link>
          </span>
        </div>
      )}

      <div className="grid gap-6 px-4 pb-4 md:grid-cols-2 [&>*]:min-w-0">
        <div>
          {Object.entries(data.categories).map(([k, v]) => <ScoreBar key={k} label={CATEGORY_LABELS[k] ?? k} value={v as number | null} />)}
        </div>
        <div>
          <div className="text-sm text-muted mb-1">{r ? `${r.full_name}: overall score by day` : "Average overall score by day"}</div>
          {data.history.length > 1
            ? <Trend data={data.history} x="day" y="overall" domain={[0, 100]} tickFormatter={(d: string) => fmtDate(d)} height={220} />
            : <p className="text-sm text-subtle py-8 text-center">{r ? "This repository's trend appears after it has been analysed on more than one day." : "History appears after repeated analyses."}</p>}
        </div>
      </div>

      <Collapse open={showAll}>
        <div className="border-t">
          <div className="flex flex-wrap items-center gap-2 px-4 py-3">
            <div className="font-bold text-[15px]">All analysed repositories</div>
            <span className="text-sm text-muted">Select a row to see its health above.</span>
            <Select value={order} onChange={(e) => setOrder(e.target.value as typeof order)} aria-label="Sort repositories" className="ml-auto">
              <option value="least">Least healthy first</option><option value="most">Healthiest first</option><option value="name">Name</option>
            </Select>
          </div>
          <div className="overflow-x-auto max-h-[28rem] overflow-y-auto">
            <table className="w-full min-w-[760px] text-[15px]">
              <thead className="sticky top-0 bg-surface-2 z-10"><tr className="text-left text-sm text-muted">
                {["Repository", "Health", "Security", "Code quality", "Testing", "Docs", "Open findings", "Analysed", ""].map((h) => <th key={h} className="px-4 py-2.5 font-semibold whitespace-nowrap">{h}</th>)}
              </tr></thead>
              <tbody>
                {sorted.map((x) => {
                  const sel = String(x.id) === repoId;
                  const cell = (v: number | null | undefined) => <span className="tabular">{v != null ? Math.round(v) : "—"}</span>;
                  return (
                    <tr key={x.id} onClick={() => pick(String(x.id))}
                      className={cn("border-t cursor-pointer transition-colors hover:bg-surface-2/70", sel && "bg-accent-soft/60")} aria-selected={sel}>
                      <td className="px-4 py-2.5"><span className="font-semibold">{x.full_name}</span>{x.flagged && <Badge tone="critical" className="ml-2">Flagged</Badge>}</td>
                      <td className="px-4 py-2.5 whitespace-nowrap"><ScoreBadge value={x.overall} /></td>
                      <td className="px-4 py-2.5">{cell(x.scores.security)}</td>
                      <td className="px-4 py-2.5">{cell(x.scores.code_quality)}</td>
                      <td className="px-4 py-2.5">{cell(x.scores.testing)}</td>
                      <td className="px-4 py-2.5">{cell(x.scores.documentation)}</td>
                      <td className="px-4 py-2.5 whitespace-nowrap text-sm">
                        {x.open_findings.critical + x.open_findings.high > 0
                          ? <><b>{x.open_findings.critical}</b> critical · <b>{x.open_findings.high}</b> high</>
                          : <span className="text-muted">{x.open_findings.medium + x.open_findings.low} lower</span>}
                      </td>
                      <td className="px-4 py-2.5 whitespace-nowrap text-sm text-muted">{x.analyzed_at ? timeAgo(x.analyzed_at) : "—"}</td>
                      <td className="px-4 py-2.5 text-right"><Link to={`/projects/${x.id}`} onClick={(e) => e.stopPropagation()} className="text-sm font-semibold underline underline-offset-2">Open</Link></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="px-4 py-3 border-t text-sm"><Link to="/projects?sort=health_asc" className="font-semibold underline underline-offset-2">See every repository in Projects</Link></div>
        </div>
      </Collapse>
    </Card>
  );
}

function AttentionTile({ icon: Icon, label, count, to }: { icon: typeof ShieldAlert; label: string; count: number; to: string }) {
  return (
    <Link to={to} className="flex items-center gap-3 rounded-md border px-3 py-2.5 hover:bg-surface-2">
      <Icon className="size-4 text-muted" />
      <span className="text-sm">{label}</span>
      <span className="ml-auto text-sm font-semibold tabular">{count}</span>
    </Link>
  );
}

function Insights({ geminiReady }: { geminiReady: boolean }) {
  const qc = useQueryClient();
  const att = useQuery({ queryKey: ["dash", "attention"], queryFn: () => api.get<any>("/dashboard/attention") });
  const ins = useQuery({ queryKey: ["dash", "insights"], queryFn: () => api.get<{ insights: any }>("/dashboard/insights") });
  const gen = useMutation({ mutationFn: () => api.post("/dashboard/insights"), onSuccess: () => qc.invalidateQueries({ queryKey: ["dash", "insights"] }) });
  const a = att.data;
  const i = ins.data?.insights;
  const cmd = (t: string) => `/insights?ask=${encodeURIComponent(t)}`;
  return (
    <Card>
      <CardHeader
        title={<span className="inline-flex items-center gap-1.5"><Sparkles className="size-4 text-accent" /> AI insights</span>}
        description={i ? `Generated ${fmtDateTime(i.generated_at)} (${i.trigger})` : "Daily summary at 08:00, or generate one now"}
        actions={<Button size="sm" onClick={() => gen.mutate()} loading={gen.isPending} disabled={!geminiReady} title={geminiReady ? "" : "Configure Gemini in Settings"}>Generate summary</Button>}
      />
      <div className="px-4 pb-4 space-y-4">
        {a && (
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            <AttentionTile icon={ShieldAlert} label="Critical / high problems" count={a.critical_findings.length} to={cmd("Show projects that need immediate attention")} />
            <AttentionTile icon={ShieldAlert} label="Security concerns" count={a.security.length} to={cmd("Find repositories with security problems")} />
            <AttentionTile icon={PackageX} label="Repos with outdated deps" count={a.outdated_dependencies.length} to={cmd("Find all repositories with outdated dependencies")} />
            <AttentionTile icon={FileWarning} label="Missing documentation" count={a.missing_documentation.length} to={cmd("Find repositories without proper documentation")} />
            <AttentionTile icon={GitPullRequest} label="PRs needing attention" count={a.pull_requests.length} to="/pulls?status=open" />
            <AttentionTile icon={Wrench} label="Need maintenance" count={a.maintenance.length} to={cmd("Show projects that need immediate attention")} />
          </div>
        )}
        {gen.isError && <ErrorState error={gen.error} />}
        {!geminiReady && !i && <Notice>Connect Gemini in Settings to get a written daily summary. The counts above are computed locally.</Notice>}
        {i && (
          <div className="space-y-3">
            <p className="text-sm font-medium">{i.headline}</p>
            <div className="grid gap-4 md:grid-cols-2">
              {[["Important problems", i.important_problems], ["Security concerns", i.security_concerns], ["Maintenance needed", i.maintenance_needed], ["Recommended next steps", i.recommended_next_steps]].map(([title, items]: any) => (
                <div key={title}>
                  <div className="text-sm font-medium text-muted uppercase tracking-wide mb-1.5">{title}</div>
                  {items.length ? (
                    <ul className="space-y-2">
                      {items.slice(0, 5).map((it: any, k: number) => (
                        <li key={k} className="text-sm">
                          <div className="flex items-center gap-2"><SeverityBadge severity={it.priority} /><span className="font-medium">{it.title}</span></div>
                          <div className="text-muted mt-0.5">{it.detail} {it.repo && <span className="text-subtle">· {it.repo}</span>}</div>
                        </li>
                      ))}
                    </ul>
                  ) : <p className="text-sm text-subtle">Nothing to report.</p>}
                </div>
              ))}
            </div>
          </div>
        )}
        {a?.unresolved_issues?.length > 0 && (
          <div>
            <div className="text-sm font-medium text-muted uppercase tracking-wide mb-1.5 flex items-center gap-1"><CircleDot className="size-3" /> Unresolved issues</div>
            <div className="flex flex-wrap gap-2">
              {a.unresolved_issues.map((u: any) => (
                <Link key={u.repo} to={`/issues?repo=${encodeURIComponent(u.repo)}`} className="text-sm rounded border px-2 py-1 hover:bg-surface-2">
                  {u.repo} · <span className="tabular">{u.open}</span> open{u.stale ? ` (${u.stale} > 90 days)` : ""}
                </Link>
              ))}
            </div>
          </div>
        )}
      </div>
    </Card>
  );
}

export default function HomePage() {
  const { data: status, isLoading } = useStatus();
  const [scanJob, setScanJob] = useState<string | null>(null);
  const qc = useQueryClient();
  const scan = useMutation({ mutationFn: () => api.post<{ job_id: string }>("/monitor/run"), onSuccess: (r) => setScanJob(r.job_id) });
  if (isLoading) return <Loading />;
  if (!status?.github.configured) return <ConnectCard />;
  const running = status.jobs.find((j) => j.kind === "monitor" || j.kind === "sync");
  if (!status.github.account) {
    return (
      <div className="max-w-xl mx-auto mt-10 space-y-4">
        <PageHeader title="Initial scan" description="Fetching your profile, repositories, issues and pull requests from GitHub." />
        {running || scanJob ? <JobProgress jobId={running?.id ?? scanJob} onDone={() => qc.invalidateQueries()} /> : <Button variant="primary" onClick={() => scan.mutate()} loading={scan.isPending}>Start initial scan</Button>}
        {scan.isError && <ErrorState error={scan.error} />}
      </div>
    );
  }
  return (
    <div className="space-y-5">
      <PageHeader title="Home" description="Your GitHub account at a glance. Every number comes from GitHub data synced to this machine." />
      {status.last_sync?.errors?.length ? (
        <Notice tone="warning">Last sync finished with {status.last_sync.errors.length} error(s): {status.last_sync.errors.slice(0, 2).join("; ")}{status.last_sync.errors.length > 2 ? "…" : ""}</Notice>
      ) : null}
      <AccountStats />
      <Contributions />
      <Insights geminiReady={status.gemini.configured && status.gemini.ai_enabled} />
      <RepositoryOverview />
      <HealthOverview />
    </div>
  );
}
