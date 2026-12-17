import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Archive, Brush, FileQuestion, GitBranch, GitMerge, Hourglass, Scale } from "lucide-react";
import { api } from "@/lib/api";
import { fmtDate, timeAgo } from "@/lib/format";
import {
  Badge, Card, CardHeader, CopyButton, EmptyState, ErrorState, ExtLink, Loading, Notice, PageHeader, Select, Stat,
} from "@/components/ui";

type RepoLite = { id: number; full_name: string; html_url: string; private: number; pushed_at: string | null; days_since_push?: number | null; stars: number; branch_count: number | null };
type Overview = { inactive_days: number; inactive: RepoLite[]; no_description: RepoLite[]; no_license: RepoLite[]; empty: RepoLite[]; many_branches: RepoLite[] };
type Branch = { name: string; default: boolean; last_commit_at: string | null; age_days: number | null; author: string | null; merged_pr: { number: number; url: string } | null; open_prs: number; protected: boolean; reasons: string[]; delete_command: string | null; url: string };
type Branches = { repo: { full_name: string }; default_branch: string; stale_days: number; branches: Branch[]; merged: number; stale: number };

function RepoList({ items, extra }: { items: RepoLite[]; extra?: (r: RepoLite) => React.ReactNode }) {
  if (!items.length) return <p className="px-5 pb-4 text-muted">Nothing here.</p>;
  return (
    <ul className="divide-y border-t">{items.slice(0, 50).map((r) => (
      <li key={r.id} className="px-5 py-2.5 flex flex-wrap items-center gap-2">
        <Link to={`/projects/${r.id}`} className="font-bold hover:underline">{r.full_name}</Link>
        {!!r.private && <Badge tone="outline">private</Badge>}
        <span className="ml-auto text-sm text-muted">{extra?.(r)}</span>
      </li>))}
      {items.length > 50 && <li className="px-5 py-2 text-sm text-muted">and {items.length - 50} more</li>}
    </ul>
  );
}

export default function CleanupPage() {
  const [sp, setSp] = useSearchParams();
  const [inactiveDays, setInactiveDays] = useState(365);
  const [staleDays, setStaleDays] = useState(90);
  const repoId = sp.get("repo") ?? "";
  const ov = useQuery({ queryKey: ["cleanup", inactiveDays], queryFn: () => api.get<Overview>(`/cleanup?inactive_days=${inactiveDays}`) });
  const repos = useQuery({ queryKey: ["repos", "names"], queryFn: () => api.get<{ items: { id: number; full_name: string }[] }>("/repos?page_size=200&sort=name") });
  const br = useQuery({ queryKey: ["branches", repoId, staleDays], queryFn: () => api.get<Branches>(`/cleanup/repos/${repoId}/branches?stale_days=${staleDays}`), enabled: !!repoId });
  const o = ov.data;
  const cleanable = br.data?.branches.filter((b) => b.reasons.length) ?? [];
  const script = cleanable.filter((b) => b.delete_command).map((b) => b.delete_command).join("\n");

  return (
    <div>
      <PageHeader title="Cleanup" eyebrow="Hygiene"
        description="Branches that were merged but never deleted, stale branches, and repositories that have gone quiet or miss the basics. Read-only: copy the commands and run them yourself." />
      {ov.error && <ErrorState error={ov.error} onRetry={ov.refetch} />}
      {o && (
        <div className="grid gap-3 grid-cols-2 lg:grid-cols-4 mb-5">
          <Stat icon={Hourglass} label="Inactive repositories" value={o.inactive.length} sub={`no push for ${inactiveDays}+ days`} />
          <Stat icon={FileQuestion} label="No description" value={o.no_description.length} />
          <Stat icon={Scale} label="Public, no licence" value={o.no_license.length} sub="others cannot legally reuse them" />
          <Stat icon={GitBranch} label="15+ branches" value={o.many_branches.length} sub="worth a branch review" />
        </div>
      )}

      <Card className="mb-5">
        <CardHeader icon={GitMerge} title="Branches" description="Pick a repository. Merged = a pull request from this branch was merged; stale = no commit for the chosen period. Branches with an open pull request, and the default branch, are never suggested." />
        <div className="px-5 pb-4 flex flex-wrap gap-2">
          <Select value={repoId} onChange={(e) => setSp(e.target.value ? { repo: e.target.value } : {}, { replace: true })} aria-label="Repository" className="max-w-80">
            <option value="">Choose a repository…</option>{repos.data?.items.map((r) => <option key={r.id} value={r.id}>{r.full_name}</option>)}
          </Select>
          <Select value={String(staleDays)} onChange={(e) => setStaleDays(Number(e.target.value))} aria-label="Stale after"><option value="30">Stale after 30 days</option><option value="90">Stale after 90 days</option><option value="180">Stale after 180 days</option><option value="365">Stale after 1 year</option></Select>
        </div>
        {br.isFetching && <div className="px-5 pb-4"><Loading label="Reading branches from GitHub…" /></div>}
        {br.error && <div className="px-5 pb-4"><ErrorState error={br.error} onRetry={br.refetch} /></div>}
        {br.data && !br.isFetching && (
          <>
            <div className="px-5 pb-3 flex flex-wrap gap-2 items-center">
              <Badge tone="accent">{br.data.branches.length} branches</Badge><Badge>{br.data.merged} merged</Badge><Badge>{br.data.stale} stale</Badge>
              {script && <span className="ml-auto flex items-center gap-2 text-sm">Delete all suggested <CopyButton text={script} label="Copy commands" showLabel /></span>}
            </div>
            {cleanable.length === 0 && <div className="px-5 pb-4"><Notice tone="good">Nothing to clean up in {br.data.repo.full_name}.</Notice></div>}
            {cleanable.length > 0 && (
              <ul className="divide-y border-t">{cleanable.map((b) => (
                <li key={b.name} className="px-5 py-2.5 flex flex-wrap items-center gap-2">
                  <GitBranch className="size-4 text-muted" />
                  <ExtLink href={b.url} className="font-bold hover:underline break-all">{b.name}</ExtLink>
                  {b.reasons.map((r) => <Badge key={r} tone={r === "merged" ? "good" : "warning"}>{r}</Badge>)}
                  {b.protected && <Badge tone="outline">protected</Badge>}
                  {b.merged_pr && <ExtLink href={b.merged_pr.url} className="text-sm underline">PR #{b.merged_pr.number}</ExtLink>}
                  <span className="ml-auto text-sm text-muted">{b.last_commit_at ? `last commit ${timeAgo(b.last_commit_at)}` : ""}{b.author ? ` by ${b.author}` : ""}</span>
                  {b.delete_command ? <CopyButton text={b.delete_command} label="Copy delete command" /> : <span className="text-sm text-muted" title="The name contains characters a shell would interpret. Delete it on GitHub.">delete on GitHub</span>}
                </li>))}</ul>
            )}
          </>
        )}
        {!repoId && <div className="px-5 pb-4 text-muted">Branches are read live from GitHub when you choose a repository.</div>}
      </Card>

      {o && (
        <div className="grid gap-5 lg:grid-cols-2">
          <Card>
            <CardHeader icon={Archive} title="Inactive repositories" description="Archive them on GitHub (Settings → Archive) to mark them read-only, or pick the threshold."
              actions={<Select value={String(inactiveDays)} onChange={(e) => setInactiveDays(Number(e.target.value))} aria-label="Inactive after"><option value="180">6 months</option><option value="365">1 year</option><option value="730">2 years</option></Select>} />
            <RepoList items={o.inactive} extra={(r) => <>last push {fmtDate(r.pushed_at)}</>} />
          </Card>
          <Card>
            <CardHeader icon={Scale} title="Public repositories without a licence" description="Add one with GitHub's “Add file → Create new file → LICENSE” licence picker." />
            <RepoList items={o.no_license} extra={(r) => <>{r.stars} stars</>} />
          </Card>
          <Card>
            <CardHeader icon={FileQuestion} title="Repositories without a description" description="A one-line description helps search and your profile." />
            <RepoList items={o.no_description} />
          </Card>
          <Card>
            <CardHeader icon={Brush} title="Empty repositories" description="No content pushed. Delete or archive them if they are not needed." />
            <RepoList items={o.empty} />
          </Card>
        </div>
      )}
      {o && !o.inactive.length && !o.no_license.length && !o.no_description.length && !o.empty.length && <EmptyState title="Your repositories are tidy" />}
    </div>
  );
}
