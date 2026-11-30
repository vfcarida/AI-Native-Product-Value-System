import { NextResponse } from "next/server";

export function middleware() {
  const response = NextResponse.next();
  const allowedFrameAncestors =
    process.env.PVS_WEB_FRAME_ANCESTORS?.trim() || "'self'";

  response.headers.set("X-Content-Type-Options", "nosniff");
  response.headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
  response.headers.set(
    "Permissions-Policy",
    "camera=(), microphone=(), geolocation=()"
  );
  response.headers.set(
    "Content-Security-Policy",
    `frame-ancestors ${allowedFrameAncestors}; base-uri 'self'; object-src 'none'; form-action 'self'`
  );
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
