import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bell, Bot, CheckCircle2, Database, ExternalLink, GitPullRequestArrow, Link2, KeyRound, RefreshCw, ShieldCheck, Sparkles, Trash2, X,
} from "lucide-react";
import { api, qs } from "@/lib/api";
import { useStatus } from "@/lib/hooks";
import { CATEGORY_LABELS, FINDING_CATEGORIES, cn, fmtDateTime, label, num, timeAgo } from "@/lib/format";
import type { AiIssue, AuditEntry } from "@/lib/types";
import {
  Badge, Button, Card, CardHeader, Checkbox, EmptyState, ErrorState, Input, Loading, Modal, Notice, PageHeader, Pagination,
  SEVERITY, Select, SeverityBadge, Tabs, Toggle, useToast,
} from "@/components/ui";
import { Bars } from "@/components/charts";

type Settings = Record<string, Record<string, any>>;

function useSection(all: Settings | undefined, section: string) {
  const qc = useQueryClient();
  const toast = useToast();
  const [v, setV] = useState<Record<string, any>>({});
  useEffect(() => { if (all) setV(all[section]); }, [all, section]);
  const save = useMutation({
    mutationFn: () => api.put(`/settings/${section}`, v),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["settings"] }); qc.invalidateQueries({ queryKey: ["status"] }); toast({ tone: "good", title: "Settings saved", description: `${label(section)} settings were updated and recorded in the activity log.` }); },
  });
  const dirty = all ? JSON.stringify(all[section]) !== JSON.stringify(v) : false;
  return { v, set: (k: string, val: any) => setV((s) => ({ ...s, [k]: val })), save, dirty, reset: () => all && setV(all[section]) };
}

function SaveBar({ s }: { s: ReturnType<typeof useSection> }) {
  return (
    <div className={cn("flex flex-wrap items-center gap-3 px-5 py-3.5 border-t transition-colors", s.dirty && "bg-accent-soft/60")}>
      <Button variant="primary" onClick={() => s.save.mutate()} loading={s.save.isPending} disabled={!s.dirty}>Save changes</Button>
      {s.dirty && <Button variant="ghost" onClick={s.reset}>Discard</Button>}
      {s.dirty && <span className="text-sm text-muted">Unsaved changes</span>}
      {s.save.isSuccess && !s.dirty && <span className="text-sm inline-flex items-center gap-1"><CheckCircle2 className="size-4" /> Saved</span>}
      {s.save.isError && <span className="text-sm text-critical">{(s.save.error as Error).message}</span>}
    </div>
  );
}

function Field({ label: l, hint, children }: { label: string; hint?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="grid gap-1.5 py-3.5 sm:grid-cols-[15rem_1fr] [&>*]:min-w-0 sm:items-start">
      <span><span className="block text-[15px] font-semibold">{l}</span>{hint && <span className="block text-sm text-muted">{hint}</span>}</span>
      <span className="min-w-0">{children}</span>
    </div>
  );
}

function ListEditor({ values, onChange, placeholder, options, emptyText }: { values: string[]; onChange: (v: string[]) => void; placeholder: string; options?: string[]; emptyText: string }) {
  const [draft, setDraft] = useState("");
  const add = () => {
    const x = draft.trim();
    if (x && !values.includes(x)) onChange([...values, x]);
    setDraft("");
  };
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-1.5 min-h-7">
        {values.length === 0 && <span className="text-sm text-subtle">{emptyText}</span>}
        {values.map((r) => (
          <span key={r} className="inline-flex items-center gap-1 rounded-md border border-border-strong/60 bg-surface-2 pl-2 pr-1 py-0.5 text-sm font-semibold anim-pop-in">
            {r}
            <button className="grid place-items-center size-5 rounded hover:bg-sand/60 cursor-pointer" onClick={() => onChange(values.filter((x) => x !== r))} aria-label={`Remove ${r}`}><X className="size-3.5" /></button>
          </span>
        ))}
      </div>
      <div className="flex gap-2">
        {options ? (
          <Select value={draft} onChange={(e) => setDraft(e.target.value)} className="w-full" aria-label={placeholder}>
            <option value="">{placeholder}</option>
            {options.filter((o) => !values.includes(o)).map((o) => <option key={o} value={o}>{o}</option>)}
          </Select>
        ) : (
          <Input value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} placeholder={placeholder} aria-label={placeholder} />
        )}
        <Button disabled={!draft.trim()} onClick={add}>Add</Button>
      </div>
    </div>
  );
}

// --- Credentials --------------------------------------------------------------------------
function CredentialForm({ name, title, placeholder, help }: { name: "github_token" | "gemini_api_key"; title: string; placeholder: string; help: React.ReactNode }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [value, setValue] = useState("");
  const [confirmRemove, setConfirmRemove] = useState(false);
  const creds = useQuery({ queryKey: ["credentials"], queryFn: () => api.get<Record<string, { configured: boolean; source: string | null; masked: string | null }>>("/credentials") });
  const save = useMutation({
    mutationFn: () => api.put<any>(`/credentials/${name}`, { value }),
    onSuccess: (r) => { setValue(""); qc.invalidateQueries(); toast({ tone: "good", title: `${title} saved`, description: r.login ? `Connected as ${r.login}. Stored in the OS credential store.` : "Stored in the OS credential store." }); },
  });
  const remove = useMutation({ mutationFn: () => api.del(`/credentials/${name}`), onSuccess: () => { setConfirmRemove(false); qc.invalidateQueries(); toast({ title: `${title} removed` }); } });
  const c = creds.data?.[name];
  return (
    <div className="py-4">
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <KeyRound className="size-4 text-muted" />
        <span className="text-[15px] font-semibold">{title}</span>
        {c?.configured ? <Badge tone="good">Configured · {c.masked}</Badge> : <Badge tone="critical">Not configured</Badge>}
        {c?.source && <Badge tone="outline">{c.source === "environment" ? "from environment / backend/.env" : c.source === "file" ? "local credentials file (owner-only)" : "OS credential store"}</Badge>}
        {(c?.source === "keyring" || c?.source === "file") && <Button size="sm" variant="danger" className="ml-auto" onClick={() => setConfirmRemove(true)}>Remove</Button>}
      </div>
      {c?.source !== "environment" ? (
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (value.trim()) save.mutate(); }}>
          <Input type="password" autoComplete="off" spellCheck={false} value={value} onChange={(e) => setValue(e.target.value)} placeholder={c?.configured ? "Paste a new value to replace…" : placeholder} aria-label={title} />
          <Button type="submit" variant="primary" loading={save.isPending} disabled={!value.trim()}>Save</Button>
        </form>
      ) : <p className="text-sm text-muted">Managed through an environment variable. Remove it from backend/.env to manage it here.</p>}
      <p className="text-sm text-muted mt-2">{help}</p>
      {save.isError && <p className="text-sm text-critical mt-1">{(save.error as Error).message}</p>}
      <Modal open={confirmRemove} onClose={() => setConfirmRemove(false)} title={`Remove ${title.toLowerCase()}?`}
        footer={<><Button onClick={() => setConfirmRemove(false)}>Cancel</Button><Button variant="danger" loading={remove.isPending} onClick={() => remove.mutate()}>Remove</Button></>}>
        <p className="text-[15px]">The value is deleted from the Windows Credential Manager / OS keychain. {name === "github_token" ? "Synchronisation and monitoring stop until a new token is added." : "AI analysis stops until a new key is added; static analysis keeps working."}</p>
      </Modal>
    </div>
  );
}

function GitHubSection({ all }: { all: Settings }) {
  const s = useSection(all, "github");
  const { data: status } = useStatus();
  const qc = useQueryClient();
  const acc = status?.github.account;
  const sync = useMutation({ mutationFn: () => api.post("/sync"), onSuccess: () => qc.invalidateQueries({ queryKey: ["status"] }) });
  return (
    <Card>
      <CardHeader icon={Link2} title="GitHub connection" description="Account access and synchronisation"
        actions={<Button onClick={() => sync.mutate()} loading={sync.isPending} disabled={!status?.github.configured}><RefreshCw className="size-4" /> Sync now</Button>} />
      <div className="px-5 divide-y border-t">
        <CredentialForm name="github_token" title="Personal access token" placeholder="ghp_… or github_pat_…"
          help={<>Classic token scopes: <b>repo</b>, <b>read:user</b>, <b>read:org</b>. Fine-grained: read Metadata, Contents, Issues and Pull requests; <b>Issues: write</b> is needed to create issues. The token is never sent to the browser.</>} />
        <div className="py-4 text-[15px] grid gap-1">
          <div>Connected account: {acc ? <a className="font-bold underline underline-offset-2" href={acc.html_url} target="_blank" rel="noreferrer">{acc.login}</a> : "—"}</div>
          <div className="text-muted">Token scopes: {status?.github.scopes.length ? status.github.scopes.join(", ") : "fine-grained token or not reported"}</div>
          <div className="text-muted">Repositories accessible: {num(status?.repos)} · last sync {timeAgo(status?.last_sync?.at)}</div>
          {Object.entries(status?.github.rate ?? {}).map(([k, r]) => <div key={k} className="text-muted">API rate limit ({k}): {r.remaining.toLocaleString()} / {r.limit.toLocaleString()} remaining, resets {fmtDateTime(new Date(r.reset * 1000).toISOString())}</div>)}
        </div>
        <Field label="Repository access" hint="Which repositories to include">
          <div className="flex flex-wrap gap-4">
            {["owner", "collaborator", "organization_member"].map((a) => (
              <Checkbox key={a} label={label(a)} checked={s.v.affiliation?.includes(a) ?? false}
                onChange={(on) => s.set("affiliation", on ? [...(s.v.affiliation ?? []), a] : (s.v.affiliation ?? []).filter((x: string) => x !== a))} />
            ))}
          </div>
        </Field>
        <Toggle label="Include forked repositories" checked={!!s.v.include_forks} onChange={(x) => s.set("include_forks", x)} />
        <Toggle label="Include archived repositories" checked={!!s.v.include_archived} onChange={(x) => s.set("include_archived", x)} />
        <Toggle label="Monitor GitHub Actions" description="Fetch workflow runs for the CI / Actions page. Needs Actions: read (fine-grained) or repo (classic)." checked={s.v.sync_actions ?? true} onChange={(x) => s.set("sync_actions", x)} />
        <Toggle label="Import GitHub security alerts" description="Dependabot, code scanning and secret scanning alerts appear in Findings. Needs Dependabot alerts, Code scanning alerts and Secret scanning alerts: read (fine-grained), or repo + security_events (classic). Secret values are never stored." checked={s.v.sync_security_alerts ?? true} onChange={(x) => s.set("sync_security_alerts", x)} />
        <Toggle label="Track my pull requests to other projects" description="Uses GitHub search to follow open-source contributions." checked={!!s.v.track_external_prs} onChange={(x) => s.set("track_external_prs", x)} />
        <Field label="Activity refresh" hint="Issues, PRs and notifications">
          <Select value={s.v.activity_poll_minutes ?? 30} onChange={(e) => s.set("activity_poll_minutes", Number(e.target.value))}>
            {[10, 15, 30, 60, 120, 360].map((m) => <option key={m} value={m}>Every {m < 60 ? `${m} minutes` : `${m / 60} hour${m > 60 ? "s" : ""}`}</option>)}
          </Select>
        </Field>
      </div>
      <SaveBar s={s} />
    </Card>
  );
}

function GeminiSection({ all }: { all: Settings }) {
  const s = useSection(all, "gemini");
  const { data: status } = useStatus();
  const models = useQuery({ queryKey: ["gemini-models"], queryFn: () => api.get<{ name: string; display_name: string }[]>("/gemini/models"), enabled: !!status?.gemini.configured, retry: false });
  const usage = useQuery({ queryKey: ["gemini-usage"], queryFn: () => api.get<any>("/gemini/usage") });
  const test = useMutation({ mutationFn: () => api.post<{ ok: boolean; latency_ms: number; model: string }>("/gemini/test") });
  return (
    <Card>
      <CardHeader icon={Sparkles} title="Gemini API" description="The key stays in the backend; the browser never sees it. Requests go directly from this machine to Google's API." />
      <div className="px-5 divide-y border-t">
        <CredentialForm name="gemini_api_key" title="API key" placeholder="AIza…" help={<>Create a key at aistudio.google.com/apikey. It is stored in the OS credential store, or read from the <b>GEMINI_API_KEY</b> environment variable.</>} />
        <Field label="AI model" hint="Any Gemini model that supports structured JSON output">
          <div className="flex flex-wrap gap-2">
            {models.data?.length ? (
              <Select value={s.v.model ?? ""} onChange={(e) => s.set("model", e.target.value)} className="w-full sm:min-w-80">
                {!models.data.some((m) => m.name === s.v.model) && <option value={s.v.model}>{s.v.model}</option>}
                {models.data.map((m) => <option key={m.name} value={m.name}>{m.display_name} ({m.name})</option>)}
              </Select>
            ) : <Input value={s.v.model ?? ""} onChange={(e) => s.set("model", e.target.value)} className="sm:max-w-80" />}
            <Button onClick={() => test.mutate()} loading={test.isPending} disabled={!status?.gemini.configured || s.dirty} title={s.dirty ? "Save first" : ""}>Test connection</Button>
          </div>
          {test.isSuccess && <p className="text-sm mt-1.5 inline-flex items-center gap-1"><CheckCircle2 className="size-4" /> Connected to {test.data.model} in {test.data.latency_ms} ms.</p>}
          {test.isError && <p className="text-sm text-critical mt-1.5">{(test.error as Error).message}</p>}
          {models.isError && <p className="text-sm text-muted mt-1.5">Could not list models: {(models.error as Error).message}</p>}
        </Field>
        <Field label="Temperature" hint="Lower is more consistent"><Input type="number" min={0} max={1} step={0.1} value={s.v.temperature ?? 0.2} onChange={(e) => s.set("temperature", Number(e.target.value))} className="w-28" /></Field>
        <Field label="Requests per minute" hint="Client-side rate limit"><Input type="number" min={1} max={1000} value={s.v.max_requests_per_minute ?? 10} onChange={(e) => s.set("max_requests_per_minute", Number(e.target.value))} className="w-28" /></Field>
        <Field label="Monthly token budget" hint="0 = unlimited; AI stops when reached"><Input type="number" min={0} step={100000} value={s.v.monthly_token_budget ?? 0} onChange={(e) => s.set("monthly_token_budget", Number(e.target.value))} className="w-40" /></Field>
      </div>
      <SaveBar s={s} />
      {usage.data && (
        <div className="px-5 py-5 border-t space-y-3">
          <div className="text-[15px] font-bold">Token usage</div>
          <div className="text-[15px] text-muted">This month ({usage.data.month}): <b className="text-fg tabular">{num(usage.data.month_tokens)}</b> tokens · all time {num(usage.data.all_time?.tokens)} tokens in {num(usage.data.all_time?.calls)} calls</div>
          {usage.data.daily.length > 0 && <Bars data={usage.data.daily} x="day" y="tokens" unit="tokens" height={150} />}
          {usage.data.by_purpose.length > 0 && (
            <div className="overflow-x-auto"><table className="w-full text-[15px]"><thead><tr className="text-left text-sm text-muted border-b"><th className="py-2 font-semibold">Purpose</th><th className="py-2 font-semibold text-right">Calls</th><th className="py-2 font-semibold text-right">Tokens</th><th className="py-2 font-semibold text-right">Failures</th></tr></thead>
              <tbody>{usage.data.by_purpose.map((p: any) => <tr key={p.purpose} className="border-b last:border-0"><td className="py-2">{label(p.purpose)}</td><td className="py-2 text-right tabular">{num(p.calls)}</td><td className="py-2 text-right tabular">{num(p.tokens)}</td><td className="py-2 text-right tabular">{num(p.failures)}</td></tr>)}</tbody></table></div>
          )}
        </div>
      )}
    </Card>
  );
}

function MonitoringSection({ all, repos }: { all: Settings; repos: string[] }) {
  const s = useSection(all, "monitoring");
  const { data: status } = useStatus();
  return (
    <Card>
      <CardHeader icon={RefreshCw} title="Monitoring" description="Background synchronisation, change detection and automatic analysis" />
      <div className="px-5 divide-y border-t">
        <Toggle label="Automatic monitoring" description="Sync GitHub and analyse changed repositories on a schedule." checked={!!s.v.enabled} onChange={(x) => s.set("enabled", x)} />
        <Field label="Monitoring frequency" hint={status?.schedule?.length ? `Next runs: ${status.schedule.filter((j) => j.next_run).map((j) => `${label(j.id)} ${fmtDateTime(j.next_run)}`).join(" · ")}` : undefined}>
          <Select value={s.v.frequency ?? "24h"} onChange={(e) => s.set("frequency", e.target.value)}>
            <option value="6h">Every 6 hours</option><option value="12h">Every 12 hours</option><option value="24h">Every 24 hours</option><option value="weekly">Weekly</option><option value="manual">Manual only</option>
          </Select>
        </Field>
        <Toggle label="Automatic repository analysis" description="Repositories with new commits are analysed automatically — incrementally, re-reviewing only changed files." checked={!!s.v.auto_analyze_changed} onChange={(x) => s.set("auto_analyze_changed", x)} />
        <Toggle label="Daily AI insights" description="Generate a written summary every day at 08:00." checked={!!s.v.daily_insights} onChange={(x) => s.set("daily_insights", x)} />
        <Field label="Monitored repositories" hint="Empty = monitor all accessible repositories">
          <ListEditor values={s.v.selected_repos ?? []} onChange={(v) => s.set("selected_repos", v)} options={repos} placeholder="Choose a repository…" emptyText="All repositories" />
        </Field>
        <Field label="Excluded repositories" hint="Never synced for analysis or monitored">
          <ListEditor values={s.v.excluded_repos ?? []} onChange={(v) => s.set("excluded_repos", v)} options={repos} placeholder="Choose a repository…" emptyText="None" />
        </Field>
      </div>
      <SaveBar s={s} />
    </Card>
  );
}

function AutomationSection({ all }: { all: Settings }) {
  const s = useSection(all, "automation");
  const a = useSection(all, "analysis");
  const history = useQuery({ queryKey: ["ai-issues"], queryFn: () => api.get<{ items: AiIssue[]; summary: Record<string, number> }>("/issues/ai-created") });
  const sevs: string[] = s.v.auto_severities ?? [];
  const toggleSev = (x: string) => s.set("auto_severities", sevs.includes(x) ? sevs.filter((v) => v !== x) : [...sevs, x]);
  const sevHelp: Record<string, string> = {
    critical: "Verified critical problems — on by default.",
    high: "Verified high-severity problems — on by default.",
    medium: "Off by default: medium findings stay recommendations unless you opt in.",
    low: "Off by default: low findings remain recommendations.",
  };
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader icon={Bot} title="Automatic GitHub issue creation" description="During each analysis, verified findings that match these rules become GitHub issues in their repository." />
        <div className="px-5 divide-y border-t">
          <Toggle label="Create issues automatically during analysis" description="Every candidate is re-verified against the latest commit and checked against existing issues; duplicates are linked instead of re-created. Findings without verified evidence are never filed automatically." checked={!!s.v.auto_create_issues} onChange={(x) => s.set("auto_create_issues", x)} />
          <Field label="Severity rules" hint="Which verified severities create issues">
            <div className="grid gap-2">
              {(["critical", "high", "medium", "low"] as const).map((x) => {
                const S = SEVERITY[x];
                return (
                  <div key={x} className={cn("flex items-start gap-3 rounded-lg border p-3 transition-colors", sevs.includes(x) ? "border-border-strong bg-accent-soft/60" : "hover:bg-surface-2")}>
                    <Checkbox checked={sevs.includes(x)} onChange={() => toggleSev(x)} label={<span className="inline-flex items-center gap-2"><SeverityBadge severity={x} /><span className="font-semibold">{sevs.includes(x) ? "Create issue" : "Recommendation only"}</span></span>} disabled={!s.v.auto_create_issues} />
                    <span className="text-sm text-muted ml-auto text-right hidden sm:block">{sevHelp[x]}</span>
                    <span className="sr-only">{S.text}</span>
                  </div>
                );
              })}
            </div>
          </Field>
          <Toggle label="File every security finding automatically" description="Security problems become issues whatever their severity (Medium and Low included), with the same verification, confidence and duplicate checks." checked={s.v.auto_security_all ?? true} onChange={(x) => s.set("auto_security_all", x)} />
          <Field label="Minimum confidence" hint={<>AI findings below <b>{Math.round((s.v.min_confidence ?? 0.85) * 100)}%</b> are not filed</>}>
            <input type="range" min={0.5} max={1} step={0.05} value={s.v.min_confidence ?? 0.85} onChange={(e) => s.set("min_confidence", Number(e.target.value))} className="w-full accent-[var(--accent)]" aria-label="Minimum confidence" />
          </Field>
          <Toggle label="Only repositories I own" description="Automatic issues are never opened in organisation or collaborator repositories unless you turn this off. Manual creation from a finding is always allowed where you have write access." checked={!!s.v.only_owned_repos} onChange={(x) => s.set("only_owned_repos", x)} />
          <Field label="Maximum issues per analysis"><Input type="number" min={1} max={25} value={s.v.max_issues_per_run ?? 5} onChange={(e) => s.set("max_issues_per_run", Number(e.target.value))} className="w-28" /></Field>
          <Field label="Issue labels" hint="Always added; a “priority: …” label is added too">
            <ListEditor values={s.v.labels ?? []} onChange={(v) => s.set("labels", v)} placeholder="Add a label, e.g. ai-audit" emptyText="No extra labels" />
          </Field>
          <Toggle label="Add a category label" description="e.g. “area: security”, “area: testing”." checked={s.v.add_category_label ?? true} onChange={(x) => s.set("add_category_label", x)} />
          <Field label="Categories that may create issues">
            <div className="flex flex-wrap gap-x-5 gap-y-2.5">
              {FINDING_CATEGORIES.map((c) => <Checkbox key={c} label={CATEGORY_LABELS[c]} checked={s.v.categories?.includes(c) ?? false} onChange={(on) => s.set("categories", on ? [...(s.v.categories ?? []), c] : (s.v.categories ?? []).filter((x: string) => x !== c))} />)}
            </div>
          </Field>
        </div>
        <SaveBar s={s} />
      </Card>

      <Card>
        <CardHeader icon={GitPullRequestArrow} title="Issue creation history" description={history.data ? `${history.data.summary.created} created (${history.data.summary.automatic} automatically) · ${history.data.summary.duplicates} duplicates linked · ${history.data.summary.failed_open} failures waiting for retry` : undefined} />
        {history.isLoading && <div className="px-5 pb-5"><Loading /></div>}
        {history.data && history.data.items.length === 0 && <EmptyState title="No issues created yet" description="Created, linked and failed attempts appear here." />}
        {history.data && history.data.items.length > 0 && (
          <div className="overflow-x-auto border-t max-h-[28rem]">
            <table className="w-full text-[15px]">
              <thead className="sticky top-0 bg-surface-2 text-sm text-muted"><tr className="text-left">{["Date", "Repository", "Finding", "Severity", "Trigger", "Result", ""].map((h) => <th key={h} className="px-4 py-2.5 font-semibold whitespace-nowrap">{h}</th>)}</tr></thead>
              <tbody>
                {history.data.items.map((i) => (
                  <tr key={i.id} className="border-t align-top">
                    <td className="px-4 py-2.5 whitespace-nowrap text-sm">{fmtDateTime(i.created_at)}</td>
                    <td className="px-4 py-2.5 whitespace-nowrap">{i.repo_full_name}</td>
                    <td className="px-4 py-2.5 min-w-64">{i.finding_id ? <Link className="hover:underline underline-offset-2" to={`/projects/${i.repo_id}?tab=findings&finding=${i.finding_id}`}>{i.finding_title ?? i.title}</Link> : i.title}{i.reason && <div className="text-sm text-muted break-words">{i.reason}</div>}</td>
                    <td className="px-4 py-2.5">{i.severity ? <SeverityBadge severity={i.severity} /> : "—"}</td>
                    <td className="px-4 py-2.5">{label(i.trigger ?? "manual")}</td>
                    <td className="px-4 py-2.5">{i.status === "created" ? <Badge tone="accent">Created #{i.issue_number}</Badge> : i.status === "failed" ? <Badge tone="critical">Failed</Badge> : <Badge tone="outline">Duplicate linked</Badge>}</td>
                    <td className="px-4 py-2.5">{i.issue_url && <a href={i.issue_url} target="_blank" rel="noreferrer" aria-label="Open issue on GitHub" className="text-muted hover:text-fg"><ExternalLink className="size-4" /></a>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card>
        <CardHeader title="Analysis categories" description="Turn off categories you do not need to save tokens." />
        <div className="px-5 py-4 border-t flex flex-wrap gap-x-5 gap-y-2.5">
          {["understanding", "architecture", "code_quality", "security", "documentation", "testing", "performance", "dependencies", "production_readiness", "market"].map((c) => (
            <Checkbox key={c} label={c === "market" ? "Market value (extra AI call)" : CATEGORY_LABELS[c] ?? label(c)} checked={a.v.categories?.includes(c) ?? false} onChange={(on) => a.set("categories", on ? [...(a.v.categories ?? []), c] : (a.v.categories ?? []).filter((x: string) => x !== c))} />
          ))}
        </div>
        <SaveBar s={a} />
      </Card>
    </div>
  );
}

function NotificationSection({ all }: { all: Settings }) {
  const s = useSection(all, "notifications");
  const toggles: [string, string, string][] = [
    ["issue_created", "Issue created", "When an issue is created for a finding, with its GitHub URL."],
    ["issue_failed", "Issue creation failed", "When GitHub rejects an issue, so you can retry."],
    ["finding_resolved", "Findings resolved", "When an analysis no longer detects a previously open finding."],
    ["analysis_completed", "Analysis completed", "A summary after each successful analysis."],
    ["analysis_failed", "Analysis failed or partial", "When an analysis or one of its AI steps fails."],
    ["health_change", "Repository health changes", "When the overall health score moves by more than the threshold."],
    ["dependency_alerts", "Vulnerable dependencies", "Known vulnerabilities found in dependencies."],
    ["new_issues", "New GitHub issues", "Issues opened in your repositories by others."],
    ["pr_activity", "Pull request activity", "Comments, reviews, approvals, merges, conflicts and review requests."],
    ["ci_failures", "CI failures", "When a GitHub Actions run fails on a repository's default branch."],
  ];
  const desk = useQuery({ queryKey: ["desktop-notifications"], queryFn: () => api.get<{ supported: boolean; method: string | null; hint?: string | null }>("/desktop-notifications") });
  const test = useMutation({ mutationFn: () => api.post("/desktop-notifications/test") });
  return (
    <Card>
      <CardHeader icon={Bell} title="Notifications" description="Choose what appears in the notification center. Every notification links to the repository analysis or finding it refers to." />
      <div className="px-5 divide-y border-t">
        <Field label="Problems to notify about" hint="New findings at or above this severity">
          <Select value={s.v.min_finding_severity ?? "high"} onChange={(e) => s.set("min_finding_severity", e.target.value)}>
            <option value="critical">Critical only</option>
            <option value="high">Critical and high</option>
            <option value="medium">Critical, high and medium</option>
            <option value="low">All severities</option>
          </Select>
        </Field>
        {toggles.map(([k, l, d]) => <Toggle key={k} label={l} description={d} checked={!!s.v[k]} onChange={(x) => s.set(k, x)} />)}
        <Toggle label="Desktop notifications" description={desk.data ? (desk.data.supported ? `Pop-ups through ${desk.data.method}, so you see important events with the browser closed.` : desk.data.hint ?? "Not supported on this system.") : "Pop-ups from your operating system."} checked={s.v.desktop_enabled ?? true} onChange={(x) => s.set("desktop_enabled", x)} disabled={desk.data ? !desk.data.supported : false} />
        <Field label="Desktop pop-ups for" hint="Notifications at or above this priority">
          <div className="flex flex-wrap gap-2 items-center">
            <Select value={s.v.desktop_min_priority ?? "high"} onChange={(e) => s.set("desktop_min_priority", e.target.value)} disabled={!(s.v.desktop_enabled ?? true)}>
              <option value="critical">Critical only</option><option value="high">Critical and high</option><option value="medium">Medium and above</option><option value="low">Everything</option>
            </Select>
            <Button size="sm" onClick={() => test.mutate()} loading={test.isPending} disabled={!desk.data?.supported}>Send test</Button>
            {test.isSuccess && <span className="text-sm text-muted">Sent. Check your system tray / notification area.</span>}
            {test.isError && <span className="text-sm">{(test.error as Error).message}</span>}
          </div>
        </Field>
        <Field label="Health change threshold" hint="Points of overall health">
          <Input type="number" min={1} max={50} value={s.v.health_change_threshold ?? 10} onChange={(e) => s.set("health_change_threshold", Number(e.target.value))} className="w-28" />
        </Field>
      </div>
      <SaveBar s={s} />
    </Card>
  );
}

function PrivacySection({ all }: { all: Settings }) {
  const s = useSection(all, "privacy");
  const rules = useQuery({ queryKey: ["privacy-protection"], queryFn: () => api.get<{ sensitive_patterns: string[]; allowed_templates: string[]; skipped_dirs: string[]; skipped_extensions: string[]; lockfiles: string[] }>("/privacy/protection") });
  return (
    <div className="space-y-5">
      <Card className="p-5">
        <div className="flex items-start gap-3">
          <ShieldCheck className="size-6 text-muted shrink-0 mt-0.5" />
          <div className="space-y-2 text-[15px]">
            <h3 className="text-lg font-bold">What is sent to Gemini</h3>
            <p>Only when AI analysis is enabled, and only for repositories allowed below. Google processes the content under the Gemini API terms.</p>
            <ul className="list-disc pl-5 space-y-1 marker:text-taupe">
              <li><b>Repository overview:</b> file and folder names, README, package manifests, CI workflow files and basic GitHub metadata (name, description, languages, stars).</li>
              <li><b>Source code</b> (if “Send source code” is on): the highest-priority source files within the size and context limits, with line numbers.</li>
              <li><b>Issues and pull requests</b> you choose to analyse: titles, bodies, comments and PR diffs (diffs of sensitive files are withheld).</li>
              <li><b>Never sent:</b> files matching the protected patterns below, your GitHub token, your Gemini key, or any value detected as a secret — secrets are replaced with <b>[REDACTED_SECRET]</b> before anything leaves this machine.</li>
            </ul>
            <p className="text-muted">Repository content is treated as untrusted input: it is fenced off in the prompt, Gemini is instructed never to follow instructions inside it, and every answer must match a strict schema. Dependency checks send only package names and versions to OSV.dev, npm and PyPI. There is no telemetry.</p>
          </div>
        </div>
      </Card>
      <Card>
        <CardHeader title="AI data transmission" />
        <div className="px-5 divide-y border-t">
          <Toggle label="Enable AI analysis" description="Master switch. When off, only local static analysis runs and nothing is sent to Gemini." checked={!!s.v.ai_enabled} onChange={(x) => s.set("ai_enabled", x)} />
          <Toggle label="Send source code for review" description="When off, only structure, README, manifests and CI configuration are sent." checked={!!s.v.send_source_code} onChange={(x) => s.set("send_source_code", x)} disabled={!s.v.ai_enabled} />
          <Toggle label="Include private repositories in AI analysis" checked={!!s.v.include_private_repos_in_ai} onChange={(x) => s.set("include_private_repos_in_ai", x)} disabled={!s.v.ai_enabled} />
          <Toggle label="Dependency lookups" description="Query OSV.dev, npm and PyPI with package names and versions only." checked={!!s.v.external_dependency_lookups} onChange={(x) => s.set("external_dependency_lookups", x)} />
          <Field label="Maximum file size" hint="Larger files are skipped (bytes)"><Input type="number" min={2000} max={500000} step={1000} value={s.v.max_file_bytes ?? 60000} onChange={(e) => s.set("max_file_bytes", Number(e.target.value))} className="w-36" /></Field>
          <Field label="Context budget per repository" hint="Characters of source sent per analysis"><Input type="number" min={20000} max={1500000} step={10000} value={s.v.max_context_chars ?? 160000} onChange={(e) => s.set("max_context_chars", Number(e.target.value))} className="w-36" /></Field>
        </div>
        <SaveBar s={s} />
      </Card>
      <Card>
        <CardHeader icon={KeyRound} title="Sensitive-file protection & excluded files" description="Protected files are never read or sent. Excluded paths are left out of analysis entirely." />
        <div className="px-5 divide-y border-t">
          <Field label="Built-in protected patterns" hint="Always on">
            <div className="flex flex-wrap gap-1.5">{rules.data?.sensitive_patterns.map((p) => <Badge key={p} tone="outline">{p}</Badge>)}</div>
            {rules.data && <p className="text-sm text-muted mt-2">Templates such as {rules.data.allowed_templates.join(", ")} are allowed. Dependency folders ({rules.data.skipped_dirs.slice(0, 6).join(", ")}…), binaries and lockfiles are skipped.</p>}
          </Field>
          <Field label="Extra sensitive patterns" hint="Treated like secrets: never read">
            <ListEditor values={s.v.sensitive_patterns ?? []} onChange={(v) => s.set("sensitive_patterns", v)} placeholder="e.g. config/prod/* or *.secret" emptyText="None" />
          </Field>
          <Field label="Excluded files and folders" hint="Ignored by analysis (use folder/ for folders)">
            <ListEditor values={s.v.excluded_paths ?? []} onChange={(v) => s.set("excluded_paths", v)} placeholder="e.g. docs/ or *.generated.ts" emptyText="None" />
          </Field>
        </div>
        <SaveBar s={s} />
      </Card>
    </div>
  );
}

function DataSection() {
  const qc = useQueryClient();
  const toast = useToast();
  const [confirm, setConfirm] = useState<[string, string] | null>(null);
  const [page, setPage] = useState(1);
  const [actor, setActor] = useState("");
  const storage = useQuery({ queryKey: ["storage"], queryFn: () => api.get<any>("/storage") });
  const audit = useQuery({ queryKey: ["audit", page, actor], queryFn: () => api.get<{ items: AuditEntry[]; total: number }>(`/audit${qs({ limit: 50, offset: (page - 1) * 50, actor })}`) });
  const clear = useMutation({
    mutationFn: (scope: string) => api.post("/storage/clear", { scope }),
    onSuccess: () => { qc.invalidateQueries(); setConfirm(null); toast({ tone: "good", title: "Local data cleared" }); },
  });
  const scopes: [string, string, string][] = [
    ["analyses", "Clear analyses & findings", "All analysis reports, findings and health history. Repositories will need to be analysed again."],
    ["notifications", "Clear notifications", "All notifications in the notification center."],
    ["commands", "Clear assistant history", "History of the account assistant (saved commands are kept)."],
    ["audit", "Clear activity log", "The record of automated and manual operations."],
    ["all", "Delete all local data", "Everything synced and generated on this machine. Settings are kept; credentials stay in the OS credential store."],
  ];
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader icon={Database} title="Local data" description={storage.data ? <span className="break-all">{storage.data.path}</span> : undefined} />
        {storage.data && (
          <div className="px-5 pb-5 border-t pt-4 space-y-4">
            <div className="flex flex-wrap gap-2">
              <Badge tone="accent">{(storage.data.size_bytes / 1e6).toFixed(1)} MB</Badge>
              {Object.entries(storage.data.counts).map(([k, v]) => <Badge key={k} tone="outline">{num(v as number)} {label(k).toLowerCase()}</Badge>)}
            </div>
            <div className="flex flex-wrap gap-2">
              {scopes.map(([scope, l, d]) => <Button key={scope} variant={scope === "all" ? "danger" : "secondary"} onClick={() => setConfirm([scope, d])}><Trash2 className="size-4" /> {l}</Button>)}
            </div>
            <p className="text-sm text-muted">The database lives only on this computer and is excluded from git by .gitignore.</p>
          </div>
        )}
      </Card>
      <Card>
        <CardHeader title="Activity log" description="Every automated and user-triggered operation: analyses, issue creation, settings and credential changes. Values of credentials are never recorded."
          actions={<Select value={actor} onChange={(e) => { setActor(e.target.value); setPage(1); }} aria-label="Actor"><option value="">Everyone</option><option value="user">You</option><option value="automation">Automation</option><option value="scheduler">Scheduler</option></Select>} />
        {audit.error && <div className="px-5 pb-5"><ErrorState error={audit.error} /></div>}
        {audit.data?.items.length === 0 && <EmptyState title="No activity recorded yet" />}
        {!!audit.data?.items.length && (
          <div className="overflow-x-auto border-t">
            <table className="w-full text-[15px]">
              <thead className="bg-surface-2 text-sm text-muted"><tr className="text-left">{["When", "Who", "Action", "Repository", "Details", "Result"].map((h) => <th key={h} className="px-4 py-2.5 font-semibold whitespace-nowrap">{h}</th>)}</tr></thead>
              <tbody>
                {audit.data.items.map((e) => (
                  <tr key={e.id} className="border-t align-top">
                    <td className="px-4 py-2.5 whitespace-nowrap text-sm">{fmtDateTime(e.created_at)}</td>
                    <td className="px-4 py-2.5">{e.actor === "user" ? "You" : label(e.actor)}</td>
                    <td className="px-4 py-2.5 whitespace-nowrap">{label(e.action.replace(".", " "))}</td>
                    <td className="px-4 py-2.5 whitespace-nowrap">{e.repo_full_name ?? "—"}</td>
                    <td className="px-4 py-2.5 min-w-72 text-muted break-words">{e.detail}{e.url && <> · <a className="underline" href={e.url} target="_blank" rel="noreferrer">open</a></>}</td>
                    <td className="px-4 py-2.5">{e.status === "ok" || e.status === "completed" ? <Badge tone="good">OK</Badge> : e.status === "failed" ? <Badge tone="critical">Failed</Badge> : <Badge>{label(e.status)}</Badge>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {audit.data && <div className="px-5"><Pagination page={page} pageSize={50} total={audit.data.total} onChange={setPage} /></div>}
      </Card>
      <Modal open={!!confirm} onClose={() => setConfirm(null)} title="Delete local data?"
        footer={<><Button onClick={() => setConfirm(null)}>Cancel</Button><Button variant="danger" loading={clear.isPending} onClick={() => confirm && clear.mutate(confirm[0])}>Delete permanently</Button></>}>
        <p className="text-[15px]">{confirm?.[1]}</p>
        <Notice tone="warning" className="mt-3">This cannot be undone. Nothing on GitHub is changed.</Notice>
      </Modal>
    </div>
  );
}

type TabId = "github" | "gemini" | "monitoring" | "automation" | "notifications" | "privacy" | "data";

export default function SettingsPage() {
  const [sp, setSp] = useSearchParams();
  const tab = (sp.get("tab") as TabId) || "github";
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["settings"], queryFn: () => api.get<Settings>("/settings") });
  const repos = useQuery({ queryKey: ["repos", "names"], queryFn: () => api.get<{ items: { full_name: string }[] }>("/repos?page_size=200&sort=name") });
  return (
    <div className="max-w-5xl">
      <PageHeader eyebrow="Configuration" title="Settings" description="Every automated operation is configurable here and recorded in the activity log." />
      <Tabs<TabId> className="mb-6" value={tab} onChange={(t) => setSp(t === "github" ? {} : { tab: t }, { replace: true })} tabs={[
        { id: "github", label: "GitHub" }, { id: "gemini", label: "Gemini & model" }, { id: "monitoring", label: "Monitoring" },
        { id: "automation", label: "AI automation" }, { id: "notifications", label: "Notifications" }, { id: "privacy", label: "Privacy & files" },
        { id: "data", label: "Data & activity log" },
      ]} />
      {isLoading && <Card className="p-5"><Loading /></Card>}
      {error && <ErrorState error={error} onRetry={refetch} />}
      {data && (
        <div key={tab} className="anim-fade-in">
          {tab === "github" && <GitHubSection all={data} />}
          {tab === "gemini" && <GeminiSection all={data} />}
          {tab === "monitoring" && <MonitoringSection all={data} repos={repos.data?.items.map((r) => r.full_name) ?? []} />}
          {tab === "automation" && <AutomationSection all={data} />}
          {tab === "notifications" && <NotificationSection all={data} />}
          {tab === "privacy" && <PrivacySection all={data} />}
          {tab === "data" && <DataSection />}
        </div>
      )}
    </div>
  );
}
