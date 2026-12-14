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
