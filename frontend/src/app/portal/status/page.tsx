"use client";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { Announcements } from "@/components/portal/announcements";
import { PortalShell, usePortalMe } from "@/components/portal/portal-shell";

export default function PortalStatus() {
  const me = usePortalMe(false);
  return (
    <PortalShell public me={me}>
      <Link
        className="text-link flex items-center gap-2 mb-4"
        href={me ? "/portal" : "/portal/login"}
      >
        <ArrowLeft size={16} aria-hidden />{" "}
        {me ? "กลับไปเคสของฉัน" : "กลับหน้าเข้าสู่ระบบ"}
      </Link>
      <div className="page-heading">
        <div>
          <h1>สถานะระบบ</h1>
          <p>
            เหตุขัดข้องที่ทีมกำลังแก้ไขอยู่ หากปัญหาของคุณตรงกับประกาศ
            ไม่ต้องแจ้งซ้ำ
          </p>
        </div>
      </div>
      <Announcements />
    </PortalShell>
  );
}
