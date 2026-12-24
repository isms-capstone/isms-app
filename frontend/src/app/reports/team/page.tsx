"use client";
import { ReportEmbed } from "@/components/reports/report-embed";

/** DSH-04 / P3-EXE-02: team lead dashboard. A team lead always sees only their own team. */
export default function TeamDashboard() {
  return (
    <ReportEmbed
      dashboard="team"
      title="แดชบอร์ดหัวหน้าทีม"
      description="เคสที่ต้องรีบจัดการวันนี้ งานของแต่ละคน และทีมตอบลูกค้าได้เร็วแค่ไหน"
      roles={["Team Lead", "Executive", "Admin"]}
    />
  );
}
