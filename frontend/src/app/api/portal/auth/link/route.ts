import { NextResponse } from "next/server";
export async function POST() {
  return NextResponse.json(
    { detail: "ช่องทางลิงก์อีเมลปิดแล้ว กรุณาเข้าสู่ระบบด้วยบัญชีผลิตภัณฑ์" },
    { status: 410, headers: { "Cache-Control": "no-store" } },
  );
}
