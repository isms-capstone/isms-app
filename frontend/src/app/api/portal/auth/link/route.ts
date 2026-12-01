import { NextRequest, NextResponse } from "next/server";
import { isSameOrigin } from "@/lib/request-origin";
import { backendUrl } from "@/lib/portal-server";

export async function POST(request: NextRequest) {
  if (!isSameOrigin(request))
    return NextResponse.json({ detail: "Invalid origin" }, { status: 403 });
  try {
    const { email, product, login } = await request.json();
    const productLogin = typeof product === "string" && product.length > 0;
    const upstream = await fetch(
      `${backendUrl()}/api/v1/portal/${productLogin ? "product-magic-link" : "magic-link"}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          productLogin
            ? {
                product: product.slice(0, 50),
                login: String(login ?? "").slice(0, 255),
              }
            : { email: String(email ?? "").slice(0, 320) },
        ),
        cache: "no-store",
        signal: AbortSignal.timeout(10000),
        redirect: "error",
      },
    );
    const data = await upstream.json();
    if (upstream.status === 422)
      return NextResponse.json(
        {
          detail: productLogin
            ? "กรุณาตรวจสอบผลิตภัณฑ์และชื่อผู้ใช้หรืออีเมล"
            : "กรุณาเลือกผลิตภัณฑ์ หรือกรอกอีเมลให้ถูกต้อง",
        },
        { status: 422 },
      );
    return NextResponse.json(data, {
      status: upstream.status,
      headers: { "Cache-Control": "no-store" },
    });
  } catch {
    return NextResponse.json(
      { detail: "ส่งลิงก์ไม่สำเร็จ กรุณาลองใหม่" },
      { status: 503 },
    );
  }
}
