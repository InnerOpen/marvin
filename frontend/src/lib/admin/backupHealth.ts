/**
 * Formatting for Admin → Backup health: badges, sizes, durations and "how long ago" — pure, so it is
 * tested with node --test (backupHealth.test.mjs).
 */

import type { Tone } from "../alerts.ts";

export type { Tone };

const STATE: Record<string, { label: string; tone: Tone }> = {
  ok: { label: "OK", tone: "ok" },
  partial: { label: "Partial", tone: "warn" },
  failed: { label: "Failed", tone: "err" },
  missed: { label: "Missed", tone: "err" },
  overdue: { label: "Overdue", tone: "err" },
  unknown: { label: "No schedule", tone: "muted" },
};

/** The badge for a target state or a run status. */
export function stateBadge(state: string): { label: string; tone: Tone } {
  return STATE[state] ?? { label: state, tone: "muted" };
}

/** 8.7 s, 4 min 05 s, 1 h 02 min. */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 59.95) return `${seconds.toFixed(1)} s`;
  const whole = Math.round(seconds); // first, or 119.6 reads "1 min 60 s"
  const m = Math.floor(whole / 60);
  if (m < 60) return `${m} min ${String(whole % 60).padStart(2, "0")} s`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

/** "every hour", "every 24 h", "every 15 min". */
export function formatInterval(seconds: number | null | undefined): string {
  if (!seconds) return "—";
  if (seconds === 3600) return "every hour";
  if (seconds % 3600 === 0) return `every ${seconds / 3600} h`;
  if (seconds < 3600) return `every ${Math.round(seconds / 60)} min`;
  return `every ${(seconds / 3600).toFixed(1)} h`;
}

/** How a target's backups are encrypted, from the setting its last run recorded: "age, 2 recipient(s) (<the keys' fingerprints>)", "None (stored
 *  unencrypted)", or "—" when no run has said (a run from before encryption existed). */
export function formatEncryption(settings: Record<string, string> | null | undefined): string {
  const value = settings?.encryption;
  if (!value) return "—";
  if (value === "none") return "None (stored unencrypted)";
  return settings?.encryptionKeys ? `${value} (${settings.encryptionKeys})` : value;
}

/** Whether the key the backend adds to a workspace's own bundles (its recovery key) is one this target's job also encrypts to, so the same
 *  private key opens both. Null when there is nothing to say: no recovery key on the backend, or this target is not encrypted. */
export function recoveryKeyNote(recoveryKeys: string[] | null | undefined, settings: Record<string, string> | null | undefined): string | null {
  const jobKeys = (settings?.encryptionKeys ?? "").split(",").map((k) => k.trim()).filter(Boolean);
  if (!recoveryKeys?.length || !jobKeys.length) return null;
  return recoveryKeys.every((k) => jobKeys.includes(k))
    ? "The backend's recovery key is one of these, so the same private key opens a workspace's own bundles too."
    : "The backend's recovery key is not one of these: a workspace's own bundles would need a different private key.";
}

/** 48 hourly · 30 daily · 8 weekly; a count that is off (0) or wasn't recorded is left out. */
export function formatRetention(t: {
  keepHourly: number | null;
  keepDaily: number | null;
  keepWeekly: number | null;
}): string {
  const parts = [
    [t.keepHourly, "hourly"],
    [t.keepDaily, "daily"],
    [t.keepWeekly, "weekly"],
  ]
    .filter(([n]) => n !== null && n !== undefined && n !== 0)
    .map(([n, label]) => `${n} ${label}`);
  return parts.length ? parts.join(" · ") : "—";
}

/** Schedule and zone for people: "0 * * * * (America/New_York)". */
export function formatSchedule(schedule: string | null, timeZone: string | null): string {
  if (!schedule) return "—";
  return timeZone ? `${schedule} (${timeZone})` : `${schedule} (UTC)`;
}
