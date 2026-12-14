// How an AI execution's status reads on Settings → AI executions: the row's colour and the filter buttons agree.

/** "running" covers everything not finished: queued, running, and waiting for an approval. */
export function statusGroup(status: string): "success" | "failed" | "running" | "none" {
  if (status === "completed") return "success";
  if (status === "failed") return "failed";
  if (status === "running" || status === "pending" || status === "awaiting_approval") return "running";
  return "none";
}

/** Whether a row shows under a filter button (`all`, `completed`, `failed`, `running`). */
export const matchesStatusFilter = (status: string, filter: string): boolean =>
  filter === "all" || (filter === "running" ? statusGroup(status) === "running" : status === filter);
