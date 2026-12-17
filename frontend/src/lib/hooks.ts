import { useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import type { Job, Status } from "./types";

export function useStatus() {
  return useQuery({
    queryKey: ["status"],
    queryFn: () => api.get<Status>("/status"),
    refetchInterval: (q) => ((q.state.data?.jobs?.length ?? 0) > 0 ? 2500 : 20000),
  });
}

/** Poll a background job; when it finishes, invalidate the given query keys. */
export function useJob(jobId: string | null | undefined, invalidate: string[][] = []) {
  const qc = useQueryClient();
  const done = useRef<string | null>(null);
  const q = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => api.get<Job>(`/jobs/${jobId}`),
    enabled: !!jobId,
    refetchInterval: (query) => (query.state.data && query.state.data.status !== "running" ? false : 1500),
  });
  useEffect(() => {
    const s = q.data?.status;
    if (jobId && s && s !== "running" && done.current !== jobId) {
      done.current = jobId;
      for (const key of [...invalidate, ["status"]]) qc.invalidateQueries({ queryKey: key });
    }
  }, [q.data?.status, jobId]); // eslint-disable-line react-hooks/exhaustive-deps
  return q.data;
}
