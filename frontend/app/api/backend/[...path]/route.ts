import crypto from "crypto";
import { NextRequest, NextResponse } from "next/server";
import { auth } from "@/lib/auth/server";

const BACKEND_URL = (process.env.BACKEND_API_URL || process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");

function signNeonProxyHeaders(email: string, name: string): Record<string, string> {
  const secret = process.env.DASHBOARD_AUTH_SECRET || "";
  if (!secret) {
    throw new Error("DASHBOARD_AUTH_SECRET must be configured.");
  }
  const ts = Math.floor(Date.now() / 1000).toString();
  const nonce = crypto.randomUUID();
  const normalized = email.trim().toLowerCase();
  const sig = crypto.createHmac("sha256", secret).update(`${normalized}:${ts}:${nonce}`).digest("hex");
  return {
    "x-neon-user-email": normalized,
    "x-neon-user-name": name || normalized.split("@")[0],
    "x-neon-ts": ts,
    "x-neon-nonce": nonce,
    "x-neon-sig": sig,
  };
}

async function proxyRequest(request: NextRequest, params: Promise<{ path: string[] }>) {
  const sessionResult = (await auth.getSession()) as {
    data?: { user?: { email?: string; name?: string } };
    user?: { email?: string; name?: string };
  } | null;
  const user = sessionResult?.data?.user || sessionResult?.user;
  if (!user?.email) {
    return NextResponse.json({ detail: "Unauthorized. Please sign in." }, { status: 401 });
  }

  const { path } = await params;
  const targetUrl = new URL(`${BACKEND_URL}/${path.join("/")}`);
  request.nextUrl.searchParams.forEach((value, key) => {
    targetUrl.searchParams.append(key, value);
  });

  const headers = new Headers();
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  const promotionConfirmation = request.headers.get("x-promotion-confirmation");
  if (promotionConfirmation) headers.set("x-promotion-confirmation", promotionConfirmation);

  const signedHeaders = signNeonProxyHeaders(user.email, user.name || "");
  Object.entries(signedHeaders).forEach(([k, v]) => headers.set(k, v));

  const hasBody = !["GET", "HEAD"].includes(request.method.toUpperCase());
  const body = hasBody ? await request.arrayBuffer() : undefined;

  try {
    const backendResp = await fetch(targetUrl.toString(), {
      method: request.method,
      headers,
      body,
    });
    if (backendResp.headers.get("content-type")?.includes("application/x-ndjson")) {
      return new NextResponse(backendResp.body, { status: backendResp.status, headers: { "content-type": "application/x-ndjson", "cache-control": "no-store" } });
    }
    const text = await backendResp.text();
    return new NextResponse(text, {
      status: backendResp.status,
      headers: { "content-type": backendResp.headers.get("content-type") || "application/json" },
    });
  } catch (err: unknown) {
    const msg = err instanceof Error ? err.message : "connection failed";
    return NextResponse.json(
      { detail: `Backend unreachable at ${BACKEND_URL}: ${msg}` },
      { status: 502 }
    );
  }
}

export async function GET(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(request, context.params);
}

export async function POST(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(request, context.params);
}

export async function PUT(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(request, context.params);
}

export async function DELETE(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(request, context.params);
}

export async function PATCH(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(request, context.params);
}
