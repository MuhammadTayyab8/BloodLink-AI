import { NextRequest, NextResponse } from "next/server";
import { isSafeRedirectPath, SESSION_COOKIE_NAME, verifySession } from "@/lib/session";

function isPublicPath(pathname: string): boolean {
  if (pathname === "/" || pathname === "/login") return true;
  if (pathname === "/track" || pathname.startsWith("/track/")) return true;
  return false;
}

export function proxy(req: NextRequest) {
  const { pathname, search } = req.nextUrl;
  const cookie = req.cookies.get(SESSION_COOKIE_NAME)?.value;
  const session = verifySession(cookie);

  if (pathname === "/login" && session) {
    const nextParam = req.nextUrl.searchParams.get("next");
    const target = isSafeRedirectPath(nextParam) ? nextParam : "/dashboard";
    return NextResponse.redirect(new URL(target, req.url));
  }

  if (!isPublicPath(pathname) && !session) {
    const loginUrl = new URL("/login", req.url);
    loginUrl.searchParams.set("next", `${pathname}${search}`);
    return NextResponse.redirect(loginUrl);
  }

  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)"],
};
