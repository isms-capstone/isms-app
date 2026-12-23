"use client";
import { ReportEmbed } from "@/components/reports/report-embed";

/** DSH-04 / P3-EXE-02: team lead dashboard. A team lead always sees only their own team. */
export default function TeamDashboard() {
  return (
    <ReportEmbed
      dashboard="team"
      title="แดชบอร์ดหัวหน้าทีม"
      description="คิวที่ต้องจัดการตอนนี้ ภาระงานรายคน เคสรอนาน การเปิดซ้ำ ความครบถ้วนของข้อมูล และความเร็วในการตอบ/แก้ไข"
      roles={["Team Lead", "Executive", "Admin"]}
    />
  );
}
