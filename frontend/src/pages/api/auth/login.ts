/**
 * Login endpoint - proxies authentication to backend API
 */

import type { APIRoute } from "astro";
import { safeReturnPath } from "@/lib/session";
import { signIn } from "@/lib/signIn";

export const POST: APIRoute = async (context) => {
  const { request, redirect, url } = context;
  // Get return path from query param
  const returnPath = safeReturnPath(url.searchParams.get("return"));
  const back = returnPath !== "/" ? `&return=${encodeURIComponent(returnPath)}` : "";

  try {
    const formData = await request.formData();
    const username = formData.get("username");
    const password = formData.get("password");

    if (!username || !password) return redirect(`/login?error=missing${back}`, 303);

    return redirect(await signIn(context, username.toString(), password.toString(), returnPath), 303);
  } catch (error) {
    console.error("[auth/login] Error:", error);
    return redirect(`/login?error=server${back}`, 303);
  }
};
