import { NextRequest, NextResponse } from "next/server";
/** Historical links cannot create or replace a Portal session. */
export async function POST(request: NextRequest) {
  const response = NextResponse.redirect(
    new URL("/portal/login?error=retired", request.url),
    303,
  );
  response.headers.set("location", "/portal/login?error=retired");
  response.headers.set("Cache-Control", "no-store");
  return response;
}
