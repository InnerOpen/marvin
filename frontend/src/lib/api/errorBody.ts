// What a failed API answer says. Its own module so `npm test` can load it (client.ts reads the Astro environment).

/**
 * The error answer's body: the parsed JSON when it says it is JSON, else its text. A body is read once (a second
 * read throws), so a JSON answer that was cut off is still readable as the text that arrived.
 */
export async function readErrorBody(response: Response): Promise<unknown> {
  let text: string;
  try {
    text = await response.text();
  } catch {
    return `Failed to parse error response (${response.status})`;
  }
  if (!response.headers.get("content-type")?.includes("application/json")) return text;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

/** The parsed JSON body of a failed API call: fetchApi keeps it as an object, the SDK as a string. */
export function parsedErrorBody(error: unknown): unknown {
  const e = error as { responseBody?: unknown; body?: unknown } | null;
  const raw = e?.responseBody ?? e?.body;
  if (typeof raw !== "string") return raw;
  try {
    return JSON.parse(raw);
  } catch {
    return undefined;
  }
}
