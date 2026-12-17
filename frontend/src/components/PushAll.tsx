import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldAlert, Upload } from "lucide-react";
import { api } from "@/lib/api";
import { useJob } from "@/lib/hooks";
import { Button, Checkbox, ErrorState, Modal, Notice, ProgressBar, SeverityBadge, useToast } from "./ui";

type Preview = {
  total: number; verified: number; unverified: number; security: number; blocked: number; blocked_repos: string[];
  by_severity: Record<"critical" | "high" | "medium" | "low", number>;
  repos: { repo_id: number; full_name: string; count: number; unverified: number; critical: number; security: number }[];
};
type Result = { created: number; duplicate: number; skipped: number; failed: number; selected: number; errors: string[];
  repos: { full_name: string; created: number; duplicate: number; skipped: number; failed: number }[] };

/** One button: file GitHub issues for every open critical or security finding across all repositories. */
export function PushAllButton({ variant = "primary" }: { variant?: "primary" | "secondary" }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [withUnverified, setWithUnverified] = useState(false);
  const [ack, setAck] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const preview = useQuery({ queryKey: ["push-all"], queryFn: () => api.get<Preview>("/repos/findings/push-all") });
  const job = useJob(jobId, [["push-all"], ["issues"], ["ai-issues"], ["findings"], ["notifications"]]);
  const running = job?.status === "running";
  const result = job?.status === "completed" ? (job.result as Result) : undefined;
  const p = preview.data;
  const toFile = p ? (withUnverified ? p.total : p.verified) : 0;

  const start = useMutation({
    mutationFn: () => api.post<{ job_id: string }>("/repos/findings/push-all", { allow_unverified: withUnverified }),
    onSuccess: (r) => setJobId(r.job_id),
    onError: (e) => toast({ tone: "danger", title: "Could not start", description: (e as Error).message }),
  });
  useEffect(() => {
    if (!result) return;
    qc.invalidateQueries();
    toast({ tone: result.failed ? "danger" : "good", title: `${result.created} issue${result.created === 1 ? "" : "s"} created`,
      description: `${result.duplicate} linked to existing · ${result.skipped} skipped · ${result.failed} failed`,
      action: { label: "View AI-created issues", href: "/issues?view=ai" } });
  }, [job?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  const close = () => { setOpen(false); setAck(false); if (!running) setJobId(null); };
  const label = p ? (p.total ? `Push all critical & security (${p.total})` : "Push all critical & security") : "Push all critical & security";

  return (
    <>
      <Button variant={variant} onClick={() => { preview.refetch(); setOpen(true); }} disabled={running} title="File GitHub issues for every open critical or security finding">
        <Upload className="size-4" /> {running ? "Pushing issues…" : label}
      </Button>
      <Modal open={open} onClose={close} title="Push critical & security findings to GitHub"
        footer={jobId ? <Button onClick={close}>{running ? "Run in background" : "Close"}</Button> : <>
          <Button onClick={close}>Cancel</Button>
          <Button variant="primary" loading={start.isPending} disabled={!toFile || (withUnverified && !!p?.unverified && !ack)} onClick={() => start.mutate()}>
            <Upload className="size-4" /> Create {toFile} issue{toFile === 1 ? "" : "s"}
          </Button>
        </>}>
        <div className="space-y-4 text-[15px]">
          {preview.isError && <ErrorState error={preview.error} />}
          {!p && !preview.isError && <div className="space-y-2"><div className="skeleton h-5 w-1/2 rounded" /><div className="skeleton h-4 w-2/3 rounded" /></div>}

          {p && !jobId && (p.total === 0 ? (
            <Notice tone="good">Every open critical or security finding already has a GitHub issue. Nothing to push.</Notice>
          ) : (
            <>
              <p>Every <b>open</b> finding that is <b>critical</b> or in the <b>security</b> category and has no GitHub issue yet, in every repository you can write to. Each one is re-checked against the latest commit and checked for duplicates first; matching existing issues are linked instead of re-created.</p>
              <div className="flex flex-wrap items-center gap-3">
                {(["critical", "high", "medium", "low"] as const).map((s) => p.by_severity[s] ? <span key={s} className="inline-flex items-center gap-1.5"><SeverityBadge severity={s} /><b className="tabular">{p.by_severity[s]}</b></span> : null)}
                <span className="inline-flex items-center gap-1.5 text-muted"><ShieldAlert className="size-4" /> {p.security} security</span>
              </div>
              <div className="rounded-lg border max-h-56 overflow-auto">
                <table className="w-full text-[15px]">
                  <thead className="bg-surface-2 sticky top-0"><tr className="text-left text-sm text-muted"><th className="px-3 py-2 font-semibold">Repository</th><th className="px-3 py-2 font-semibold text-right">Findings</th><th className="px-3 py-2 font-semibold text-right">Critical</th><th className="px-3 py-2 font-semibold text-right">Security</th></tr></thead>
                  <tbody>{p.repos.map((r) => (
                    <tr key={r.repo_id} className="border-t">
                      <td className="px-3 py-2"><Link to={`/projects/${r.repo_id}?tab=findings`} onClick={close} className="font-semibold hover:underline">{r.full_name}</Link></td>
                      <td className="px-3 py-2 text-right tabular">{r.count}</td><td className="px-3 py-2 text-right tabular">{r.critical}</td><td className="px-3 py-2 text-right tabular">{r.security}</td>
                    </tr>))}
                  </tbody>
                </table>
              </div>
              {p.unverified > 0 && (
                <div className="rounded-lg border p-3 space-y-2">
                  <Checkbox checked={withUnverified} onChange={(v) => { setWithUnverified(v); setAck(false); }} label={<>Also file the <b>{p.unverified}</b> unverified finding{p.unverified === 1 ? "" : "s"}</>} />
                  <p className="text-sm text-muted">{withUnverified ? "These issues are marked “Not independently verified”." : "Left unchecked, they are skipped because their quoted evidence was not found in the code."}</p>
                  {withUnverified && <Checkbox checked={ack} onChange={setAck} label="I reviewed these findings and believe they are genuine problems." />}
                </div>
              )}
              {p.blocked > 0 && <Notice tone="warning">{p.blocked} more finding{p.blocked === 1 ? " is" : "s are"} in repositories that cannot receive issues (archived, issues disabled or no write access): {p.blocked_repos.slice(0, 5).join(", ")}{p.blocked_repos.length > 5 ? "…" : ""}.</Notice>}
              <p className="text-sm text-muted">New critical and security findings are also filed automatically during analysis when automatic issue creation is on (Settings → AI automation).</p>
            </>
          ))}

          {jobId && job && (
            <div className="space-y-3" role="status">
              <div className="flex items-center gap-2"><b>{job.label}</b><span className="ml-auto text-sm text-muted tabular">{running ? `${job.done ?? 0}/${job.total ?? 0}` : job.status === "completed" ? "Done" : "Failed"}</span></div>
              {running && <><ProgressBar value={job.total ? job.progress : null} label={job.label} />{job.message && <div className="text-sm text-muted">{job.message}</div>}</>}
              {job.status === "failed" && <Notice tone="danger">{job.error}</Notice>}
              {result && (
                <>
                  <div className="grid grid-cols-4 gap-2 text-center">
                    {([["Created", result.created], ["Linked", result.duplicate], ["Skipped", result.skipped], ["Failed", result.failed]] as const).map(([l, v]) => (
                      <div key={l} className="rounded-lg border p-2"><div className="text-2xl font-bold tabular">{v}</div><div className="text-sm text-muted">{l}</div></div>))}
                  </div>
                  {result.errors.length > 0 && <ul className="text-sm list-disc pl-5 max-h-32 overflow-auto">{result.errors.slice(0, 10).map((e, i) => <li key={i}>{e}</li>)}</ul>}
                  <Link to="/issues?view=ai" onClick={close} className="inline-block font-semibold underline underline-offset-2">Open AI-created issues</Link>
                </>
              )}
            </div>
          )}
        </div>
      </Modal>
    </>
  );
}
