"use client";
import { ReportEmbed } from "@/components/reports/report-embed";

/** PRD-06 / P3-EXE-03: cases, resolution and SLA per customer and product. */
export default function CustomerReport() {
  return (
    <ReportEmbed
      dashboard="customers"
      title="รายงานรายลูกค้า"
      description="จำนวนเคส เคสที่แก้เสร็จ อัตรา SLA และคะแนนภาระงาน แยกลูกค้าและผลิตภัณฑ์"
      roles={["Team Lead", "Executive", "Admin"]}
    />
  );
}
