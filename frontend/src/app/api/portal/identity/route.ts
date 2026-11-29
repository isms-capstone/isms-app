import { NextRequest, NextResponse } from "next/server";

/** POR-02: who the product says the user is, so the form can show it pre-filled. */
export async function GET(request: NextRequest) {
  const token = request.cookies.get("isms_portal_grant")?.value;
  if (!token) return NextResponse.json({ detail: "กรุณาเปิดจากผลิตภัณฑ์อีกครั้ง" }, { status: 401 });
  try {
    const backend = process.env.BACKEND_URL || "http://127.0.0.1:3000";
    const response = await fetch(`${backend}/api/v1/portal/sso-entry`, {
      method: "POST", body: new URLSearchParams({ token }),
      cache: "no-store", signal: AbortSignal.timeout(10000), redirect: "error",
    });
    return NextResponse.json(await response.json(), {
      status: response.status, headers: { "Cache-Control": "no-store" },
    });
  } catch {
    return NextResponse.json({ detail: "โหลดข้อมูลผู้แจ้งไม่สำเร็จ" }, { status: 503 });
  }
}
