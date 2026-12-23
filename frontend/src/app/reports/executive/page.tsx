"use client";
import { ReportEmbed } from "@/components/reports/report-embed";

/** DSH-03 / P3-EXE-01: executive overview, all teams. */
export default function ExecutiveDashboard() {
  return (
    <ReportEmbed
      dashboard="executive"
      title="ภาพรวมผู้บริหาร"
      description="ปริมาณเคส ภาระงาน SLA ปัญหาที่เกิดซ้ำ งานค้าง การส่งต่อ และช่องทาง เลือกช่วงเดือนและผลิตภัณฑ์ได้ในแดชบอร์ด"
      roles={["Executive", "Admin"]}
    />
  );
}
