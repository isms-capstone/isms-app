import { NextRequest, NextResponse } from "next/server";
import { isSameOrigin } from "@/lib/request-origin";
import { backendUrl, setPortalSession } from "@/lib/portal-server";
export async function POST(request: NextRequest) {
  if (!isSameOrigin(request))
    return NextResponse.json({ detail: "Invalid origin" }, { status: 403 });
  try {
    const body = await request.json();
    if (
      typeof body.product !== "string" ||
      typeof body.email !== "string" ||
      body.product.length > 50 ||
      body.email.length > 255
    )
      return NextResponse.json(
        { detail: "กรุณาเลือกผลิตภัณฑ์และกรอกอีเมล" },
        { status: 422 },
      );
    const upstream = await fetch(`${backendUrl()}/api/v1/portal/demo-login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ product: body.product, email: body.email }),
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(10000),
    });
    const data = await upstream.json();
    if (!upstream.ok)
      return NextResponse.json(
        {
          detail:
            typeof data.detail === "string" ? data.detail : "ทดลองเข้าไม่ได้",
        },
        { status: upstream.status, headers: { "Cache-Control": "no-store" } },
      );
    return setPortalSession(
      NextResponse.json({ ok: true }),
      request,
      data.session,
      data.max_age,
    );
  } catch {
    return NextResponse.json(
      { detail: "เชื่อมต่อระบบไม่ได้ กรุณาลองใหม่" },
      { status: 503 },
    );
  }
}
