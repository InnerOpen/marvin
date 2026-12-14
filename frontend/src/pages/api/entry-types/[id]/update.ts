import type { APIRoute } from "astro";
import { getAuthToken } from "@/lib/api/client";
import { updateEntryType } from "@/lib/api/entryTypes";
import { entryTypePayload } from "@/lib/entryTypeForm";

export const POST: APIRoute = async ({ params, request, redirect, cookies }) => {
  try {
    const { id } = params;
    if (!id) throw new Error("Entry type ID required");

    const formData = await request.formData();
    const authToken = await getAuthToken(cookies);

    let payload: ReturnType<typeof entryTypePayload>;
    try {
      payload = entryTypePayload(formData, "update");
    } catch (e) {
      // A JSON box that doesn't parse: nothing is saved without it.
      return new Response(JSON.stringify({ error: e instanceof Error ? e.message : String(e) }), {
        status: 400,
        headers: { "Content-Type": "application/json" },
      });
    }
    await updateEntryType(id, payload as any, authToken);

    return redirect("/workspace/entry-types", 303);
  } catch (error) {
    console.error("[entry-types/update] Error:", error);
    return new Response(
      JSON.stringify({ error: error instanceof Error ? error.message : "Failed to update entry type" }),
      {
        status: 500,
        headers: { "Content-Type": "application/json" },
      },
    );
  }
};
