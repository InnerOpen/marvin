/**
 * The About card's update line. The API's `versionLatest` is a release tag, or "unknown" when the release check could
 * not read one (offline, or an answer that was not a release). Only a version-looking tag may say "Up to date" or
 * "Update available"; anything else is "could not check", never a claim that the install is current. Pure, so it is testable.
 */

export interface UpdateStatus {
  kind: "current" | "available" | "unknown";
  label: string;
}

const UNKNOWN_LABEL = "Could not check for updates";
const VERSION_TAG = /^v?\d/;
const stripV = (v: string) => v.replace(/^v/, "");

export function updateStatus(version: string, versionLatest: string | null | undefined): UpdateStatus {
  const latest = (versionLatest ?? "").trim();
  if (!VERSION_TAG.test(latest)) {
    // "unknown" is the API's own word for "no answer"; any other text is a reason the check gave.
    const reason = latest && latest !== "unknown" ? `: ${latest}` : "";
    return { kind: "unknown", label: `${UNKNOWN_LABEL}${reason}` };
  }
  if (stripV(latest) !== stripV(version)) return { kind: "available", label: `Update available: ${latest}` };
  return { kind: "current", label: "Up to date" };
}
