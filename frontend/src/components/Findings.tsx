import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2, ChevronDown, CircleSlash, ExternalLink, FileCode2, GitPullRequestArrow, Link2, ListChecks, RotateCcw, Search,
  ShieldCheck, ShieldQuestion, TriangleAlert, X, Wand2, Download,
} from "lucide-react";
import { api } from "@/lib/api";
import { useJob } from "@/lib/hooks";
import { CATEGORY_LABELS, FINDING_CATEGORIES, cn, fmtDate, label } from "@/lib/format";
import type { AnalysisReport, Finding, FindingSummary, FixSuggestion, IssueResult, Repo } from "@/lib/types";
import {
  Badge, Button, Card, CardHeader, Checkbox, Collapse, CopyButton, EmptyState, ErrorState, ExtLink, Input, List, Loading, Modal, Notice,
  ProgressBar, SEVERITY, Select, SeverityBadge, useToast,
} from "./ui";

const PRIORITY: Record<string, string> = {
  critical: "P0 · fix immediately",
  high: "P1 · fix this sprint",
  medium: "P2 · plan soon",
  low: "P3 · when convenient",
};

const hasIssueOf = (f: Finding) => !!f.issue_url && (f.issue_status === "created" || f.issue_status === "linked_existing" || !f.issue_status);
/** Open findings with no GitHub issue yet, in a repository that can receive issues. */
export const canRaise = (f: Finding, repo: Repo) => f.status === "open" && !hasIssueOf(f) && !!repo.can_push && !repo.archived;

export function IssueStatusBadge({ f }: { f: Finding }) {
  if (f.issue_status === "created" && f.issue_url)
    return <Badge tone="accent"><GitPullRequestArrow className="size-3.5" /> Issue #{f.issue_number ?? f.issue_url.split("/").pop()}</Badge>;
  if (f.issue_status === "linked_existing") return <Badge tone="accent"><Link2 className="size-3.5" /> Existing issue linked</Badge>;
  if (f.issue_status === "failed") return <Badge tone="critical"><TriangleAlert className="size-3.5" /> Issue creation failed</Badge>;
  if (f.issue_status === "unverified") return <Badge tone="warning"><ShieldQuestion className="size-3.5" /> Needs re-analysis</Badge>;
  if (f.issue_url) return <Badge tone="accent"><GitPullRequestArrow className="size-3.5" /> Issue linked</Badge>;
  return <Badge tone="outline">Recommendation · no issue</Badge>;
}

function Field({ title, children, className }: { title: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={className}>
      <div className="text-sm font-bold uppercase tracking-wider text-subtle mb-1">{title}</div>
      <div className="text-[15px] leading-relaxed">{children}</div>
    </div>
  );
}

function SuggestFixButton({ f }: { f: Finding }) {
  const [open, setOpen] = useState(false);
  const stored = useQuery({ queryKey: ["fix", f.id], queryFn: () => api.get<{ fix: FixSuggestion | null }>(`/findings/${f.id}/fix`), enabled: open });
  const make = useMutation({ mutationFn: () => api.post<FixSuggestion>(`/findings/${f.id}/fix`), onSuccess: () => stored.refetch() });
  const fix = make.data ?? stored.data?.fix ?? null;
  const download = () => {
    const url = URL.createObjectURL(new Blob([fix!.diff], { type: "text/x-diff" }));
    const a = document.createElement("a");
    a.href = url; a.download = `fix-${f.id}.patch`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}><Wand2 className="size-4" /> Suggest fix</Button>
      <Modal open={open} onClose={() => setOpen(false)} size="lg" title={<>Suggested fix · <span className="font-normal">{f.file}</span></>}
        footer={<>
          <Button onClick={() => setOpen(false)}>Close</Button>
          {fix?.diff && <CopyButton text={fix.diff} label="Copy patch" showLabel />}
          {fix?.diff && <Button variant="secondary" onClick={download}><Download className="size-4" /> Download .patch</Button>}
          <Button variant="primary" loading={make.isPending} onClick={() => make.mutate()}><Wand2 className="size-4" /> {fix ? "Generate again" : "Generate patch"}</Button>
        </>}>
        <div className="space-y-4 text-[15px]">
          <Notice>Gemini reads {f.file} from the default branch and proposes the smallest change. The patch is only shown here: nothing is committed or pushed. Review it before applying.</Notice>
          {make.error && <ErrorState error={make.error} />}
          {stored.isLoading && <Loading />}
          {make.isPending && <Loading label="Reading the file and writing a patch…" />}
          {fix && !make.isPending && (
            <>
              <p>{fix.explanation}</p>
              {fix.problems.length > 0 && <Notice tone="warning">{fix.problems.join(" ")}</Notice>}
              {fix.diff
                ? <pre className="max-h-96 overflow-auto rounded-lg border bg-surface-2 p-3 text-[13px] leading-snug">{fix.diff.split("\n").map((ln, i) => (
                    <div key={i} className={cn(ln.startsWith("+") && !ln.startsWith("+++") && "font-bold bg-accent-soft", ln.startsWith("-") && !ln.startsWith("---") && "line-through opacity-70")}>{ln || " "}</div>))}</pre>
                : <Notice tone="warning">No change could be applied automatically. Follow the notes below or the finding's solution.</Notice>}
              {fix.notes.length > 0 && <div><div className="text-sm font-bold uppercase tracking-wider text-subtle">Also do</div><List items={fix.notes} /></div>}
              {fix.diff && <div className="text-sm text-muted">{fix.apply_hint} · {Math.round(fix.confidence * 100)}% confidence</div>}
            </>
          )}
        </div>
      </Modal>
    </>
  );
}

export function FindingCard({ f, repo, defaultOpen = false, highlight = false, selectable = false, checked = false, onCheck }: {
  f: Finding; repo: Repo; defaultOpen?: boolean; highlight?: boolean; selectable?: boolean; checked?: boolean; onCheck?: (v: boolean) => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const [open, setOpen] = useState(defaultOpen);
  const [confirm, setConfirm] = useState(false);
  const [ack, setAck] = useState(false);
  useEffect(() => { if (defaultOpen) setOpen(true); }, [defaultOpen]);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["findings", repo.id] });
    qc.invalidateQueries({ queryKey: ["findings-summary", repo.id] });
    qc.invalidateQueries({ queryKey: ["notifications"] });
    qc.invalidateQueries({ queryKey: ["status"] });
  };
  const create = useMutation({
    mutationFn: (allow_unverified: boolean) => api.post<IssueResult>(`/repos/findings/${f.id}/issue`, { allow_unverified }),
    onSuccess: (r) => {
      refresh();
      setConfirm(false);
      if (r.status === "created") toast({ tone: "good", title: `Issue #${r.number} created in ${repo.full_name}`, description: f.title, action: r.url ? { label: "Open on GitHub", href: r.url } : undefined });
      else if (r.status === "duplicate") toast({ title: "A matching issue already exists", description: r.reason, action: r.url ? { label: "Open existing issue", href: r.url } : undefined });
      else if (r.status === "skipped" && r.needs_confirmation) setConfirm(true);
      else toast({ tone: "danger", title: r.status === "failed" ? "GitHub rejected the issue" : "Issue not created", description: r.reason });
    },
    onError: (e) => {
      const help = (e as { help?: { title: string; explanation: string } }).help;
      toast({ tone: "danger", title: help ? help.title : "Issue creation failed", description: help ? `${help.explanation} ${(e as Error).message}` : (e as Error).message });
    },
  });
  const dismiss = useMutation({ mutationFn: () => api.post(`/repos/findings/${f.id}/dismiss`), onSuccess: refresh });
  const reopen = useMutation({ mutationFn: () => api.post(`/repos/findings/${f.id}/reopen`), onSuccess: refresh });

  const fileUrl = f.file && repo.head_sha ? `${repo.html_url}/blob/${repo.head_sha}/${f.file}${f.line ? `#L${f.line}` : ""}` : null;
  const hasIssue = hasIssueOf(f);
  const canCreate = f.status === "open" && !hasIssue;
  const blocked = !repo.can_push ? "Your token has no write access to this repository" : repo.archived ? "Archived repositories cannot receive issues" : "";
  const createLabel = f.issue_status === "failed" ? "Retry issue creation" : "Create GitHub issue";

  return (
    <li id={`finding-${f.id}`} className={cn("transition-colors", highlight && "bg-accent-soft/70", checked && "bg-accent-soft/45")}>
      <div className="flex items-stretch">
      {selectable && (
        <div className="pl-5 pt-[1.15rem] shrink-0">
          {canRaise(f, repo)
            ? <Checkbox checked={checked} onChange={(v) => onCheck?.(v)} label={<span className="sr-only">Select {f.title}</span>} />
            : <span className="block size-[18px] rounded border border-dashed opacity-60" title={hasIssue ? "Already has a GitHub issue" : "Not open or repository cannot receive issues"} />}
        </div>
      )}
      <button className="flex-1 min-w-0 text-left px-5 py-4 cursor-pointer hover:bg-surface-2/60 transition-colors" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <div className="flex items-start gap-3">
          <div className="flex-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <SeverityBadge severity={f.severity} />
              <span className="text-base font-bold">{f.title}</span>
            </div>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm text-muted">
              <span>{CATEGORY_LABELS[f.category] ?? label(f.category)}</span>
              {f.file && <span className="inline-flex items-center gap-1"><FileCode2 className="size-3.5" />{f.file}{f.line ? `:${f.line}` : ""}</span>}
              {f.source === "github"
                ? <span className="inline-flex items-center gap-1"><ShieldCheck className="size-3.5" /> GitHub {label(f.alert_kind ?? "security")} alert</span>
                : f.verified
                ? <span className="inline-flex items-center gap-1"><ShieldCheck className="size-3.5" /> Verified evidence</span>
                : <span className="inline-flex items-center gap-1"><ShieldQuestion className="size-3.5" /> Unverified</span>}
              <IssueStatusBadge f={f} />
              {f.status !== "open" && <Badge>{label(f.status)}</Badge>}
            </div>
          </div>
          <ChevronDown className={cn("size-5 text-muted shrink-0 mt-1 transition-transform duration-300", open && "rotate-180")} />
        </div>
      </button>
      </div>
      <Collapse open={open}>
        <div className="px-5 pb-5 pt-1 grid gap-5 lg:grid-cols-2 border-t border-dashed">
          <Field title="Technical explanation" className="pt-4">{f.problem}</Field>
          <Field title="Potential impact" className="lg:pt-4">{f.why || "Not stated."}</Field>
          <Field title="Evidence" className="lg:col-span-2">
            {f.evidence ? (
              f.source === "ai"
                ? <pre className="rounded-lg border bg-surface-2 px-4 py-3 text-[15px] font-semibold whitespace-pre-wrap break-words">{f.evidence}</pre>
                : <p>{f.evidence}</p>
            ) : <p className="text-subtle">{f.source === "static" ? "Detected from repository structure and metadata." : "No evidence was recorded for this finding (analysed before evidence was stored). Re-run the analysis to capture it."}</p>}
            <p className="mt-1.5 text-sm text-muted">
              {f.source === "github" ? <>Confirmed by GitHub.{f.external_url && <> <ExtLink href={f.external_url} className="font-semibold underline">Open the alert on GitHub</ExtLink></>}</> : f.verified
                ? (f.source === "static" ? "Deterministic check — verified against the repository at the analysed commit." : "The quoted code was located in the file at the analysed commit.")
                : "The quoted evidence could not be located in the file, so confidence is capped and it is never filed automatically."}
              {fileUrl && <> · <ExtLink href={fileUrl} className="font-semibold underline">View {f.file}{f.line ? ` line ${f.line}` : ""} on GitHub</ExtLink></>}
            </p>
          </Field>
          <Field title="Recommended solution">{f.solution || "Not stated."}</Field>
          <div className="grid grid-cols-2 gap-4 content-start">
            <Field title="Priority">{PRIORITY[f.severity]}</Field>
            <Field title="Severity"><SeverityBadge severity={f.severity} /></Field>
            <Field title="Expected benefit">{f.benefit || "—"}</Field>
            <Field title="Effort">{label(f.complexity)}</Field>
            <Field title="Detected">{f.source === "github" ? "GitHub security alert" : f.source === "static" ? "Static analysis" : `Gemini review · ${Math.round(f.confidence * 100)}% confidence`}</Field>
            <Field title="First seen · last seen">{fmtDate(f.first_seen)} · {fmtDate(f.last_seen)}</Field>
          </div>

          <div className="lg:col-span-2 rounded-xl border bg-surface-2/50 p-4">
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex-1 min-w-56">
                <div className="text-sm font-bold uppercase tracking-wider text-subtle">GitHub issue</div>
                <div className="mt-1 text-[15px]">
                  {f.issue_status === "created" && f.issue_url && <>Created: <ExtLink href={f.issue_url} className="font-bold underline">{f.issue_url.replace("https://github.com/", "")}</ExtLink></>}
                  {f.issue_status === "linked_existing" && f.issue_url && <>An existing issue already covers this finding: <ExtLink href={f.issue_url} className="font-bold underline">{f.issue_url.replace("https://github.com/", "")}</ExtLink></>}
                  {!f.issue_status && f.issue_url && <>Linked: <ExtLink href={f.issue_url} className="font-bold underline">{f.issue_url.replace("https://github.com/", "")}</ExtLink></>}
                  {f.issue_status === "failed" && <span>Last attempt failed: {f.issue_error}</span>}
                  {f.issue_status === "unverified" && <span>{f.issue_error}</span>}
                  {!f.issue_status && !f.issue_url && <span className="text-muted">No issue yet. Creating one verifies the finding against the latest commit, checks existing issues for duplicates, then opens a detailed issue with labels <b>ai-audit</b>, <b>priority: {f.severity}</b> and <b>area: {(CATEGORY_LABELS[f.category] ?? f.category).toLowerCase()}</b>.</span>}
                </div>
              </div>
              <div className="flex flex-wrap gap-2">
                {f.issue_url && <Button variant="secondary" onClick={() => window.open(f.issue_url!, "_blank", "noopener")}><ExternalLink className="size-4" /> Open issue</Button>}
                {canCreate && (
                  <Button variant="primary" onClick={() => create.mutate(false)} loading={create.isPending} disabled={!!blocked} title={blocked}>
                    {f.issue_status === "failed" ? <RotateCcw className="size-4" /> : <GitPullRequestArrow className="size-4" />}
                    {create.isPending ? "Verifying & checking duplicates…" : createLabel}
                  </Button>
                )}
                {f.status === "open" && f.file && f.source !== "github" && <SuggestFixButton f={f} />}
                {f.status === "open" && !hasIssue && <Button variant="ghost" onClick={() => dismiss.mutate()} loading={dismiss.isPending}><CircleSlash className="size-4" /> Dismiss</Button>}
                {f.status === "dismissed" && <Button variant="secondary" onClick={() => reopen.mutate()} loading={reopen.isPending}><RotateCcw className="size-4" /> Reopen</Button>}
              </div>
            </div>
            {blocked && canCreate && <p className="mt-2 text-sm text-muted">{blocked}.</p>}
          </div>
        </div>
      </Collapse>

      <Modal open={confirm} onClose={() => { setConfirm(false); setAck(false); }} title="Create an issue for an unverified finding?"
        footer={<>
          <Button onClick={() => { setConfirm(false); setAck(false); }}>Cancel</Button>
          <Button variant="primary" disabled={!ack} loading={create.isPending} onClick={() => create.mutate(true)}>Create issue anyway</Button>
        </>}>
        <div className="space-y-3 text-[15px]">
          <Notice tone="warning">The evidence Gemini quoted for <b>{f.title}</b> could not be found in {f.file ?? "the repository"}. The problem may be real, misquoted, or not present at all.</Notice>
          <p>The issue will be clearly marked <b>“Not independently verified”</b>. Duplicate checks still run before anything is created.</p>
          <Checkbox checked={ack} onChange={setAck} label="I reviewed this finding and believe it is a genuine problem." />
        </div>
      </Modal>
    </li>
  );
}

type BulkResult = {
  selected: number; created: number; duplicate: number; skipped: number; failed: number;
  results: { finding_id: number; title: string | null; severity: string | null; status: string; reason?: string | null; url?: string | null; number?: number | null; needs_confirmation?: boolean }[];
};

function BulkIssues({ repo, rows, selected, setSelected, selecting, setSelecting }: {
  repo: Repo; rows: Finding[]; selected: Set<number>; setSelected: (s: Set<number>) => void; selecting: boolean; setSelecting: (v: boolean) => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const [confirm, setConfirm] = useState(false);
  const [includeUnverified, setIncludeUnverified] = useState(false);
  const [ack, setAck] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob(jobId, [["findings", String(repo.id)], ["findings-summary", String(repo.id)], ["notifications"]]);
  const eligible = rows.filter((f) => canRaise(f, repo));
  const picked = eligible.filter((f) => selected.has(f.id));
  const unverified = picked.filter((f) => !f.verified);
  const bySev = (["critical", "high", "medium", "low"] as const).map((s) => [s, picked.filter((f) => f.severity === s).length] as const).filter(([, n]) => n);
  const result = job?.status === "completed" ? (job.result as BulkResult | undefined) : undefined;
  const running = job?.status === "running";
  const blocked = !repo.can_push ? "Your token has no write access to this repository." : repo.archived ? "Archived repositories cannot receive issues." : "";

  useEffect(() => {
    if (!job || job.status === "running") return;
    qc.invalidateQueries({ queryKey: ["findings", repo.id] });
    qc.invalidateQueries({ queryKey: ["findings-summary", repo.id] });
    if (job.status === "completed" && result) {
      setSelected(new Set());
      toast({ tone: result.failed ? "danger" : "good", title: `${result.created} issue${result.created === 1 ? "" : "s"} created in ${repo.full_name}`,
        description: `${result.duplicate} linked to existing · ${result.skipped} skipped · ${result.failed} failed` });
    } else if (job.status === "failed") toast({ tone: "danger", title: "Bulk issue creation failed", description: job.error ?? undefined });
  }, [job?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = useMutation({
    mutationFn: () => api.post<{ job_id: string }>(`/repos/${repo.id}/findings/issues`, {
      finding_ids: (includeUnverified ? picked : picked.filter((f) => f.verified)).map((f) => f.id), allow_unverified: includeUnverified,
    }),
    onSuccess: (r) => { setJobId(r.job_id); setConfirm(false); setAck(false); },
    onError: (e) => {
      const help = (e as { help?: { title: string; explanation: string } }).help;
      toast({ tone: "danger", title: help ? help.title : "Could not start bulk issue creation", description: help ? `${help.explanation} ${(e as Error).message}` : (e as Error).message });
    },
  });
  const toFile = includeUnverified ? picked.length : picked.length - unverified.length;
  const pickWhere = (pred: (f: Finding) => boolean) => setSelected(new Set(eligible.filter(pred).slice(0, 50).map((f) => f.id)));

  if (!eligible.length && !jobId) return null;
  return (
    <Card className="p-4 anim-rise">
      <div className="flex flex-wrap items-center gap-3">
        <span className="grid place-items-center size-9 rounded-lg bg-accent-soft text-accent shrink-0"><ListChecks className="size-[18px]" /></span>
        <div className="flex-1 min-w-56">
          <div className="font-bold text-[15.5px]">Raise issues for earlier findings</div>
          <div className="text-sm text-muted">
            {eligible.length} open finding{eligible.length === 1 ? "" : "s"} in {repo.full_name} {eligible.length === 1 ? "has" : "have"} no GitHub issue yet.
            {selecting ? ` ${picked.length} selected (max 50 per run).` : " Select the ones to file together."}
          </div>
        </div>
        {!selecting
          ? <Button variant="secondary" onClick={() => setSelecting(true)} disabled={!!blocked || running} title={blocked}><ListChecks className="size-4" /> Select findings</Button>
          : (
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="soft" onClick={() => pickWhere(() => true)}>All eligible ({Math.min(eligible.length, 50)})</Button>
              <Button size="sm" variant="soft" onClick={() => pickWhere((f) => f.severity === "critical" || f.severity === "high")}>Critical & high</Button>
              <Button size="sm" variant="soft" onClick={() => pickWhere((f) => !!f.verified)}>Verified only</Button>
              <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())} disabled={!picked.length}>Clear</Button>
              <Button size="sm" variant="primary" disabled={!picked.length || running} onClick={() => setConfirm(true)}>
                <GitPullRequestArrow className="size-4" /> Create {picked.length || ""} issue{picked.length === 1 ? "" : "s"}
              </Button>
              <Button size="icon" variant="ghost" aria-label="Stop selecting" title="Stop selecting" onClick={() => { setSelecting(false); setSelected(new Set()); }}><X className="size-4" /></Button>
            </div>
          )}
      </div>
      {blocked && <p className="mt-2 text-sm text-muted">{blocked}</p>}

      {job && (
        <div className="mt-4 rounded-lg border bg-surface-2/50 p-3" role="status">
          <div className="flex items-center gap-2 text-[15px]">
            <span className="font-semibold">{job.label}</span>
            <span className="ml-auto text-sm text-muted tabular">{running ? `${job.done ?? 0}/${job.total ?? 0}` : job.status === "completed" ? "Done" : "Failed"}</span>
          </div>
          {running && <ProgressBar value={job.total ? job.progress : null} label={job.label} className="mt-2" />}
          {job.message && running && <div className="mt-1.5 text-sm text-muted">{job.message}</div>}
          {job.status === "failed" && <div className="mt-1.5 text-sm">{job.error}</div>}
          {result && (
            <ul className="mt-2 divide-y text-[15px] max-h-72 overflow-auto">
              {result.results.map((r) => (
                <li key={r.finding_id} className="py-2 flex flex-wrap items-center gap-x-3 gap-y-1">
                  {r.severity && <SeverityBadge severity={r.severity as any} />}
                  <span className="font-semibold flex-1 min-w-40">{r.title ?? `Finding ${r.finding_id}`}</span>
                  <span className="text-sm">
                    {r.status === "created" && <>Created {r.url && <ExtLink href={r.url} className="font-bold underline">#{r.number}</ExtLink>}</>}
                    {r.status === "duplicate" && <>Existing issue linked {r.url && <ExtLink href={r.url} className="font-bold underline">open</ExtLink>}</>}
                    {(r.status === "skipped" || r.status === "failed") && <span className="text-muted">{r.status === "failed" ? "Failed: " : "Skipped: "}{r.reason}</span>}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {!running && <div className="mt-2"><Button size="sm" variant="ghost" onClick={() => setJobId(null)}>Dismiss</Button></div>}
        </div>
      )}

      <Modal open={confirm} onClose={() => { setConfirm(false); setAck(false); }} title={`Create ${toFile} GitHub issue${toFile === 1 ? "" : "s"} in ${repo.full_name}?`}
        footer={<>
          <Button onClick={() => { setConfirm(false); setAck(false); }}>Cancel</Button>
          <Button variant="primary" loading={start.isPending} disabled={!toFile || (includeUnverified && unverified.length > 0 && !ack)} onClick={() => start.mutate()}>
            Create {toFile} issue{toFile === 1 ? "" : "s"}
          </Button>
        </>}>
        <div className="space-y-3 text-[15px]">
          <div className="flex flex-wrap gap-2">{bySev.map(([s, n]) => <span key={s} className="inline-flex items-center gap-1.5"><SeverityBadge severity={s} /> <b className="tabular">{n}</b></span>)}</div>
          <p>Each finding is handled one at a time, exactly like a single manual issue. Each one is re-checked against the latest commit and checked for duplicates first; a matching existing issue is linked instead of opening a new one. Progress shows here and in the sidebar, and every result is written to the activity log.</p>
          {unverified.length > 0 && (
            <div className="rounded-lg border p-3 space-y-2">
              <Checkbox checked={includeUnverified} onChange={(v) => { setIncludeUnverified(v); setAck(false); }}
                label={<>Also file the <b>{unverified.length}</b> unverified finding{unverified.length === 1 ? "" : "s"}</>} />
              <p className="text-sm text-muted">{includeUnverified
                ? "These issues are marked “Not independently verified”."
                : "Left unchecked, unverified findings are skipped because their quoted evidence was not found in the code."}</p>
              {includeUnverified && <Checkbox checked={ack} onChange={setAck} label="I reviewed these findings and believe they are genuine problems." />}
            </div>
          )}
        </div>
      </Modal>
    </Card>
  );
}

export function FindingsTotals({ repoId }: { repoId: number }) {
  const { data } = useQuery({ queryKey: ["findings-summary", repoId], queryFn: () => api.get<FindingSummary>(`/repos/${repoId}/findings/summary`) });
  if (!data) return null;
  const items: [string, number, string?][] = [
    ["Total open findings", data.total],
    ["Critical", data.critical, "critical"],
    ["High priority", data.high, "high"],
    ["Medium priority", data.medium, "medium"],
    ["Low priority", data.low, "low"],
    ["Issues created automatically", data.issues_auto],
    ["Issues created by you", data.issues_manual + data.linked_existing],
    ["Remaining recommendations", data.recommendations],
  ];
  return (
    <Card>
      <CardHeader icon={CheckCircle2} title="Analysis totals" description={`${data.resolved} finding${data.resolved === 1 ? "" : "s"} resolved since first analysis · ${data.dismissed} dismissed${data.failed ? ` · ${data.failed} issue creation failure${data.failed === 1 ? "" : "s"} to retry` : ""}`} />
      <dl className="grid grid-cols-2 sm:grid-cols-4 border-t">
        {items.map(([l, v, sev]) => {
          const S = sev ? SEVERITY[sev as keyof typeof SEVERITY] : null;
          return (
            <div key={l} className="px-5 py-4 border-b sm:[&:nth-child(n+5)]:border-b-0 odd:border-r sm:border-r sm:[&:nth-child(4n)]:border-r-0">
              <dt className="text-sm text-muted flex items-center gap-1.5">{S && <S.Icon className="size-4" />}{l}</dt>
              <dd className="text-3xl font-bold tabular mt-0.5">{v}</dd>
            </div>
          );
        })}
      </dl>
    </Card>
  );
}

export function Findings({ repo, report, focusId, initialStatus = "open" }: { repo: Repo; report?: AnalysisReport | null; focusId?: number | null; initialStatus?: string }) {
  const [status, setStatus] = useState(initialStatus);
  const [cat, setCat] = useState("");
  const [sev, setSev] = useState("");
  const [q, setQ] = useState("");
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const toggle = (id: number, v: boolean) => setSelected((prev) => {
    const n = new Set(prev);
    if (v && n.size < 50) n.add(id); else n.delete(id);
    return n;
  });
  const { data, isLoading, error } = useQuery({ queryKey: ["findings", repo.id, status], queryFn: () => api.get<Finding[]>(`/repos/${repo.id}/findings?status=${status}`) });

  useEffect(() => {
    if (!focusId || !data?.some((f) => f.id === focusId)) return;
    const t = setTimeout(() => document.getElementById(`finding-${focusId}`)?.scrollIntoView({ behavior: "smooth", block: "center" }), 250);
    return () => clearTimeout(t);
  }, [focusId, data]);
  // A finding opened from a notification may not be open any more: show all statuses then.
  useEffect(() => {
    if (focusId && data && status !== "all" && !data.some((f) => f.id === focusId)) setStatus("all");
  }, [focusId, data, status]);

  const rows = useMemo(() => (data ?? []).filter((f) =>
    (!cat || f.category === cat) && (!sev || f.severity === sev) &&
    (!q || `${f.title} ${f.problem} ${f.file ?? ""}`.toLowerCase().includes(q.toLowerCase()))), [data, cat, sev, q]);
  const sevCount = (s: string) => (data ?? []).filter((f) => f.severity === s).length;
  const cats = [...FINDING_CATEGORIES, ...new Set((data ?? []).map((f) => f.category).filter((c) => !(FINDING_CATEGORIES as readonly string[]).includes(c)))];
  const synth = (report?.synthesis ?? {}) as Record<string, any>;

  return (
    <div className="space-y-5">
      <Card className="p-4 space-y-3">
        <div className="flex flex-wrap gap-2">
          <div className="relative flex-1 min-w-56">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-4 text-subtle pointer-events-none" />
            <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search findings by title, explanation or file…" className="pl-9" aria-label="Search findings" />
          </div>
          <Select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status"><option value="open">Open</option><option value="resolved">Resolved</option><option value="dismissed">Dismissed</option><option value="all">All statuses</option></Select>
          <Select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Category"><option value="">All categories</option>{cats.map((c) => <option key={c} value={c}>{CATEGORY_LABELS[c] ?? label(c)}</option>)}</Select>
        </div>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Severity filter">
          {(["critical", "high", "medium", "low"] as const).map((s) => {
            const S = SEVERITY[s];
            return (
              <button key={s} onClick={() => setSev(sev === s ? "" : s)} aria-pressed={sev === s}
                className={cn("inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-sm transition-colors cursor-pointer",
                  sev === s ? "bg-accent text-accent-fg border-accent font-bold" : "hover:bg-surface-2 hover:border-border-strong")}>
                <S.Icon className="size-4" /> {S.text} <span className="tabular opacity-80">{sevCount(s)}</span>
              </button>
            );
          })}
        </div>
      </Card>

      {data && <BulkIssues repo={repo} rows={rows} selected={selected} setSelected={setSelected} selecting={selecting} setSelecting={setSelecting} />}

      {isLoading && <Card className="p-5"><Loading /></Card>}
      {error && <ErrorState error={error} />}
      {data && rows.length === 0 && <Card><EmptyState icon={CheckCircle2} title="No findings" description={data.length ? "Nothing matches these filters." : status === "open" ? "No open problems were found in the latest analysis." : "Nothing here."} /></Card>}

      {cats.map((c) => {
        const items = rows.filter((f) => f.category === c);
        if (!items.length) return null;
        const s = synth[c];
        return (
          <Card key={c} className="overflow-hidden anim-rise">
            <CardHeader title={<>{CATEGORY_LABELS[c] ?? label(c)} <span className="text-base font-normal text-muted">· {items.length} finding{items.length === 1 ? "" : "s"}</span></>}
              description={s?.summary} />
            <ul className="divide-y border-t">
              {items.map((f) => <FindingCard key={f.id} f={f} repo={repo} defaultOpen={f.id === focusId} highlight={f.id === focusId}
                selectable={selecting} checked={selected.has(f.id)} onCheck={(v) => toggle(f.id, v)} />)}
            </ul>
          </Card>
        );
      })}

      <FindingsTotals repoId={repo.id} />
    </div>
  );
}
