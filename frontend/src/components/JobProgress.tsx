import { useEffect } from "react";
import { CircleCheck, OctagonAlert } from "lucide-react";
import { useJob } from "@/lib/hooks";
import { cn } from "@/lib/format";
import { Spinner } from "./ui";

/** Inline progress for a background job; reports failure honestly. */
export function JobProgress({ jobId, invalidate = [], className, onDone }: { jobId: string | null; invalidate?: string[][]; className?: string; onDone?: () => void }) {
  const job = useJob(jobId, invalidate);
  const finished = !!job && job.status !== "running";
  useEffect(() => {
    if (finished) onDone?.();
  }, [finished]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!jobId || !job) return null;
  const pct = Math.round((job.progress || 0) * 100);
  const result = job.result as { errors?: string[]; failed?: number; status?: string } | undefined;
  const warn = job.status === "completed" && ((result?.errors?.length ?? 0) > 0 || result?.status === "partial");
  return (
    <div className={cn("rounded-lg border bg-surface p-3 text-sm", className)} role="status">
      <div className="flex items-center gap-2">
        {job.status === "running" && <Spinner />}
        {job.status === "completed" && !warn && <CircleCheck className="size-4 text-good" />}
        {(job.status === "failed" || job.status === "cancelled" || warn) && <OctagonAlert className={cn("size-4", warn ? "text-warning" : "text-critical")} />}
        <span className="font-medium">{job.label}</span>
        <span className="ml-auto text-sm text-muted tabular">
          {job.status === "running" ? `${pct}%` : job.status === "completed" ? (warn ? "Completed with errors" : "Completed") : job.status === "failed" ? "Failed" : "Cancelled"}
        </span>
      </div>
      {job.status === "running" && (
        <>
          <div className="mt-2 h-1 rounded-full bg-surface-2 overflow-hidden">
            <div className="h-full bg-accent transition-all" style={{ width: `${Math.max(3, pct)}%` }} />
          </div>
          {job.message && <div className="mt-1.5 text-sm text-muted truncate">{job.message}</div>}
        </>
      )}
      {job.status === "failed" && job.error && <div className="mt-1.5 text-sm text-critical break-words">{job.error}</div>}
      {warn && result?.errors && (
        <ul className="mt-1.5 text-sm text-muted list-disc pl-4 max-h-28 overflow-auto">
          {result.errors.slice(0, 8).map((e, i) => <li key={i}>{e}</li>)}
        </ul>
      )}
    </div>
  );
}
