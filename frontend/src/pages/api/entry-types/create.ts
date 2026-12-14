import type { APIRoute } from "astro";
import { getAuthToken } from "@/lib/api/client";
import { createEntryType } from "@/lib/api/entryTypes";
import { entryTypePayload } from "@/lib/entryTypeForm";

export const POST: APIRoute = async ({ request, redirect, cookies }) => {
  try {
    const formData = await request.formData();
    const authToken = await getAuthToken(cookies);

    let payload: ReturnType<typeof entryTypePayload>;
    try {
      payload = entryTypePayload(formData, "create");
    } catch (e) {
      // A JSON box that doesn't parse: nothing is saved without it.
      return new Response(JSON.stringify({ error: e instanceof Error ? e.message : String(e) }), {
        status: 400,
        headers: { "Content-Type": "application/json" },
      });
    }
    await createEntryType(payload as any, authToken);

    return redirect("/workspace/entry-types", 303);
  } catch (error) {
    console.error("[entry-types/create] Error:", error);
    return new Response(
      JSON.stringify({ error: error instanceof Error ? error.message : "Failed to create entry type" }),
      {
        status: 500,
        headers: { "Content-Type": "application/json" },
      },
    );
  }
};
