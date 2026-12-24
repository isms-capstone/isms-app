"use client";
import { ReportEmbed } from "@/components/reports/report-embed";

/** PRD-06 / P3-EXE-03: cases, resolution and SLA per customer and product. */
export default function CustomerReport() {
  return (
    <ReportEmbed
      dashboard="customers"
      title="รายงานรายลูกค้า"
      description="ลูกค้าแต่ละรายแจ้งเรื่องเข้ามากี่เคส ใช้ผลิตภัณฑ์ไหน และเราปิดงานให้ทันเวลาแค่ไหน"
      roles={["Team Lead", "Executive", "Admin"]}
    />
  );
}
