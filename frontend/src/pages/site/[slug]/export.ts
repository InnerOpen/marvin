/** "Download everything I have saved here": the API's export of the signed-in visitor's data, handed on as a file. */

import type { APIRoute } from "astro";
import { hostedPath, isHostedSlug } from "@/lib/hostedSite";
import { hostedCall, readSession } from "@/lib/hostedSiteApi";

export const prerender = false;

export const GET: APIRoute = async (context) => {
  const { slug } = context.params;
  if (!isHostedSlug(slug)) return new Response(null, { status: 404 });
  const session = readSession(context.cookies, slug);
  if (!session) return context.redirect(hostedPath(slug));
  const response = await hostedCall(context, slug, "GET", "/my/export", { session }).catch(() => null);
  if (!response?.ok) return context.redirect(hostedPath(slug, "account"));
  return new Response(await response.text(), {
    headers: {
      "Content-Type": "application/json",
      "Content-Disposition": 'attachment; filename="my-data.json"',
      "Cache-Control": "no-store",
    },
  });
};
