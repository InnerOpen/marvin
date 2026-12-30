/** Saving a form without leaving it: a refusal is shown where the person is, with what they typed still on the page, instead of a page of raw JSON. */

/** The words to show for a save the server refused. The page's own route answers `{"error": "..."}`, and when the API refused, that text carries the
 *  API's reason after its first line (`{"detail": "Invalid field settings: Field 'x': ..."}`); that reason is what is shown. */
export function saveMessage(status: number, text: string): string {
  let message = "";
  try {
    const body = JSON.parse(text) as { error?: unknown; detail?: unknown };
    message = typeof body.error === "string" ? body.error : typeof body.detail === "string" ? body.detail : "";
  } catch {
    message = "";
  }
  const brace = message.indexOf("\n{");
  if (brace >= 0) {
    try {
      const api = JSON.parse(message.slice(brace + 1)) as { detail?: unknown };
      if (typeof api.detail === "string") return api.detail;
      if (Array.isArray(api.detail)) {
        const lines = api.detail.map((item) => (item && typeof item === "object" && "msg" in item ? String((item as { msg: unknown }).msg) : "")).filter(Boolean);
        if (lines.length) return lines.join("; ");
      }
    } catch {
      // the text after the first line was not the API's JSON: show the message as it came
    }
  }
  return message || `The save did not go through (${status}). Nothing was saved.`;
}

/** Send the form as it stands. A save that redirects goes where it points; a refusal is written into `banner` (shown, scrolled to) and the page, with
 *  what was typed, stays as it is. The submit buttons are off while the request is out. */
export async function saveInPlace(form: HTMLFormElement, banner: HTMLElement): Promise<void> {
  const buttons = [...form.querySelectorAll<HTMLButtonElement>('button[type="submit"]')];
  buttons.forEach((button) => (button.disabled = true));
  banner.hidden = true;
  try {
    const response = await fetch(form.action, { method: "POST", body: new FormData(form), credentials: "same-origin", redirect: "follow" });
    if (response.redirected) {
      window.location.assign(response.url);
      return;
    }
    banner.textContent = saveMessage(response.status, await response.text());
  } catch {
    banner.textContent = "The server could not be reached. Nothing was saved.";
  }
  banner.hidden = false;
  banner.scrollIntoView({ block: "center", behavior: "smooth" });
  buttons.forEach((button) => (button.disabled = false));
}
