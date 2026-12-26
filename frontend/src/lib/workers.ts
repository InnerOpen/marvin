// Settings → Workers: the queue of heavy jobs and what is watching it, read from the workspace's own records.
//   `job`       one task: kind, args, status (queued → claimed → running → done / failed), result, log, claimed_at
//   `job-kind`  which image and mode runs a kind, and how long it may take (timeout_seconds)
//   `worker`    a dispatcher's or runner's heartbeat: it rewrites `last_seen` every minute or so, and says which kinds it can do (`kinds`,
//               each with its contract: what it takes, accepts, produces and needs), whether it is idle or busy, and what it needs to run
// This only turns those records into what the page shows; it holds no state of its own.

/** The record types workers need; core's "Workers" blueprints add them (services/blueprints/workers.py). */
export const WORKER_TYPES = ["job", "job-kind", "worker"] as const;

/** The fields of each that this page and the workers read and write. A type with the right name but not these is something else. */
export const WORKER_FIELDS: Record<(typeof WORKER_TYPES)[number], string[]> = {
  job: ["kind", "args", "status", "result", "log"],
  "job-kind": ["kind", "mode", "image", "timeout_seconds"],
  worker: ["role", "host", "last_seen", "kinds"],
};

export interface TypeShape {
  slug: string;
  schemaJson?: Record<string, unknown>;
}

const fieldKeys = (t: TypeShape): string[] =>
  ((t.schemaJson?.fields as { key?: string }[] | undefined) ?? []).map((f) => f.key ?? "");

/** The record types this workspace lacks (by slug), and the ones it has under the same name but without the fields workers need. */
export function workerSetup(types: TypeShape[]): { missing: string[]; misfit: { slug: string; lacks: string[] }[] } {
  const missing: string[] = [];
  const misfit: { slug: string; lacks: string[] }[] = [];
  for (const slug of WORKER_TYPES) {
    const found = types.find((t) => t.slug === slug);
    if (!found) {
      missing.push(slug);
      continue;
    }
    const have = fieldKeys(found);
    const lacks = WORKER_FIELDS[slug].filter((key) => !have.includes(key));
    if (lacks.length) misfit.push({ slug, lacks });
  }
  return { missing, misfit };
}

export interface RecordRow {
  id: string;
  slug: string;
  title: string;
  createdAt?: string | null;
  dataJson?: Record<string, unknown> | null;
}

export const STATUSES = ["queued", "claimed", "running", "done", "failed"] as const;
export type JobStatus = (typeof STATUSES)[number];

const DEFAULT_TIMEOUT_SECONDS = 3600;
const GRACE_SECONDS = 120; // the dispatcher's own allowance before it fails a silent job
export const SEEN_RECENTLY_SECONDS = 180; // a dispatcher beats about every minute; three minutes of quiet is trouble

const field = (row: RecordRow, key: string): unknown => row.dataJson?.[key];
const text = (v: unknown): string => (typeof v === "string" ? v : "");
const seconds = (iso: unknown, now: number): number | null => {
  const t = typeof iso === "string" ? Date.parse(iso) : NaN;
  return Number.isNaN(t) ? null : Math.max(0, Math.round((now - t) / 1000));
};

export interface JobView {
  id: string;
  title: string;
  kind: string;
  status: string;
  log: string;
  /** where the finished work can be opened or played, when the job's result holds a link */
  resultUrl: string;
  queuedAgo: number | null;
  /** claimed or running for longer than its kind allows: the dispatcher is about to fail it, or has not noticed */
  stuck: boolean;
  /** queued, and nothing registered for its kind: it will fail as soon as a dispatcher looks */
  unknownKind: boolean;
}

export interface WorkerView {
  /** the heartbeat record's id, so a worker that stopped can be removed from the page */
  id: string;
  name: string;
  role: string;
  lastSeenAgo: number | null;
  healthy: boolean;
  status: string;
  currentJob: string;
  modes: string;
  tags: string;
  kinds: string[];
  jobsDone: number | null;
  /** which image the worker says it runs (WORKER_IMAGE, WORKER_VERSION, WORKER_REVISION in its heartbeat): empty for an older worker or one that was not told */
  image: string;
  version: string;
  revision: string;
  /** what it says about itself, as label and value for the page's "Details": the machine (CPU, load, memory, disk), when it started, jobs done.
   *  Empty for an older worker that does not report them. */
  details: { label: string; value: string }[];
}

export interface Capability {
  kind: string;
  description: string;
  inputs: { name: string; type: string; required: boolean; description: string; accepts: string[] }[];
  accepts: string[];
  produces: string[];
  needs: string[];
  /** the live workers that offer it (a runner that has it, or a dispatcher that can launch it) */
  offeredBy: string[];
}

export interface WorkersView {
  counts: Record<string, number>;
  jobs: JobView[];
  kinds: { kind: string; mode: string; image: string; url: string; timeoutSeconds: number; notes: string }[];
  workers: WorkerView[];
  /** the same workers, grouped by the image and release they run */
  groups: WorkerGroup[];
  /** every kind any worker offers or any job-kind record names, with its contract and who can do it now */
  capabilities: Capability[];
  /** what to tell the person at the top: nothing running, jobs waiting with no one to start them, jobs stuck */
  warnings: string[];
}

export function summarize(jobs: RecordRow[], kindRows: RecordRow[], workers: RecordRow[], now: number = Date.now()): WorkersView {
  const kinds = kindRows.map((row) => ({
    kind: text(field(row, "kind")),
    mode: text(field(row, "mode")) || "kubernetes",
    image: text(field(row, "image")),
    url: text(field(row, "url")),
    timeoutSeconds: Number(field(row, "timeout_seconds")) || DEFAULT_TIMEOUT_SECONDS,
    notes: text(field(row, "notes")),
  }));
  const allowed = new Map(kinds.map((k) => [k.kind, k.timeoutSeconds]));

  // A runner announces the kinds it does in its heartbeat and writes no job-kind record for them, so a kind a worker seen lately offers is known too.
  const advertised = new Set<string>();
  for (const row of workers) {
    const raw = field(row, "kinds");
    const ago = seconds(field(row, "last_seen"), now);
    if (Array.isArray(raw) && ago !== null && ago <= SEEN_RECENTLY_SECONDS) for (const k of raw) if (typeof k === "object" && k !== null && text((k as Record<string, unknown>).kind)) advertised.add(text((k as Record<string, unknown>).kind));
  }

  const jobViews: JobView[] = jobs.map((row) => {
    const kind = text(field(row, "kind"));
    const status = text(field(row, "status")) || "queued";
    const sinceClaim = seconds(field(row, "claimed_at"), now);
    const limit = (allowed.get(kind) ?? DEFAULT_TIMEOUT_SECONDS) + GRACE_SECONDS;
    return {
      id: row.id,
      title: row.title,
      kind,
      status,
      log: text(field(row, "log")),
      resultUrl: /^https?:\/\//.test(text(field(row, "url"))) ? text(field(row, "url")) : "",
      queuedAgo: seconds(row.createdAt, now),
      stuck: (status === "claimed" || status === "running") && sinceClaim !== null && sinceClaim > limit,
      unknownKind: status === "queued" && !allowed.has(kind) && !advertised.has(kind),
    };
  });

  const counts: Record<string, number> = Object.fromEntries(STATUSES.map((s) => [s, 0]));
  for (const job of jobViews) counts[job.status] = (counts[job.status] ?? 0) + 1;

  const list = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
  const offered = (row: RecordRow): Record<string, unknown>[] => {
    const raw = field(row, "kinds");
    return Array.isArray(raw) ? raw.filter((k): k is Record<string, unknown> => typeof k === "object" && k !== null) : [];
  };
  const workerViews: WorkerView[] = workers
    .map((row) => {
      const ago = seconds(field(row, "last_seen"), now);
      const done = field(row, "jobs_done") ?? field(row, "jobs_started");
      return {
        id: row.id,
        name: text(field(row, "host")) || row.title,
        role: text(field(row, "role")) || "worker",
        lastSeenAgo: ago,
        healthy: ago !== null && ago <= SEEN_RECENTLY_SECONDS,
        status: text(field(row, "status")) || "idle",
        currentJob: text(field(row, "current_job")),
        modes: text(field(row, "modes")),
        tags: text(field(row, "tags")),
        kinds: offered(row).map((k) => text(k.kind)).filter(Boolean),
        jobsDone: typeof done === "number" ? done : null,
        image: text(field(row, "image")),
        version: text(field(row, "version")),
        revision: text(field(row, "revision")),
        details: workerDetails(row, now),
      };
    })
    .sort((a, b) => (a.lastSeenAgo ?? Infinity) - (b.lastSeenAgo ?? Infinity));

  // A kind's contract is whatever a worker advertised; a job-kind record no worker has advertised still lists, with nobody offering it.
  const contracts = new Map<string, Record<string, unknown>>();
  for (const row of workers) for (const k of offered(row)) if (text(k.kind) && !contracts.has(text(k.kind))) contracts.set(text(k.kind), k);
  const names = new Set<string>([...contracts.keys(), ...kinds.map((k) => k.kind).filter(Boolean)]);
  const capabilities: Capability[] = [...names].sort().map((kind) => {
    const c = contracts.get(kind) ?? {};
    const inputs = typeof c.inputs === "object" && c.inputs !== null ? Object.entries(c.inputs as Record<string, Record<string, unknown>>) : [];
    return {
      kind,
      description: text(c.description),
      inputs: inputs.map(([name, spec]) => ({ name, type: text(spec?.type) || "string", required: spec?.required !== false, description: text(spec?.description), accepts: list(spec?.accepts) })),
      accepts: list(c.accepts),
      produces: list(c.produces),
      needs: list(c.needs),
      offeredBy: workerViews.filter((w) => w.healthy && w.kinds.includes(kind)).map((w) => w.name),
    };
  });

  const warnings: string[] = [];
  const live = workerViews.filter((w) => w.healthy);
  if (!workerViews.length) warnings.push("No dispatcher or runner has reported yet. Start one with `python -m marvin_worker work` (a runner) or `dispatch` (see the marvin-worker README).");
  else if (!live.length && counts.queued > 0) warnings.push(`${counts.queued} job${counts.queued === 1 ? " is" : "s are"} queued and no worker has reported in the last ${SEEN_RECENTLY_SECONDS / 60} minutes. Nothing will start them until one is running.`);
  // A live worker that has not advertised its kinds (an older dispatcher) might offer anything: only say a kind is uncovered when every live worker has listed its own.
  if (live.length && live.every((w) => w.kinds.length > 0)) {
    const offeredNow = new Set(live.flatMap((w) => w.kinds));
    const waiting = new Map<string, number>();
    for (const job of jobViews) if (job.status === "queued" && job.kind && !job.unknownKind && !offeredNow.has(job.kind)) waiting.set(job.kind, (waiting.get(job.kind) ?? 0) + 1);
    for (const [kind, n] of waiting) warnings.push(`${n} queued job${n === 1 ? " asks" : "s ask"} for ${kind}, and no running worker offers it.`);
  }
  const stuck = jobViews.filter((j) => j.stuck).length;
  if (stuck) warnings.push(`${stuck} job${stuck === 1 ? " has" : "s have"} run past the time allowed without an outcome.`);
  const unknown = jobViews.filter((j) => j.unknownKind).length;
  if (unknown) warnings.push(`${unknown} queued job${unknown === 1 ? " asks" : "s ask"} for a kind nobody registered: add a job kind for it.`);

  return { counts, jobs: jobViews, kinds, workers: workerViews, groups: groupByImage(workerViews), capabilities, warnings };
}

/** How many things on the Workers page need a look, for the count on the Settings tab: jobs that failed in the last day, jobs past
 *  their time, jobs asking for a kind nobody registered, and queued jobs when workers have reported before but none is running now.
 *  Nothing counts in a workspace that has never used workers (no jobs, no worker records). */
export function needsLook(view: WorkersView, withinSeconds: number = 86400): number {
  const failed = view.jobs.filter((j) => j.status === "failed" && (j.queuedAgo ?? Infinity) <= withinSeconds).length;
  const stuck = view.jobs.filter((j) => j.stuck).length;
  const unknown = view.jobs.filter((j) => j.unknownKind).length;
  const unattended = view.workers.length > 0 && !view.workers.some((w) => w.healthy) ? (view.counts.queued ?? 0) : 0;
  return failed + stuck + unknown + unattended;
}

/** The workers that run one image and release (e.g. `screenplay-studio-worker:v35.1`), shown together under it. */
export interface WorkerGroup {
  /** `image:version`; empty for the workers that did not say which image they run */
  key: string;
  title: string;
  /** the distinct builds (commits) among its workers: one means they all run the same build */
  revisions: string[];
  workers: WorkerView[];
  running: number;
  /** other releases of the same image that are running too, so a mixed fleet shows */
  alsoRunning: string[];
}

export const NO_IMAGE_TITLE = "Image not reported";

/** Group workers by the image and release they report. Known images first, by name, then the ones that did not say. A group notes the other
 *  releases of its image that are running elsewhere (an update half done). */
export function groupByImage(workers: WorkerView[]): WorkerGroup[] {
  const byKey = new Map<string, WorkerView[]>();
  for (const w of workers) {
    const name = w.image || "";
    const key = name || w.version ? (name ? (w.version ? `${name}:${w.version}` : name) : w.version) : "";
    byKey.set(key, [...(byKey.get(key) ?? []), w]);
  }
  const groups: WorkerGroup[] = [...byKey.entries()].map(([key, members]) => ({
    key,
    title: key || NO_IMAGE_TITLE,
    revisions: [...new Set(members.map((w) => w.revision).filter(Boolean))].sort(),
    workers: members,
    running: members.filter((w) => w.healthy).length,
    alsoRunning: [],
  }));
  const imageOf = (g: WorkerGroup) => g.workers[0].image || "";
  for (const g of groups) {
    if (!g.key || !imageOf(g)) continue;
    g.alsoRunning = groups.filter((o) => o !== g && o.key && imageOf(o) === imageOf(g) && o.running > 0).map((o) => o.workers[0].version || o.key).sort();
  }
  return groups.sort((a, b) => (a.key === "" ? 1 : 0) - (b.key === "" ? 1 : 0) || a.title.localeCompare(b.title));
}

/** "5 s", "3 min", "2 h", "4 d": how long ago, short. */
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const gigabytes = (mb: number): string => `${(mb / 1024).toFixed(mb >= 10240 ? 0 : 1)} GB`;

/** A length of time as the page says it: 90 s, 12 min, 3 h, 2 d (the same steps as `ago`). */
export function span(secs: number | null): string {
  if (secs === null) return "";
  if (secs < 90) return `${secs} s`;
  if (secs < 5400) return `${Math.round(secs / 60)} min`;
  if (secs < 129600) return `${Math.round(secs / 3600)} h`;
  return `${Math.round(secs / 86400)} d`;
}

/**
 * What a worker says about itself, for the page's expandable "Details": the `machine` object of its heartbeat (hostname, cpus, cpu_limit,
 * load1/5/15, mem_total_mb, mem_used_mb, disk_free_gb, disk_total_gb, models_free_gb, host_uptime_s, os, arch, python, worker_lib: every
 * key optional) plus when it started and how many jobs it has done. A worker that does not report a thing simply has no line for it.
 */
export function workerDetails(row: RecordRow, now: number): { label: string; value: string }[] {
  const raw = field(row, "machine");
  const m: Record<string, unknown> = typeof raw === "object" && raw !== null && !Array.isArray(raw) ? (raw as Record<string, unknown>) : {};
  const out: { label: string; value: string }[] = [];
  const add = (label: string, value: string) => {
    if (value) out.push({ label, value });
  };
  const cpus = num(m.cpus);
  const limit = num(m.cpu_limit);
  const load1 = num(m.load1);
  const load5 = num(m.load5);
  const load15 = num(m.load15);
  const loads = [load1, load5, load15].filter((n): n is number => n !== null).map((n) => n.toFixed(2));
  add("Machine", [text(m.hostname), [text(m.os), text(m.arch)].filter(Boolean).join(" ")].filter(Boolean).join(" · "));
  add("CPU", [cpus !== null ? `${cpus} ${cpus === 1 ? "core" : "cores"}${limit !== null ? ` (limited to ${limit})` : ""}` : "", loads.length ? `load ${loads.join(" / ")}` : ""].filter(Boolean).join(" · "));
  const total = num(m.mem_total_mb);
  const used = num(m.mem_used_mb);
  add("Memory", total !== null ? (used !== null ? `${gigabytes(used)} of ${gigabytes(total)} used` : gigabytes(total)) : "");
  const free = num(m.disk_free_gb);
  const diskTotal = num(m.disk_total_gb);
  add("Disk", free !== null ? `${free.toFixed(1)} GB free${diskTotal !== null ? ` of ${diskTotal.toFixed(1)} GB` : ""}` : "");
  const models = num(m.models_free_gb);
  add("Models volume", models !== null ? `${models.toFixed(1)} GB free` : "");
  add("Machine up", span(num(m.host_uptime_s)));
  add("Python", text(m.python));
  const started = seconds(field(row, "started_at"), now);
  add("Worker started", started !== null ? `${span(started)} ago` : "");
  const done = num(field(row, "jobs_done")) ?? num(field(row, "jobs_started"));
  add("Jobs done", done !== null ? String(done) : "");
  return out;
}

/** What the page shows about the token a worker runs on. */
export interface WorkerToken {
  id: string;
  /** active: it works; revoked or disabled: the worker is being refused */
  state: "active" | "revoked" | "disabled";
  /** the most it may act as ("Editor"), or "" when it has no cap */
  cap: string;
  lastUsedAgo: number | null;
}

const CAP_WORDS: Record<string, string> = { OWNER: "Owner", ADMIN: "Admin", EDITOR: "Editor", AUTHOR: "Author", VIEWER: "Viewer" };

/**
 * The token of the viewer's own that a worker runs on: pinned to this workspace and named like the worker, which is how "Add a worker"
 * makes them. A worker started some other way (someone else's token, an unpinned one) has none here, so the page can only say so. An
 * active token wins over a revoked one of the same name; among equals, the most recently made.
 */
export function tokenFor(
  workerName: string,
  tokens: { id: string; name: string; groupId?: string | null; enabled?: boolean; revokedAt?: string | null; lastUsedAt?: string | null; createdAt?: string | null; roleCap?: string | null }[],
  workspaceId: string,
  now: number,
): WorkerToken | null {
  const mine = tokens.filter((t) => t.name === workerName && t.groupId && t.groupId === workspaceId);
  if (mine.length === 0) return null;
  const rank = (t: (typeof mine)[number]) => (t.revokedAt ? 0 : t.enabled === false ? 1 : 2);
  const best = [...mine].sort((a, b) => rank(b) - rank(a) || Date.parse(b.createdAt ?? "") - Date.parse(a.createdAt ?? "") || 0)[0];
  return {
    id: best.id,
    state: best.revokedAt ? "revoked" : best.enabled === false ? "disabled" : "active",
    cap: CAP_WORDS[best.roleCap ?? ""] ?? "",
    lastUsedAgo: seconds(best.lastUsedAt, now),
  };
}

/** The address of a kind's description in "What they can do", so a worker's kind pill can link to it: `kind-` and the kind, lower case, anything but letters and digits as a hyphen. */
export function kindAnchor(kind: string): string {
  return `kind-${kind.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "")}`;
}

export function ago(secs: number | null): string {
  if (secs === null) return "never";
  if (secs < 90) return `${secs} s`;
  if (secs < 5400) return `${Math.round(secs / 60)} min`;
  if (secs < 129600) return `${Math.round(secs / 3600)} h`;
  return `${Math.round(secs / 86400)} d`;
}
