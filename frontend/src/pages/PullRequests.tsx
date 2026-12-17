import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { GitMerge, GitPullRequest, GitPullRequestClosed, GitPullRequestDraft, MessageSquare } from "lucide-react";
import { api, qs } from "@/lib/api";
import { fmtDate, num, timeAgo } from "@/lib/format";
import type { Pull } from "@/lib/types";
import { Badge, Card, EmptyState, ErrorState, Input, Loading, PageHeader, Pagination, Select, useDebounced } from "@/components/ui";

export function PrStateIcon({ p }: { p: Pull }) {
  if (p.state === "merged") return <GitMerge className="size-4 text-violet-600" aria-label="Merged" />;
  if (p.state === "closed") return <GitPullRequestClosed className="size-4 text-critical" aria-label="Closed" />;
  if (p.draft) return <GitPullRequestDraft className="size-4 text-subtle" aria-label="Draft" />;
  return <GitPullRequest className="size-4 text-good" aria-label="Open" />;
}

export function ReviewBadge({ p }: { p: Pull }) {
  if (p.state !== "open") return <Badge tone="outline">{p.state === "merged" ? "Merged" : "Closed"}</Badge>;
  const conflict = p.mergeable === 0 || p.mergeable_state === "dirty";
  return (
    <span className="inline-flex flex-wrap gap-1">
      {!!p.draft && <Badge>Draft</Badge>}
      {p.review_status === "approved" && <Badge tone="good">Approved</Badge>}
      {p.review_status === "changes_requested" && <Badge tone="critical">Changes requested</Badge>}
      {p.review_status === "review_pending" && <Badge tone="warning">Review pending</Badge>}
      {p.review_status === "commented" && <Badge>Commented</Badge>}
      {conflict && <Badge tone="critical">Conflicts</Badge>}
      {p.mergeable === null && p.mergeable_state !== "dirty" && p.review_status && <Badge tone="outline" title="GitHub is computing mergeability">Merge status unknown</Badge>}
    </span>
  );
}

const STATUSES: [string, string][] = [
  ["open", "Open"], ["draft", "Draft"], ["review_pending", "Review pending"], ["changes_requested", "Changes requested"], ["approved", "Approved"],
  ["conflicts", "Conflicts"], ["unanswered", "Unanswered comments"], ["merged", "Merged"], ["closed", "Closed"], ["all", "All"],
];

export default function PullRequestsPage() {
  const [sp, setSp] = useSearchParams();
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const f = { status: sp.get("status") ?? "open", repo: sp.get("repo") ?? "", scope: sp.get("scope") ?? "", page: Number(sp.get("page") ?? 1) };
  const set = (k: string, v: string) => {
    const n = new URLSearchParams(sp);
    v ? n.set(k, v) : n.delete(k);
    if (k !== "page") n.delete("page");
    setSp(n, { replace: true });
  };
  const params = { ...f, q: dq, page_size: 50 };
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["pulls", params], queryFn: () => api.get<{ items: Pull[]; total: number; counts: Record<string, number>; repos: string[] }>(`/pulls${qs(params)}`) });

  return (
    <div>
      <PageHeader title="Pull Requests" description="Pull requests in your repositories and the ones you opened elsewhere. Read-only: nothing is merged or modified." />
      <div className="flex flex-wrap gap-1.5 mb-3">
        {STATUSES.map(([id, lbl]) => (
          <button key={id} onClick={() => set("status", id === "open" ? "" : id)} className={`rounded-full border px-3 py-1 text-sm cursor-pointer ${f.status === id ? "bg-accent text-accent-fg border-accent" : "bg-surface hover:bg-surface-2"}`}>
            {lbl}{data?.counts[id] != null && <span className="ml-1 tabular opacity-80">{data.counts[id]}</span>}
          </button>
        ))}
      </div>
      <div className="flex flex-wrap gap-2 mb-4">
        <Input placeholder="Search title or #number" value={q} onChange={(e) => setQ(e.target.value)} className="w-full sm:w-56" aria-label="Search pull requests" />
        <Select value={f.repo} onChange={(e) => set("repo", e.target.value)} aria-label="Repository"><option value="">All repositories</option>{data?.repos.map((r) => <option key={r} value={r}>{r}</option>)}</Select>
        <Select value={f.scope} onChange={(e) => set("scope", e.target.value)} aria-label="Scope"><option value="">Everyone's</option><option value="mine">Authored by me</option><option value="review_requested">Review requested from me</option><option value="external">My PRs to other projects</option></Select>
      </div>
      {error && <ErrorState error={error} onRetry={refetch} />}
      {isLoading && <Loading />}
      {data && data.items.length === 0 && <Card><EmptyState icon={GitPullRequest} title="No pull requests match" /></Card>}
      {data && data.items.length > 0 && (
        <Card>
          <ul className="divide-y">
            {data.items.map((p) => (
              <li key={p.id} className="flex items-start gap-3 px-4 py-3 hover:bg-surface-2/60">
                <PrStateIcon p={p} />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Link to={`/pulls/${p.id}`} className="text-sm font-medium hover:text-accent">{p.title}</Link>
                    <ReviewBadge p={p} />
                    {!!p.unanswered && <Badge tone="serious">{p.unanswered} unanswered</Badge>}
                    {!!p.external && <Badge tone="outline">External</Badge>}
                  </div>
                  <div className="mt-0.5 text-sm text-muted">
                    {p.repo_full_name}#{p.number} · {p.author} · <span className="font-mono">{p.head_ref} → {p.base_ref}</span> · opened {fmtDate(p.created_at)} · updated {timeAgo(p.updated_at)}
                  </div>
                  {p.requested_reviewers.length > 0 && <div className="mt-0.5 text-sm text-subtle">Reviewers requested: {p.requested_reviewers.join(", ")}</div>}
                </div>
                <div className="hidden sm:flex flex-col items-end gap-1 text-sm text-muted tabular shrink-0">
                  <span className="inline-flex items-center gap-1"><MessageSquare className="size-3" />{num((p.comments ?? 0) + (p.review_comments ?? 0))}</span>
                  {p.changed_files != null && <span>{p.changed_files} files · <span className="font-semibold">+{num(p.additions)}</span> <span className="font-semibold text-muted">−{num(p.deletions)}</span></span>}
                </div>
              </li>
            ))}
          </ul>
          <div className="px-4"><Pagination page={f.page} pageSize={50} total={data.total} onChange={(p) => set("page", String(p))} /></div>
        </Card>
      )}
    </div>
  );
}
