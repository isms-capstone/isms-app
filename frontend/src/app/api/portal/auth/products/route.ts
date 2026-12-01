import { NextResponse } from "next/server";
import { backendUrl } from "@/lib/portal-server";

export async function GET() {
  try {
    const upstream = await fetch(
      `${backendUrl()}/api/v1/portal/login-products`,
      {
        cache: "no-store",
        signal: AbortSignal.timeout(10000),
        redirect: "error",
      },
    );
    return NextResponse.json(await upstream.json(), {
      status: upstream.status,
      headers: { "Cache-Control": "no-store" },
    });
  } catch {
    return NextResponse.json(
      { detail: "โหลดผลิตภัณฑ์ไม่ได้ กรุณาลองใหม่" },
      { status: 503 },
    );
  }
}
