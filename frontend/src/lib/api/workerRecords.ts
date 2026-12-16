/**
 * The workspace's own `job`, `job-kind` and `worker` records (lib/workers.ts), read through the entries query.
 * Throws when the read fails: the caller says "could not load" rather than showing an empty queue.
 */

import type { RecordRow } from "../workers";
import { fetchApi } from "./client";

export async function findRecords(authToken: string | undefined, spec: Record<string, unknown>, limit: number): Promise<RecordRow[]> {
  const found = await fetchApi<{ entries: RecordRow[] }>(
    "/api/platform/entries/query",
    { method: "POST", body: JSON.stringify({ spec, limit }) },
    authToken,
  );
  return found.entries ?? [];
}

/** The three reads behind the Workers page and the Settings tab's badge: the 40 newest jobs, the kinds, the workers. */
export const readWorkerRecords = (authToken: string | undefined): Promise<[RecordRow[], RecordRow[], RecordRow[]]> =>
  Promise.all([
    findRecords(authToken, { entry_type: "job", sort: { by: "created_at", direction: "desc" } }, 40),
    findRecords(authToken, { entry_type: "job-kind" }, 100),
    findRecords(authToken, { entry_type: "worker" }, 20),
  ]);
