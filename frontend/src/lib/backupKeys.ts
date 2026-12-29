// The workspace's own backup keys (Settings > Backups): the public keys its bundles are encrypted to, and making a key pair in the browser.
// Only public keys ever go to Marvin. The private key made here lives on the page until the owner has copied or downloaded it.

export const MAX_KEYS = 10;

export interface BackupKey {
  key: string;
  label: string;
  kind?: string | null;
  fingerprint?: string;
}

export interface BackupKeyState {
  recipients: BackupKey[];
  includePlatformKey: boolean;
  platformKeyAvailable: boolean;
  /** Which recovery key(s) the platform would add: fingerprints, never the keys. */
  platformKeys?: { fingerprint: string; kind: string | null }[];
  encrypted: boolean;
}

/** A new age key pair, made here in the browser: the private identity (`AGE-SECRET-KEY-1...`) and its public recipient (`age1...`).
 *  The standard X25519 kind on purpose: the library's default key is a post-quantum hybrid (`age1pq1...`) that the server's age (pyrage 1.4.0)
 *  refuses to encrypt to. X25519 is not post-quantum (the library marks it deprecated for that reason): switch when the server can use the
 *  hybrid kind. */
export async function makeKeyPair(): Promise<{ identity: string; recipient: string }> {
  const age = await import("age-encryption");
  // eslint-disable-next-line @typescript-eslint/no-deprecated
  const identity = await age.generateX25519Identity();
  const recipient = await age.identityToRecipient(identity);
  return { identity, recipient };
}

/** What `age-keygen` writes, so any age tool opens it: a comment with the time, a comment with the public key, then the private key. */
export function identityFileText(identity: string, recipient: string, now: Date = new Date()): string {
  return `# created: ${now.toISOString()}\n# public key: ${recipient}\n${identity}\n`;
}

export function identityFilename(workspaceName: string): string {
  const slug = workspaceName.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "workspace";
  return `marvin-backup-identity-${slug}.txt`;
}

/** A quick check before sending; the server checks properly. Returns what is wrong, or null. */
export function keyProblem(text: string): string | null {
  const key = text.trim();
  if (!key) return "Paste a public key first.";
  if (/AGE-SECRET-KEY-|PRIVATE KEY/i.test(key)) return "That is a private key. Paste the public key: the one that starts age1, or an SSH .pub line.";
  if (!/^(age1[0-9a-z]+|ssh-ed25519 \S+|ssh-rsa \S+)/.test(key)) return "Paste an age key (age1...) or an SSH public key (ssh-ed25519 ... or ssh-rsa ...).";
  return null;
}

/** The list with one more key (one line, trimmed); the same key twice is one. Throws when it would pass MAX_KEYS. */
export function withKey(list: BackupKey[], key: string, label: string): BackupKey[] {
  const clean = key.trim().replace(/\s+/g, " ");
  if (list.some((k) => k.key === clean)) return list;
  if (list.length >= MAX_KEYS) throw new Error(`At most ${MAX_KEYS} keys.`);
  return [...list, { key: clean, label: label.trim().replace(/\s+/g, " ").slice(0, 60) }];
}

export function withoutKey(list: BackupKey[], key: string): BackupKey[] {
  return list.filter((k) => k.key !== key);
}

/** The body of PUT /api/platform/workspace/backup-encryption. */
export function saveBody(list: BackupKey[], includePlatformKey: boolean) {
  return { recipients: list.map(({ key, label }) => ({ key, label })), includePlatformKey };
}

/** "Recovery key: <fingerprint>." for the platform's key(s), or an empty string when there are none. */
export function platformKeyText(keys: { fingerprint: string }[] | undefined): string {
  return keys?.length ? `Recovery key: ${keys.map((k) => k.fingerprint).join(", ")}.` : "";
}

/** A key shortened for a list: the label if there is one, else the fingerprint. */
export function keyTitle(k: BackupKey): string {
  return k.label || k.fingerprint || `${k.key.slice(0, 12)}...`;
}
