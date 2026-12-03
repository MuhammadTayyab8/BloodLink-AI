import { NextRequest, NextResponse } from "next/server";
import { SESSION_COOKIE_NAME, signSession } from "@/lib/session";

// BACKEND_URL is injected by the Vercel service binding (see vercel.json).
const API_BASE = (process.env.BACKEND_URL || process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

export async function POST(req: NextRequest) {
  try {
    const { email, password } = (await req.json()) as { email?: string; password?: string };
    if (!email || !password) {
      return NextResponse.json({ detail: "Email and password are required." }, { status: 400 });
    }

    const backendRes = await fetch(`${API_BASE}/api/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });

    if (!backendRes.ok) {
      const err = await backendRes.json().catch(() => ({ detail: "Invalid email or password." }));
      return NextResponse.json({ detail: err.detail || "Invalid email or password." }, { status: backendRes.status });
    }

    const data = (await backendRes.json()) as {
      access_token: string;
      email: string;
      expires_at: number;
    };

    const token = signSession({
      email: data.email,
      backendToken: data.access_token,
      exp: data.expires_at,
    });

    const response = NextResponse.json({ email: data.email });
    response.cookies.set(SESSION_COOKIE_NAME, token, {
      httpOnly: true,
      sameSite: "lax",
      secure: process.env.NODE_ENV === "production",
      path: "/",
      expires: new Date(data.expires_at * 1000),
    });
    return response;
  } catch {
    return NextResponse.json({ detail: "Authentication service unavailable." }, { status: 503 });
  }
}
