import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Bell, ExternalLink, FolderGit2, GitPullRequestArrow, Mail, MailOpen } from "lucide-react";
import { api, qs } from "@/lib/api";
import { cn, fmtDateTime, timeAgo } from "@/lib/format";
import type { Notification } from "@/lib/types";
import { Badge, Button, Card, EmptyState, ErrorState, Loading, PageHeader, Pagination, Select, SeverityBadge } from "@/components/ui";
import { useOpenNotification } from "@/components/Layout";

export default function NotificationsPage() {
  const [sp, setSp] = useSearchParams();
  const qc = useQueryClient();
  const openN = useOpenNotification();
  const f = { unread: sp.get("unread") ?? "", event_type: sp.get("event_type") ?? "", priority: sp.get("priority") ?? "", repo: sp.get("repo") ?? "", page: Number(sp.get("page") ?? 1) };
  const set = (k: string, v: string) => {
    const n = new URLSearchParams(sp);
    v ? n.set(k, v) : n.delete(k);
    if (k !== "page") n.delete("page");
    setSp(n, { replace: true });
  };
  const params = { ...f, unread: f.unread === "" ? undefined : f.unread === "unread", page_size: 50 };
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["notifications", params], queryFn: () => api.get<{ items: Notification[]; total: number; unread: number; event_types: Record<string, string> }>(`/notifications${qs(params)}`) });
  const repos = useQuery({ queryKey: ["repos", "names"], queryFn: () => api.get<{ items: { full_name: string }[] }>("/repos?page_size=200&sort=name") });
  const mark = useMutation({ mutationFn: (b: { ids: number[] | null; read: boolean }) => api.post("/notifications/mark", b), onSuccess: () => qc.invalidateQueries() });

  return (
    <div>
      <PageHeader title="Notifications" eyebrow="Activity"
        description={data ? <>{data.unread} unread of {data.total}. Click a notification to open the repository analysis or finding it refers to.</> : undefined}
        actions={<Button onClick={() => mark.mutate({ ids: null, read: true })} disabled={!data?.unread}><MailOpen className="size-4" /> Mark all as read</Button>} />
      <Card className="p-4 mb-5 flex flex-wrap gap-2">
        <Select value={f.unread} onChange={(e) => set("unread", e.target.value)} aria-label="Read status"><option value="">All</option><option value="unread">Unread</option><option value="read">Read</option></Select>
        <Select value={f.event_type} onChange={(e) => set("event_type", e.target.value)} aria-label="Event type"><option value="">All events</option>{data && Object.entries(data.event_types).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>
        <Select value={f.priority} onChange={(e) => set("priority", e.target.value)} aria-label="Severity"><option value="">Any severity</option><option value="critical">Critical</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></Select>
        <Select value={f.repo} onChange={(e) => set("repo", e.target.value)} aria-label="Repository" className="max-w-72"><option value="">All repositories</option>{repos.data?.items.map((r) => <option key={r.full_name} value={r.full_name}>{r.full_name}</option>)}</Select>
      </Card>
      {error && <ErrorState error={error} onRetry={refetch} />}
      {isLoading && <Card className="p-5"><Loading /></Card>}
      {data && data.items.length === 0 && <Card><EmptyState icon={Bell} title="No notifications" description="You will be notified about critical and high-priority problems, created issues, failed issue creation, resolved findings, health changes and completed analyses." /></Card>}
      {data && data.items.length > 0 && (
        <Card className="overflow-hidden">
          <ul className="divide-y">
            {data.items.map((n) => (
              <li key={n.id} className={cn("group relative flex items-start gap-3 px-4 sm:px-5 py-4 transition-colors hover:bg-surface-2/70 anim-rise", !n.read && "bg-accent-soft/45")}>
                <span className={cn("mt-2 size-2.5 rounded-full shrink-0", n.read ? "border border-border-strong" : "bg-accent")} aria-label={n.read ? "Read" : "Unread"} />
                <button onClick={() => openN(n)} className="min-w-0 flex-1 text-left cursor-pointer" aria-label={`Open: ${n.title}`}>
                  <div className="flex flex-wrap items-center gap-2">
                    <SeverityBadge severity={n.priority} />
                    <Badge tone="outline">{data.event_types[n.event_type] ?? n.event_type}</Badge>
                    <span className="text-sm text-subtle" title={fmtDateTime(n.created_at)}>{timeAgo(n.created_at)} · {fmtDateTime(n.created_at)}</span>
                  </div>
                  <div className="mt-1.5 text-base font-bold group-hover:underline underline-offset-2">{n.title}</div>
                  <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
                    {n.repo_full_name && <span className="inline-flex items-center gap-1"><FolderGit2 className="size-3.5" />{n.repo_full_name}</span>}
                    {n.finding_title && <span>Finding: <b className="text-fg">{n.finding_title}</b></span>}
                  </div>
                  {n.description && <p className="mt-1 text-[15px] text-muted line-clamp-2 break-words">{n.description}</p>}
                  {n.link && <span className="mt-1.5 inline-flex items-center gap-1 text-sm font-semibold">{n.finding_id ? "Open finding" : n.link.startsWith("/pulls") ? "Open pull request" : n.link.startsWith("/issues") ? "Open issue" : "Open repository analysis"} <ArrowRight className="size-3.5 transition-transform group-hover:translate-x-0.5" /></span>}
                </button>
                <div className="flex flex-col sm:flex-row items-end sm:items-center gap-1 shrink-0">
                  {n.issue_url && <a href={n.issue_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 rounded-lg border px-2.5 h-8 text-sm font-semibold hover:bg-surface-2 transition-colors"><GitPullRequestArrow className="size-4" /> GitHub issue</a>}
                  {!n.issue_url && n.url && <a href={n.url} target="_blank" rel="noreferrer" onClick={() => !n.read && mark.mutate({ ids: [n.id], read: true })} className="grid place-items-center size-8 rounded-lg text-muted hover:text-fg hover:bg-surface-2" aria-label="Open on GitHub" title="Open on GitHub"><ExternalLink className="size-4" /></a>}
                  <Button size="icon" variant="ghost" className="size-8" onClick={() => mark.mutate({ ids: [n.id], read: !n.read })} aria-label={n.read ? "Mark unread" : "Mark read"} title={n.read ? "Mark unread" : "Mark read"}>
                    {n.read ? <Mail className="size-4" /> : <MailOpen className="size-4" />}
                  </Button>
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
