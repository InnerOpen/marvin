import type { APIRoute } from "astro";
import { ApiRequestError, fetchApi, getAuthToken } from "./client";

/**
 * Replace one of an entry type's lists (the sections of its settings page). Takes `{ [key]: [...] }` and answers it as
 * stored. The server checks it; its answer (e.g. 400 "Invalid templates: …") comes back with its status as `{ error }`
 * for the page to show. Called with fetchApi: the pinned SDK has no such fields yet.
 */
export function entryTypeListRoute(key: "presets" | "templates", field: "picturePresetsJson" | "templatesJson", plural: string): APIRoute {
  return async ({ params, request, cookies }) => {
    const json = (body: unknown, status = 200) =>
      new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    try {
      const { id } = params;
      if (!id) return json({ error: "Entry type ID required" }, 400);
      const authToken = getAuthToken(cookies);
      if (!authToken) return json({ error: "Please log in again." }, 401);

      const body = await request.json().catch(() => null);
      if (!Array.isArray(body?.[key])) return json({ error: `Expected { ${key}: [...] }` }, 400);

      const saved = await fetchApi<Partial<Record<typeof field, unknown[] | null>>>(
        `/api/platform/entry-types/${encodeURIComponent(id)}`,
        { method: "PATCH", body: JSON.stringify({ [field]: body[key] }) },
        authToken,
      );
      return json({ [key]: saved?.[field] ?? [] });
    } catch (error) {
      if (error instanceof ApiRequestError) return json({ error: error.message }, error.status);
      console.error(`[entry-types/${plural}] Error:`, error);
      return json({ error: error instanceof Error ? error.message : `The ${plural} could not be saved.` }, 500);
    }
  };
}
