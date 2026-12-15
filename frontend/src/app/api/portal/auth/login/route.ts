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
      typeof body.username !== "string" ||
      typeof body.password !== "string" ||
      body.product.length > 50 ||
      body.username.length > 255 ||
      !body.password.length ||
      body.password.length > 1024
    )
      return NextResponse.json(
        { detail: "กรุณาตรวจสอบข้อมูลเข้าสู่ระบบ" },
        { status: 422 },
      );
    const upstream = await fetch(`${backendUrl()}/api/v1/portal/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        product: body.product,
        username: body.username,
        password: body.password,
      }),
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(10000),
    });
    const data = await upstream.json();
    if (!upstream.ok)
      return NextResponse.json(
        {
          detail:
            typeof data.detail === "string"
              ? data.detail
              : "เข้าสู่ระบบไม่สำเร็จ",
        },
        { status: upstream.status, headers: { "Cache-Control": "no-store" } },
      );
    // Only the server sets the session cookie; do not return tokens/passwords to browser code.
    return setPortalSession(
      NextResponse.json({ ok: true }),
      request,
      data.session,
      data.max_age,
    );
  } catch {
    return NextResponse.json(
      { detail: "เชื่อมต่อระบบไม่ได้ชั่วคราว กรุณาลองใหม่" },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  }
}
