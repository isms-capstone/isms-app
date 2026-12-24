"use client";
import { ReportEmbed } from "@/components/reports/report-embed";

/** DSH-03 / P3-EXE-01: executive overview, all teams. */
export default function ExecutiveDashboard() {
  return (
    <ReportEmbed
      dashboard="executive"
      title="ภาพรวมผู้บริหาร"
      description="งานซัพพอร์ตตอนนี้มีอะไรค้าง เดือนนี้เคสเข้ามากแค่ไหน ปิดทันเวลาไหม และลูกค้าเจอปัญหาอะไรบ่อย"
      roles={["Executive", "Admin"]}
    />
  );
}
