import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CheckCircle2, ExternalLink, MessageSquareReply, RefreshCw, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import { cn, fmtDate, fmtDateTime, label, num } from "@/lib/format";
import type { Comment, Pull } from "@/lib/types";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, ExtLink, List, Loading, SeverityBadge, Stat } from "@/components/ui";
import { PrStateIcon, ReviewBadge } from "./PullRequests";

function CommentItem({ c }: { c: Comment }) {
  return (
    <div className={cn("rounded-md border p-3 text-sm", c.unanswered && "border-serious/50 bg-serious/5")}>
      <div className="flex items-center gap-2 text-sm text-muted">
        <span className="font-medium text-fg">{c.author ?? "ghost"}</span>
        {c.bot && <Badge>bot</Badge>}
        <span>{fmtDateTime(c.created_at)}</span>
        {c.unanswered && <Badge tone="serious"><MessageSquareReply className="size-3" /> Unanswered</Badge>}
        <ExtLink href={c.url} className="ml-auto text-accent">Open</ExtLink>
      </div>
      <p className="mt-1.5 whitespace-pre-wrap break-words">{c.body || <span className="text-subtle italic">No text</span>}</p>
    </div>
  );
}

export default function PullDetailPage() {
  const { id } = useParams();
  const qc = useQueryClient();
  const { data: p, isLoading, error, refetch } = useQuery({ queryKey: ["pull", id], queryFn: () => api.get<Pull>(`/pulls/${id}`) });
  const refresh = useMutation({ mutationFn: () => api.post(`/pulls/${id}/refresh`), onSuccess: () => qc.invalidateQueries({ queryKey: ["pull", id] }) });
  const analyze = useMutation({ mutationFn: () => api.post(`/pulls/${id}/analyze`), onSuccess: () => qc.invalidateQueries({ queryKey: ["pull", id] }) });
  if (isLoading) return <Loading />;
  if (error) return <ErrorState error={error} onRetry={refetch} />;
  if (!p) return null;
  const d = p.detail;
  const ai = p.ai;
  const unansweredThreads = d?.threads.filter((t) => t.unanswered) ?? [];
  const pendingThreads = d?.threads.filter((t) => !t.resolved) ?? [];
  const resolved = d?.threads.filter((t) => t.resolved) ?? [];
  const changeRequests = d?.reviews.filter((r) => r.state === "CHANGES_REQUESTED") ?? [];

  return (
    <div className="space-y-4">
      <Link to="/pulls" className="inline-flex items-center gap-1 text-sm text-muted hover:text-fg"><ArrowLeft className="size-4" /> Pull Requests</Link>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold flex items-center gap-2"><PrStateIcon p={p} /> {p.title} <span className="text-muted font-normal">#{p.number}</span></h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-sm text-muted">
            <ReviewBadge p={p} />
            <span>{p.repo_full_name}</span>·<span>{p.author}</span>·<span className="font-mono text-sm">{p.head_ref} → {p.base_ref}</span>
            <ExtLink href={p.html_url} className="inline-flex items-center gap-1">GitHub <ExternalLink className="size-3" /></ExtLink>
          </div>
        </div>
        <div className="flex gap-2">
          <Button onClick={() => refresh.mutate()} loading={refresh.isPending}><RefreshCw className="size-3.5" /> Refresh</Button>
          <Button variant="primary" onClick={() => analyze.mutate()} loading={analyze.isPending}><Sparkles className="size-3.5" /> {ai ? "Re-analyse" : "Analyse with AI"}</Button>
        </div>
      </div>
      {(refresh.isError || analyze.isError) && <ErrorState error={refresh.error ?? analyze.error} />}

      <Card className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8">
        <Stat label="Status" value={label(p.state)} sub={p.merged_at ? `merged ${fmtDate(p.merged_at)}` : undefined} />
        <Stat label="Review" value={label(p.review_status ?? "—")} />
        <Stat label="Merge state" value={p.state !== "open" ? "—" : p.mergeable === 0 || p.mergeable_state === "dirty" ? "Conflicts" : p.mergeable === 1 ? "Mergeable" : "Unknown"} sub={p.mergeable_state ?? undefined} />
        <Stat label="Files changed" value={num(p.changed_files)} sub={<><span className="font-semibold">+{num(p.additions)}</span> <span className="font-semibold text-muted">−{num(p.deletions)}</span></>} />
        <Stat label="Comments" value={num(p.comments)} sub={`${num(p.review_comments)} review comments`} />
        <Stat label="Unanswered" value={num(d?.unanswered ?? 0)} />
        <Stat label="Requested reviewers" value={p.requested_reviewers.length || "None"} sub={p.requested_reviewers.join(", ") || undefined} />
        <Stat label="Created · updated" value={fmtDate(p.created_at)} sub={fmtDateTime(p.updated_at)} />
      </Card>

      <Card>
        <CardHeader title={<span className="inline-flex items-center gap-1.5"><Sparkles className="size-4 text-accent" /> AI review</span>} description={ai ? `Analysed ${fmtDateTime(ai.analyzed_at)}${ai.head_sha && ai.head_sha !== (p as any).head_sha ? " · new commits since" : ""}` : "Summarises the diff, review feedback and risks. Advisory only."} />
        {!ai ? <EmptyState icon={Sparkles} title="Not analysed yet" /> : (
          <div className="px-4 pb-4 grid gap-4 md:grid-cols-2 text-sm">
            <div className="md:col-span-2"><p>{ai.summary}</p><p className="mt-2"><span className="text-muted">Recommended next action: </span><span className="font-medium">{ai.recommended_next_action}</span> <Badge tone={ai.risk === "high" ? "critical" : ai.risk === "medium" ? "warning" : "good"}>{label(ai.risk)} risk</Badge></p></div>
            <div><div className="text-sm text-muted mb-1">Main changes</div><List items={ai.main_changes} /></div>
            <div><div className="text-sm text-muted mb-1">Potential problems</div>
              {ai.potential_problems?.length ? <ul className="space-y-1.5">{ai.potential_problems.map((x: any, i: number) => <li key={i} className="flex flex-wrap items-start gap-2"><SeverityBadge severity={x.severity} /><span>{x.description} {x.file && <span className="font-mono text-sm text-muted">{x.file}</span>}</span></li>)}</ul> : <p className="text-subtle">None identified.</p>}
            </div>
            <div><div className="text-sm text-muted mb-1">Important reviewer comments</div><List items={ai.important_reviewer_comments} /></div>
            <div><div className="text-sm text-muted mb-1">Suggested improvements</div><List items={ai.suggested_improvements} /></div>
            <div className="md:col-span-2"><div className="text-sm text-muted mb-1">Compatibility</div><p>{ai.compatibility_notes}</p></div>
            {ai.files?.length > 0 && <div className="md:col-span-2"><div className="text-sm text-muted mb-1">Changed files</div><ul className="font-mono text-sm grid gap-0.5 sm:grid-cols-2">{ai.files.map((f: any) => <li key={f.filename} className="truncate">{f.filename} <span className="font-semibold">+{f.additions}</span> <span className="font-semibold text-muted">−{f.deletions}</span></li>)}</ul></div>}
          </div>
        )}
      </Card>

      {!d ? <Card><EmptyState title="Comments not loaded yet" description="Click Refresh to load reviews and comments." /></Card> : (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="space-y-4">
            <Card>
              <CardHeader title="Reviews" description={`${d.reviews.length} reviews · ${changeRequests.length} requested changes`} />
              <div className="px-4 pb-4 space-y-2">
                {d.reviews.length === 0 && <p className="text-sm text-subtle">No reviews yet.</p>}
                {d.reviews.map((r) => (
                  <div key={r.id} className="rounded-md border p-3 text-sm">
                    <div className="flex items-center gap-2 text-sm text-muted">
                      <span className="font-medium text-fg">{r.author}</span>
                      <Badge tone={r.state === "APPROVED" ? "good" : r.state === "CHANGES_REQUESTED" ? "critical" : "neutral"}>{label(r.state.toLowerCase())}</Badge>
                      <span>{fmtDateTime(r.submitted_at)}</span>
                      {r.url && <ExtLink href={r.url} className="ml-auto text-accent">Open</ExtLink>}
                    </div>
                    {r.body && <p className="mt-1.5 whitespace-pre-wrap break-words">{r.body}</p>}
                  </div>
                ))}
              </div>
            </Card>
            <Card>
              <CardHeader title="Conversation" description={`${d.comments.length} comments · ${d.comments.filter((c) => c.unanswered).length} unanswered`} />
              <div className="px-4 pb-4 space-y-2">
                {d.comments.length === 0 && <p className="text-sm text-subtle">No comments.</p>}
                {d.comments.map((c) => <CommentItem key={c.id} c={c} />)}
              </div>
            </Card>
          </div>
          <Card>
            <CardHeader title="Review discussions" description={`${pendingThreads.length} pending · ${unansweredThreads.length} awaiting your reply · ${resolved.length} resolved`} />
            <div className="px-4 pb-4 space-y-3">
              {d.threads.length === 0 && <p className="text-sm text-subtle">No inline review threads.</p>}
              {[...pendingThreads, ...resolved].map((t, i) => (
                <div key={i} className={cn("rounded-md border", t.resolved && "opacity-70")}>
                  <div className="flex items-center gap-2 px-3 py-2 border-b text-sm">
                    <span className="font-mono truncate">{t.path}{t.line ? `:${t.line}` : ""}</span>
                    {t.resolved ? <Badge tone="good"><CheckCircle2 className="size-3" /> Resolved</Badge> : <Badge tone="warning">Pending</Badge>}
                    {t.outdated && <Badge>Outdated</Badge>}
                    {t.unanswered && <Badge tone="serious">Needs reply</Badge>}
                  </div>
                  <div className="p-2 space-y-2">{t.comments.map((c) => <CommentItem key={c.id} c={c} />)}</div>
                </div>
              ))}
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
