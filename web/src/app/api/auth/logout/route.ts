import { NextResponse } from "next/server";
import { PKCE_COOKIE_NAME, SESSION_COOKIE_NAME } from "@/lib/auth/session";

export async function POST() {
  const response = NextResponse.json({ ok: true });
  response.cookies.delete(SESSION_COOKIE_NAME);
  response.cookies.delete(PKCE_COOKIE_NAME);
  return response;
}
