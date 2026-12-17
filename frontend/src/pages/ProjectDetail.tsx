import { useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Brush, CheckCircle2, CircleDashed, CircleX, Download, ExternalLink, FileText, Lock, Printer, Sparkles, Workflow, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { CATEGORY_LABELS, cn, fmtDate, fmtDateTime, label, num, size, timeAgo } from "@/lib/format";
import { Findings, FindingsTotals } from "@/components/Findings";
import type { Analysis, Finding, Repo, RoadmapItem, SectionSummary } from "@/lib/types";
import { Badge, Button, Card, CardHeader, Dropdown, EmptyState, ErrorHelpPanel, ErrorState, ExtLink, List, Loading, MenuItem, Notice, ScoreBadge, ScoreBar, SeverityBadge, Stat, Tabs, scoreWord } from "@/components/ui";
import { BarList, Trend } from "@/components/charts";
import { JobProgress } from "@/components/JobProgress";
import { AnalysisStatus } from "./Projects";

type Detail = { repo: Repo; analysis: Analysis | null; last_attempt: any; issue_counts: any; pr_counts: any; analysis_running: boolean };
const SEV_RANK: Record<string, number> = { critical: 0, high: 1, medium: 2, low: 3 };

function Section({ title, s, children }: { title: string; s?: SectionSummary | null; children?: React.ReactNode }) {
  return (
    <Card>
      <CardHeader title={title} />
      <div className="px-4 pb-4 space-y-3">
        {s ? (
          <>
            <p className="text-sm leading-relaxed">{s.summary}</p>
            <div className="grid gap-4 md:grid-cols-2">
              <div><div className="text-sm font-medium text-muted mb-1">Strengths</div><List items={s.strengths} /></div>
              <div><div className="text-sm font-medium text-muted mb-1">Weaknesses</div><List items={s.weaknesses} /></div>
            </div>
          </>
        ) : <p className="text-sm text-subtle">AI assessment not available for this analysis.</p>}
        {children}
      </div>
    </Card>
  );
}

function ExecutiveSummary({ repo, a, findings }: { repo: Repo; a: Analysis; findings: Finding[] }) {
  const r = a.report;
  const ex = r.synthesis?.executive_summary;
  const u = r.overview?.understanding;
  const langs = Object.keys(repo.languages ?? {}).slice(0, 6);
  const tech = u?.tech_stack?.length ? u.tech_stack : langs;
  const sorted = [...findings].sort((x, y) => SEV_RANK[x.severity] - SEV_RANK[y.severity]);
  const problems = ex?.major_problems?.length ? ex.major_problems : sorted.filter((f) => f.severity === "critical" || f.severity === "high").slice(0, 6).map((f) => f.title);
  const opportunities = ex?.improvement_opportunities?.length ? ex.improvement_opportunities : (r.roadmap ?? []).filter((i) => i.term === "short").slice(0, 6).map((i) => i.title);
  const scored = Object.entries(a.scores).filter(([k, v]) => v != null && CATEGORY_LABELS[k]) as [string, number][];
  const weakest = [...scored].sort((x, y) => x[1] - y[1]).slice(0, 2).map(([k, v]) => `${CATEGORY_LABELS[k].toLowerCase()} (${Math.round(v)})`);
  const strongest = [...scored].sort((x, y) => y[1] - x[1]).slice(0, 2).map(([k, v]) => `${CATEGORY_LABELS[k].toLowerCase()} (${Math.round(v)})`);
  const crit = findings.filter((f) => f.severity === "critical").length;
  const high = findings.filter((f) => f.severity === "high").length;
  const condition = ex?.current_condition ??
    `Overall health is ${Math.round(a.overall)}/100 (${scoreWord(a.overall).toLowerCase()}). Strongest areas: ${strongest.join(", ") || "—"}; weakest: ${weakest.join(", ") || "—"}. ` +
    `${findings.length} open finding${findings.length === 1 ? "" : "s"}, including ${crit} critical and ${high} high.`;
  const purpose = ex?.overview ?? (u ? `${u.purpose}` : repo.description || "No description is available for this repository.");
  return (
    <Card className="overflow-hidden">
      <div className="grid lg:grid-cols-[1fr_auto] [&>*]:min-w-0">
        <div className="p-5 sm:p-6">
          <div className="text-sm font-bold uppercase tracking-wider text-subtle">Executive summary</div>
          <p className="mt-2 text-lg leading-relaxed">{purpose}</p>
          {tech.length > 0 && <div className="mt-3 flex flex-wrap gap-1.5">{tech.map((t) => <Badge key={t} tone="accent">{t}</Badge>)}</div>}
          <div className="mt-5">
            <div className="text-sm font-bold uppercase tracking-wider text-subtle">Current condition</div>
            <p className="mt-1 text-[15px] leading-relaxed">{condition}</p>
          </div>
        </div>
        <div className="flex lg:flex-col items-center justify-center gap-4 px-6 py-5 bg-accent text-accent-fg">
          <div className="text-center">
            <div className="text-sm font-semibold opacity-85">Overall health</div>
            <div className="text-6xl font-bold tabular leading-none mt-1">{Math.round(a.overall)}</div>
            <div className="text-sm font-semibold mt-1">{scoreWord(a.overall)} · out of 100</div>
          </div>
          <div className="text-center text-sm opacity-90">
            <div><b className="tabular">{crit}</b> critical · <b className="tabular">{high}</b> high</div>
            <div>Production ready {a.production_readiness}%</div>
          </div>
        </div>
      </div>
      <div className="grid md:grid-cols-2 border-t">
        <div className="p-5 md:border-r">
          <div className="text-sm font-bold uppercase tracking-wider text-subtle mb-2">Major problems</div>
          <List items={problems} empty="No critical or high-severity problems were found." />
        </div>
        <div className="p-5 border-t md:border-t-0">
          <div className="text-sm font-bold uppercase tracking-wider text-subtle mb-2">Improvement opportunities</div>
          <List items={opportunities} empty="No roadmap items." />
        </div>
      </div>
      <div className="px-5 py-2.5 border-t text-sm text-muted bg-surface-2/50">
        {ex ? "Written by Gemini from the analysis data and scores above." : "Computed from the analysis scores and findings (AI summary not available for this run — re-run the analysis to generate it)."}
      </div>
    </Card>
  );
}

function Roadmap({ items }: { items: RoadmapItem[] }) {
  if (!items?.length) return <Card><EmptyState title="No roadmap yet" /></Card>;
  const sorted = [...items].sort((a, b) => SEV_RANK[a.priority] - SEV_RANK[b.priority]);
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {(["short", "long"] as const).map((term) => (
        <Card key={term}>
          <CardHeader title={term === "short" ? "Short-term" : "Long-term"} description={term === "short" ? "Quick wins and must-fix items" : "Structural improvements"} />
          <ol className="divide-y border-t">
            {sorted.filter((i) => i.term === term).map((i, k) => (
              <li key={k} className="px-4 py-3 text-sm">
                <div className="flex flex-wrap items-center gap-2"><SeverityBadge severity={i.priority} /><span className="font-medium">{i.title}</span><Badge tone="outline">{label(i.complexity)} effort</Badge></div>
                <div className="mt-1 text-sm font-mono text-muted">{i.affected}</div>
                <dl className="mt-2 grid gap-1.5 text-sm">
                  <div><dt className="inline text-muted">Problem: </dt><dd className="inline">{i.problem}</dd></div>
                  <div><dt className="inline text-muted">Why: </dt><dd className="inline">{i.why_it_matters}</dd></div>
                  <div><dt className="inline text-muted">Solution: </dt><dd className="inline">{i.solution}</dd></div>
                  <div><dt className="inline text-muted">Benefit: </dt><dd className="inline">{i.expected_benefit}</dd></div>
                </dl>
              </li>
            ))}
            {!sorted.some((i) => i.term === term) && <li className="px-4 py-3 text-sm text-subtle">None.</li>}
          </ol>
        </Card>
      ))}
    </div>
  );
}

function Market({ a, repo }: { a: Analysis; repo: Repo }) {
  const qc = useQueryClient();
  const run = useMutation({ mutationFn: () => api.post(`/repos/${repo.id}/market`), onSuccess: () => qc.invalidateQueries({ queryKey: ["repo", repo.id] }) });
  const m = a.report.market;
  return (
    <div className="space-y-4">
      <Notice tone="warning">
        <strong>AI-generated estimate.</strong> Market analysis is Gemini's qualitative judgement from the code and README. It contains no verified market statistics, revenue or valuations.
        Verified facts are limited to GitHub data: {num(repo.stars)} stars, {num(repo.forks)} forks, {num(repo.open_issues)} open issues, created {fmtDate(repo.created_at)}.
      </Notice>
      <div className="flex items-center gap-2">
        <Button onClick={() => run.mutate()} loading={run.isPending}>{m ? "Re-run market analysis" : "Run market analysis"}</Button>
        {m?.generated_at && <span className="text-sm text-subtle">Generated {fmtDateTime(m.generated_at)}</span>}
        {run.isError && <span className="text-sm text-critical">{(run.error as Error).message}</span>}
      </div>
      {!m ? <Card><EmptyState icon={Sparkles} title="No market analysis yet" description="Run it on demand, or enable the Market category in Settings → AI Automation." /></Card> : (
        <>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader title="Project value scores" description="AI estimates, 0–100" />
              <div className="px-4 pb-4">
                <BarList max={100} items={m.value_scores.map((v) => ({ label: label(v.dimension), value: v.score, hint: v.rationale }))} />
                <ul className="mt-4 space-y-1.5 text-sm text-muted">{m.value_scores.map((v) => <li key={v.dimension}><span className="font-medium text-fg">{label(v.dimension)}:</span> {v.rationale}</li>)}</ul>
              </div>
            </Card>
            <Card>
              <CardHeader title="Market analysis" description={m.category} />
              <div className="px-4 pb-4 space-y-3 text-sm">
                <p><span className="text-muted">Problem solved: </span>{m.problem_solved}</p>
                <p><span className="text-muted">Unique selling proposition: </span>{m.unique_selling_proposition}</p>
                <p><span className="text-muted">Demand (qualitative): </span>{m.demand_assessment}</p>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div><div className="text-sm font-medium text-muted mb-1">Target users</div><List items={m.target_users} /></div>
                  <div><div className="text-sm font-medium text-muted mb-1">Potential customers</div><List items={m.potential_customers} /></div>
                </div>
              </div>
            </Card>
          </div>
          <Card>
            <CardHeader title="Existing alternatives" description="“Well-known” means Gemini is confident the product exists; anything else is an unverified suggestion to check yourself." />
            <ul className="divide-y border-t">
              {m.competitors.length ? m.competitors.map((c, i) => (
                <li key={i} className="px-4 py-2.5 text-sm flex flex-wrap gap-2 items-baseline">
                  <span className="font-medium">{c.name}</span>
                  <Badge tone={c.verification === "well_known_product" ? "accent" : "warning"}>{c.verification === "well_known_product" ? "Well-known (AI)" : "Unverified"}</Badge>
                  <span className="text-muted">{c.description}</span>
                </li>
              )) : <li className="px-4 py-3 text-sm text-subtle">None identified.</li>}
            </ul>
          </Card>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {([["Market gaps", m.market_gaps], ["Competitive advantages", m.competitive_advantages], ["Weaknesses", m.weaknesses], ["Features competitors provide", m.competitor_features_missing], ["Possible integrations", m.possible_integrations], ["Monetization models", m.monetization_models], ["Productization opportunities", m.productization_opportunities]] as [string, string[]][]).map(([t, items]) => (
              <Card key={t}><CardHeader title={t} /><div className="px-4 pb-4"><List items={items} /></div></Card>
            ))}
            <Card><CardHeader title="Caveats" /><p className="px-4 pb-4 text-sm text-muted">{m.caveats}</p></Card>
          </div>
        </>
      )}
    </div>
  );
}

function Check({ ok, children }: { ok: boolean | null; children: React.ReactNode }) {
  return (
    <li className="flex items-center gap-2 text-sm">
      {ok === null ? <CircleDashed className="size-4 text-subtle" /> : ok ? <CheckCircle2 className="size-4 text-good" /> : <XCircle className="size-4 text-critical" />}
      <span>{children}</span>
      <span className="sr-only">{ok ? "present" : "missing"}</span>
    </li>
  );
}

function History({ repoId }: { repoId: number }) {
  const { data } = useQuery({ queryKey: ["history", repoId], queryFn: () => api.get<any>(`/repos/${repoId}/history`) });
  if (!data) return <Loading />;
  const pts = data.points.map((p: any) => ({ ...p, overall: Math.round(p.overall) }));
  const cmp = pts.length >= 2 ? [pts[pts.length - 2], pts[pts.length - 1]] : null;
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader title="Health over time" description="Overall score after each analysis" />
        <div className="px-4 pb-4">{pts.length > 1 ? <Trend data={pts} x="recorded_at" y="overall" domain={[0, 100]} tickFormatter={(d: string) => fmtDate(d)} /> : <p className="text-sm text-subtle py-6 text-center">Appears after two or more analyses.</p>}</div>
      </Card>
      {cmp && (
        <Card>
          <CardHeader title="Previous vs current" description={`${fmtDateTime(cmp[0].recorded_at)} → ${fmtDateTime(cmp[1].recorded_at)}`} />
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-sm text-muted border-y"><th className="px-4 py-2 font-medium">Category</th><th className="px-4 py-2 font-medium text-right">Previous</th><th className="px-4 py-2 font-medium text-right">Current</th><th className="px-4 py-2 font-medium text-right">Change</th></tr></thead>
              <tbody>
                {["overall", ...Object.keys(CATEGORY_LABELS).filter((k) => k in (cmp[1].scores ?? {}))].map((k) => {
                  const a = k === "overall" ? cmp[0].overall : cmp[0].scores?.[k];
                  const b = k === "overall" ? cmp[1].overall : cmp[1].scores?.[k];
                  const d = a != null && b != null ? Math.round(b - a) : null;
                  return (
                    <tr key={k} className="border-b last:border-0">
                      <td className="px-4 py-1.5">{k === "overall" ? "Overall" : CATEGORY_LABELS[k]}</td>
                      <td className="px-4 py-1.5 text-right tabular">{a ?? "—"}</td>
                      <td className="px-4 py-1.5 text-right tabular">{b ?? "—"}</td>
                      <td className={cn("px-4 py-1.5 text-right tabular", d && d !== 0 && "font-bold")}>{d == null ? "—" : d > 0 ? `▲ ${d}` : d < 0 ? `▼ ${-d}` : "0"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}
      <Card>
        <CardHeader title="Analysis runs" />
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="text-left text-sm text-muted border-y">{["Started", "Status", "Mode", "Score", "Files", "Tokens", "New", "Resolved", "Issues", "Commit"].map((h) => <th key={h} className="px-3 py-2 font-medium whitespace-nowrap">{h}</th>)}</tr></thead>
            <tbody>
              {data.analyses.map((a: any) => (
                <tr key={a.id} className="border-b last:border-0" title={a.error ?? undefined}>
                  <td className="px-3 py-1.5 whitespace-nowrap">{fmtDateTime(a.started_at)}</td>
                  <td className="px-3 py-1.5"><AnalysisStatus status={a.status} error={a.error} /></td>
                  <td className="px-3 py-1.5">{a.mode ?? "—"}</td>
                  <td className="px-3 py-1.5 tabular">{a.overall ?? "—"}</td>
                  <td className="px-3 py-1.5 tabular">{num(a.files_analyzed)}</td>
                  <td className="px-3 py-1.5 tabular">{num(a.tokens_used)}</td>
                  <td className="px-3 py-1.5 tabular">{num(a.new_findings)}</td>
                  <td className="px-3 py-1.5 tabular">{num(a.resolved_findings)}</td>
                  <td className="px-3 py-1.5 tabular">{num(a.issues_created ?? 0)}</td>
                  <td className="px-3 py-1.5 font-mono text-sm">{a.head_sha?.slice(0, 7) ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

export default function ProjectDetailPage() {
  const { id } = useParams();
  const repoId = Number(id);
  const qc = useQueryClient();
  const nav = useNavigate();
  const [sp, setSp] = useSearchParams();
  const tab = sp.get("tab") === "dependencies" ? "deps" : sp.get("tab") || "overview";
  const focusId = sp.get("finding") ? Number(sp.get("finding")) : null;
  const setTab = (t: string) => setSp(t === "overview" ? {} : { tab: t }, { replace: true });
  const [jobId, setJobId] = useState<string | null>(null);
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["repo", repoId], queryFn: () => api.get<Detail>(`/repos/${repoId}`) });
  const analyze = useMutation({ mutationFn: (force: boolean) => api.post<{ job_id: string }>(`/repos/${repoId}/analyze?force=${force}`), onSuccess: (r) => setJobId(r.job_id) });
  const findingsQ = useQuery({ queryKey: ["findings", repoId, "open"], queryFn: () => api.get<Finding[]>(`/repos/${repoId}/findings?status=open`), enabled: !!data });
  const byCat = useMemo(() => {
    const m: Record<string, Finding[]> = {};
    for (const f of findingsQ.data ?? []) (m[f.category] ??= []).push(f);
    return m;
  }, [findingsQ.data]);

  if (isLoading) return <Loading />;
  if (error) return <ErrorState error={error} onRetry={refetch} />;
  if (!data) return null;
  const { repo, analysis: a } = data;
  const r = a?.report;
  const facts = a?.facts ?? {};
  const docs = facts.docs ?? {};
  const testing = facts.testing ?? {};
  const deps = r?.dependencies;
  const goFinding = (id: number) => setSp({ tab: "findings", finding: String(id) }, { replace: true });
  const catList = (c: string) => (byCat[c]?.length ? <ul className="space-y-1">{byCat[c].map((f) => <li key={f.id}><button onClick={() => goFinding(f.id)} className="flex items-center gap-2 text-[15px] text-left hover:underline underline-offset-2 cursor-pointer"><SeverityBadge severity={f.severity} /> {f.title}</button></li>)}</ul> : <p className="text-sm text-subtle">No open findings in this category.</p>);

  return (
    <div className="space-y-4">
      <Link to="/projects" className="inline-flex items-center gap-1 text-sm text-muted hover:text-fg"><ArrowLeft className="size-4" /> Projects</Link>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold break-all flex items-center gap-2">{repo.full_name} {!!repo.private && <Lock className="size-4 text-muted" />}</h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-sm text-muted">
            <AnalysisStatus status={repo.analysis_status} error={repo.analysis_error} />
            {!!repo.fork && <Badge tone="outline">Fork</Badge>}
            {!!repo.archived && <Badge tone="outline">Archived</Badge>}
            <ExtLink href={repo.html_url} className="inline-flex items-center gap-1">GitHub <ExternalLink className="size-3" /></ExtLink>
            {repo.homepage && <ExtLink href={repo.homepage}>Homepage</ExtLink>}
            <span>Last analysed {timeAgo(repo.last_analyzed_at)}</span>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Dropdown label="Export report" trigger={({ toggle, open }) => <Button onClick={toggle} aria-expanded={open}><Download className="size-4" /> Export</Button>}>
            <MenuItem icon={FileText} href={`/api/repos/${repoId}/report.md`}>Markdown (.md)</MenuItem>
            <MenuItem icon={Printer} href={`/api/repos/${repoId}/report.html`}>Printable page / PDF</MenuItem>
          </Dropdown>
          <Button onClick={() => nav(`/ci?repo=${repoId}`)}><Workflow className="size-4" /> CI</Button>
          <Button onClick={() => nav(`/cleanup?repo=${repoId}`)}><Brush className="size-4" /> Branches</Button>
          <Button onClick={() => analyze.mutate(true)} loading={analyze.isPending && analyze.variables === true} disabled={data.analysis_running}>Full re-analysis</Button>
          <Button variant="primary" onClick={() => analyze.mutate(false)} loading={analyze.isPending && analyze.variables === false} disabled={data.analysis_running}>{a ? "Analyse changes" : "Analyse"}</Button>
        </div>
      </div>
      {analyze.isError && <ErrorState error={analyze.error} />}
      {jobId && <JobProgress jobId={jobId} invalidate={[["repo", String(repoId)], ["findings"], ["history"]]} onDone={() => { qc.invalidateQueries({ queryKey: ["repo", repoId] }); qc.invalidateQueries({ queryKey: ["findings", repoId] }); qc.invalidateQueries({ queryKey: ["history", repoId] }); }} />}
      {data.last_attempt?.status === "failed" && (data.last_attempt.error_detail
        ? <div className="space-y-1.5">
            <div className="flex items-center gap-2 text-sm text-muted"><Badge tone="critical">Flagged</Badge> Latest attempt failed {fmtDateTime(data.last_attempt.started_at)}{a ? " · showing the last successful analysis below" : ""}</div>
            <ErrorHelpPanel help={data.last_attempt.error_detail} onRetry={() => analyze.mutate(true)} retrying={analyze.isPending} retryLabel="Re-analyse now" />
          </div>
        : <Notice tone="warning">The latest analysis attempt failed ({fmtDateTime(data.last_attempt.started_at)}): {data.last_attempt.error}{a ? " Showing the last successful analysis." : ""}</Notice>)}
      {r?.errors?.length ? <Notice tone="warning">This analysis is partial. Failed steps: {r.errors.join("; ")}</Notice> : null}

      <Card className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8">
        <Stat label="Health" value={a ? Math.round(a.overall) : "—"} sub={a ? <ScoreBadge value={a.overall} /> : "not analysed"} />
        <Stat label="Production ready" value={a ? `${a.production_readiness}%` : "—"} />
        <Stat label="Language" value={repo.language ?? "—"} />
        <Stat label="Stars · forks" value={`${num(repo.stars)} · ${num(repo.forks)}`} />
        <Stat label="Open issues" value={num(data.issue_counts?.open_issues ?? 0)} sub={`${num(data.pr_counts?.open ?? 0)} open PRs`} />
        <Stat label="Branches" value={num(repo.branch_count)} sub={`${num(repo.commit_count)} commits on ${repo.default_branch}`} />
        <Stat label="Last commit" value={timeAgo(repo.last_commit_at)} sub={`Created ${fmtDate(repo.created_at)}`} />
        <Stat label="Size" value={size(repo.size_kb)} sub={repo.license ?? "No license"} />
      </Card>

      {!a ? (
        <Card><EmptyState icon={Sparkles} title="Not analysed yet" description="Run an analysis to get the description, health scores, findings and roadmap." action={<Button variant="primary" onClick={() => analyze.mutate(false)}>Analyse now</Button>} /></Card>
      ) : r?.empty ? (
        <Card><EmptyState title="Empty repository" description={r.note} /></Card>
      ) : (
        <>
          <Tabs value={tab} onChange={setTab} tabs={[
            { id: "overview", label: "Overview" }, { id: "findings", label: `Findings (${findingsQ.data?.length ?? "…"})` }, { id: "architecture", label: "Architecture" },
            { id: "quality", label: "Quality, security & config" }, { id: "docs", label: "Docs & testing" }, { id: "deps", label: "Dependencies" },
            { id: "readiness", label: "Production readiness" }, { id: "roadmap", label: "Roadmap" }, { id: "market", label: "Market value" }, { id: "history", label: "History" },
          ]} />

          {tab === "overview" && <ExecutiveSummary repo={repo} a={a} findings={findingsQ.data ?? []} />}
          {tab === "overview" && (
            <div className="grid gap-4 lg:grid-cols-[1.6fr_1fr] [&>*]:min-w-0">
              <div className="space-y-4">
                <Card>
                  <CardHeader title="About this project" description={r?.overview ? "Generated by Gemini from the repository contents" : undefined} />
                  <div className="px-4 pb-4 text-sm leading-relaxed space-y-3">
                    {r?.overview ? (
                      <>
                        <p>{r.overview.understanding.description_paragraph_1}</p>
                        <p>{r.overview.understanding.description_paragraph_2}</p>
                      </>
                    ) : <p className="text-subtle">{r?.ai.enabled ? "Project understanding failed for this analysis." : `AI description unavailable: ${r?.ai.reason}.`} GitHub description: {repo.description || "none"}.</p>}
                  </div>
                </Card>
                {r?.overview && (
                  <Card>
                    <CardHeader title="Project understanding" />
                    <dl className="px-4 pb-4 grid gap-3 sm:grid-cols-2 text-sm">
                      <div><dt className="text-sm text-muted">Purpose</dt><dd>{r.overview.understanding.purpose}</dd></div>
                      <div><dt className="text-sm text-muted">Target audience</dt><dd>{r.overview.understanding.target_audience}</dd></div>
                      <div><dt className="text-sm text-muted">Category</dt><dd>{r.overview.understanding.category}</dd></div>
                      <div><dt className="text-sm text-muted">Maturity</dt><dd>{label(r.overview.understanding.maturity)} — {r.overview.understanding.maturity_reason}</dd></div>
                      <div><dt className="text-sm text-muted">Technology stack</dt><dd className="flex flex-wrap gap-1 mt-0.5">{r.overview.understanding.tech_stack.map((t) => <Badge key={t}>{t}</Badge>)}</dd></div>
                      <div><dt className="text-sm text-muted mb-0.5">Main features</dt><dd><List items={r.overview.understanding.main_features} /></dd></div>
                    </dl>
                  </Card>
                )}
              </div>
              <div className="space-y-4">
                <Card>
                  <CardHeader title="Scores" description="Deterministic where measurable; AI judgement for code, architecture and performance" />
                  <div className="px-4 pb-3">{Object.entries(CATEGORY_LABELS).filter(([k]) => k in a.scores).map(([k, l]) => <ScoreBar key={k} label={l} value={a.scores[k]} />)}</div>
                </Card>
                <Card>
                  <CardHeader title="What was analysed" />
                  <dl className="px-4 pb-4 text-sm grid grid-cols-2 gap-y-1.5">
                    <dt className="text-muted">Mode</dt><dd>{label(a.mode)}</dd>
                    <dt className="text-muted">Commit</dt><dd className="font-mono text-sm">{a.head_sha?.slice(0, 10)}</dd>
                    <dt className="text-muted">Files read</dt><dd className="tabular">{num(a.files_analyzed)} of {num(facts.file_count)}</dd>
                    <dt className="text-muted">Source coverage</dt><dd className="tabular">{facts.coverage != null ? `${Math.round(facts.coverage * 100)}%` : "—"}</dd>
                    <dt className="text-muted">Sent to Gemini</dt><dd>{r?.ai.enabled ? `${num(r.ai.files_sent)} files${r.ai.source_code_sent ? " incl. source" : ""}` : "Nothing"}</dd>
                    <dt className="text-muted">Model · tokens</dt><dd>{a.model ?? "—"} · {num(a.tokens_used)}</dd>
                    <dt className="text-muted">Secrets redacted</dt><dd className="tabular">{num(facts.redactions ?? 0)}</dd>
                    <dt className="text-muted">Sensitive files skipped</dt><dd className="tabular">{num(facts.sensitive_files_skipped ?? 0)}</dd>
                    <dt className="text-muted">Finished</dt><dd>{fmtDateTime(a.finished_at)}</dd>
                  </dl>
                  {facts.tree_truncated && <div className="px-4 pb-4"><Notice tone="warning">The repository tree was too large for one request; some files were not considered.</Notice></div>}
                </Card>
              </div>
            </div>
          )}

          {tab === "overview" && <FindingsTotals repoId={repoId} />}
          {tab === "findings" && <Findings repo={repo} report={r} focusId={focusId} initialStatus={sp.get("status") || "open"} />}

          {tab === "architecture" && (
            r?.overview ? (
              <Card>
                <CardHeader title="Architecture" actions={<ScoreBadge value={r.overview.architecture.score} />} />
                <dl className="px-4 pb-4 grid gap-4 md:grid-cols-2 text-sm">
                  <div className="md:col-span-2"><dt className="text-sm text-muted">Summary</dt><dd>{r.overview.architecture.summary}</dd></div>
                  {(["folder_structure", "code_organization", "frontend", "backend", "api", "database", "reusability", "scalability"] as const).map((k) => (
                    <div key={k}><dt className="text-sm text-muted">{label(k)}</dt><dd>{r.overview!.architecture[k]}</dd></div>
                  ))}
                  <div><dt className="text-sm text-muted">Patterns</dt><dd className="flex flex-wrap gap-1 mt-0.5">{r.overview.architecture.patterns.length ? r.overview.architecture.patterns.map((p) => <Badge key={p}>{p}</Badge>) : "—"}</dd></div>
                  <div><dt className="text-sm text-muted">Top-level layout</dt><dd className="font-mono text-sm text-muted">{(facts.top_level ?? []).join("  ")}</dd></div>
                </dl>
              </Card>
            ) : <Card><EmptyState title="Architecture analysis unavailable" description={r?.ai.enabled ? "The AI step failed in this run." : r?.ai.reason} /></Card>
          )}

          {tab === "quality" && (
            <div className="space-y-4">
              <Section title="Code quality" s={r?.synthesis?.code_quality}>{catList("code_quality")}</Section>
              <Section title="Security" s={r?.synthesis?.security}>{catList("security")}</Section>
              <Section title="Configuration" s={r?.synthesis?.configuration}>{catList("configuration")}</Section>
              <Section title="Maintainability" s={r?.synthesis?.maintainability}>{catList("maintainability")}</Section>
              <Section title="Performance" s={r?.synthesis?.performance}>
                {catList("performance")}
                {facts.large_files?.length > 0 && <div className="text-sm"><div className="text-sm text-muted mb-1">Large files</div><ul className="font-mono text-sm space-y-0.5">{facts.large_files.map((l: any) => <li key={l.path}>{l.path} — {(l.size / 1e6).toFixed(1)} MB</li>)}</ul></div>}
              </Section>
            </div>
          )}

          {tab === "docs" && (
            <div className="grid gap-4 lg:grid-cols-2">
              <Section title="Documentation" s={r?.synthesis?.documentation}>
                <ul className="grid gap-1.5 sm:grid-cols-2">
                  <Check ok={!!docs.readme}>README</Check>
                  <Check ok={!!docs.license}>License</Check>
                  <Check ok={!!docs.contributing}>Contribution guidelines</Check>
                  <Check ok={!!docs.changelog}>Changelog</Check>
                  <Check ok={!!docs.env_example}>Environment variable template</Check>
                  <Check ok={!!(docs.api_spec || docs.docs_dir)}>API / docs folder</Check>
                  <Check ok={!!docs.architecture_doc}>Architecture documentation</Check>
                  <Check ok={!!docs.security_policy}>Security policy</Check>
                  <Check ok={!!(facts.deployment?.dockerfile?.length || facts.deployment?.platform?.length)}>Deployment configuration</Check>
                </ul>
                {r?.overview?.documentation_observations?.length ? <List items={r.overview.documentation_observations} /> : null}
              </Section>
              <Section title="Testing & CI" s={r?.synthesis?.testing}>
                <dl className="grid grid-cols-2 gap-y-1 text-sm">
                  <dt className="text-muted">Test files</dt><dd className="tabular">{num(testing.test_files)}</dd>
                  <dt className="text-muted">Test / source ratio</dt><dd className="tabular">{testing.test_ratio ?? "—"}</dd>
                  <dt className="text-muted">Integration tests</dt><dd className="tabular">{num(testing.integration)}</dd>
                  <dt className="text-muted">End-to-end tests</dt><dd className="tabular">{num(testing.e2e)}</dd>
                  <dt className="text-muted">CI workflows</dt><dd className="tabular">{num((facts.ci?.workflows?.length ?? 0) + (facts.ci?.other?.length ?? 0))}</dd>
                  <dt className="text-muted">Linter · type checking</dt><dd>{facts.has_linter ? "Yes" : "No"} · {facts.has_typecheck ? "Yes" : "No"}</dd>
                </dl>
                <p className="text-sm text-subtle">Coverage percentage requires running the test suite and is not measured. Build verification: CI configuration {facts.ci?.workflows?.length ? "present" : "missing"}.</p>
                {catList("testing")}
              </Section>
            </div>
          )}

          {(tab === "deps" || tab === "dependencies") && deps && (
            <div className="space-y-4">
              <Section title="Dependencies" s={r?.synthesis?.dependencies}>
                <div className="flex flex-wrap gap-2 text-sm">
                  <Badge>{num(deps.total)} declared</Badge>
                  {deps.ecosystems.map((e) => <Badge key={e} tone="outline">{e}</Badge>)}
                  {!deps.external_lookups && <Badge tone="warning">Registry & vulnerability lookups disabled or failed</Badge>}
                </div>
                <p className="text-sm text-subtle">Nothing is upgraded automatically. Versions come from lockfiles when available, otherwise from the declared minimum.</p>
              </Section>
              <Card>
                <CardHeader title={`Vulnerable (${deps.vulnerable.length})`} description="From OSV.dev" />
                {deps.vulnerable.length ? <ul className="divide-y border-t">{deps.vulnerable.map((v) => (
                  <li key={v.name + v.manifest} className="px-4 py-2.5 text-sm">
                    <div className="font-medium">{v.name} <span className="font-mono text-sm text-muted">{v.version}</span> <span className="text-sm text-subtle">· {v.manifest}</span></div>
                    <ul className="mt-1 space-y-1">{v.vulns.map((x) => <li key={x.id} className="flex flex-wrap items-center gap-2"><SeverityBadge severity={x.severity} /><ExtLink href={x.url} className="font-mono text-sm text-accent">{x.id}</ExtLink><span className="text-muted">{x.summary}</span>{x.fixed_in?.length ? <span className="text-sm text-subtle">fixed in {x.fixed_in.join(", ")}</span> : null}</li>)}</ul>
                  </li>
                ))}</ul> : <p className="px-4 pb-4 text-sm text-subtle">{deps.external_lookups ? "No known vulnerabilities." : "Not checked."}</p>}
              </Card>
              <Card>
                <CardHeader title={`Outdated (${deps.outdated.length})`} />
                {deps.outdated.length ? (
                  <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="text-left text-sm text-muted border-y"><th className="px-4 py-2 font-medium">Package</th><th className="px-4 py-2 font-medium">Current</th><th className="px-4 py-2 font-medium">Latest</th><th className="px-4 py-2 font-medium">Behind</th><th className="px-4 py-2 font-medium">Manifest</th></tr></thead>
                    <tbody>{deps.outdated.map((o) => <tr key={o.name + o.manifest} className="border-b last:border-0"><td className="px-4 py-1.5">{o.name}</td><td className="px-4 py-1.5 font-mono text-sm">{o.current}</td><td className="px-4 py-1.5 font-mono text-sm">{o.latest}</td><td className="px-4 py-1.5">{o.level === "major" ? <Badge tone="serious">Major</Badge> : <Badge>{label(o.level)}</Badge>}</td><td className="px-4 py-1.5 text-sm text-muted">{o.manifest}</td></tr>)}</tbody></table></div>
                ) : <p className="px-4 pb-4 text-sm text-subtle">{deps.external_lookups ? "All checked packages are current (npm and PyPI are checked)." : "Not checked."}</p>}
              </Card>
              <div className="grid gap-4 md:grid-cols-3">
                <Card><CardHeader title="Deprecated" /><div className="px-4 pb-4"><List items={deps.deprecated.map((d) => `${d.name}: ${d.reason}`)} /></div></Card>
                <Card><CardHeader title="Possibly unused" description={deps.unused_check_possible ? "Never referenced in reviewed source" : "Needs ≥80% source coverage"} /><div className="px-4 pb-4"><List items={deps.possibly_unused} empty={deps.unused_check_possible ? "None" : "Not determinable"} /></div></Card>
                <Card><CardHeader title="Version conflicts" /><div className="px-4 pb-4"><List items={deps.conflicts.map((c) => `${c.name}: ${c.specs.join(" vs ")}`)} /></div></Card>
              </div>
            </div>
          )}
          {(tab === "deps" || tab === "dependencies") && !deps && <Card><EmptyState title="No dependency data" /></Card>}

          {tab === "readiness" && (
            <Card>
              <CardHeader title="Production readiness" description={r?.synthesis?.production_readiness_summary} actions={<ScoreBadge value={a.production_readiness} />} />
              <ul className="divide-y border-t">
                {r?.readiness.map((i) => (
                  <li key={i.area} className="px-4 py-2.5 flex items-start gap-3 text-sm">
                    {i.status === "ready" ? <CheckCircle2 className="size-4 text-good mt-0.5" /> : i.status === "partial" ? <CircleDashed className="size-4 text-warning mt-0.5" /> : i.status === "missing" ? <CircleX className="size-4 text-critical mt-0.5" /> : <CircleDashed className="size-4 text-subtle mt-0.5" />}
                    <div className="flex-1"><div className="font-medium">{label(i.area)} <span className="text-sm font-normal text-muted">· {label(i.status)}</span></div><div className="text-muted">{i.note}</div></div>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          {tab === "roadmap" && <Roadmap items={r?.roadmap ?? []} />}
          {tab === "market" && <Market a={a} repo={repo} />}
          {tab === "history" && <History repoId={repoId} />}
        </>
      )}
    </div>
  );
}
