"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Plus } from "lucide-react";
import { Segment } from "@DeverhoodHT/get-design";
import { SelectControl } from "@/components/ui/company-fields";
import { StatusBadge } from "@/components/cases/case-badges";
import {
  PortalShell,
  portalApi,
  usePortalMe,
} from "@/components/portal/portal-shell";
import { Announcements } from "@/components/portal/announcements";
import { EmptyState } from "@/components/ui/primitives";
import { formatDateTime } from "@/lib/format";

type PortalCase = {
  ticket_no: string;
  subject: string;
  status: string;
  created_at: string;
  product: string | null;
  reporter: string | null;
  replies: number;
};

export default function PortalHome() {
  const me = usePortalMe();
  const [productChoice, setProductChoice] = useState("");
  const products = me?.products || [];
  const selectedProduct =
    products.length === 1
      ? String(products[0].id)
      : products.some((item) => String(item.id) === productChoice)
        ? productChoice
        : "";
  const [filter, setFilter] = useState("open"),
    [cases, setCases] = useState<PortalCase[] | null>(null),
    [error, setError] = useState("");
  useEffect(() => {
    if (!me) return;
    let active = true;
    const load = () =>
      portalApi<PortalCase[]>(
        `me/cases?status=${filter}${selectedProduct ? `&product_id=${selectedProduct}` : ""}`,
      )
        .then((rows) => active && (setCases(rows), setError("")))
        .catch((e: Error) => active && setError(e.message));
    const first = setTimeout(load, 0);
    const timer = setInterval(load, 30000);
    return () => {
      active = false;
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [me, filter, selectedProduct]);

  return (
    <PortalShell me={me}>
      <Announcements compact />
      <div className="page-heading">
        <div>
          <h1>
            เคสของ
            {me?.scope === "organization"
              ? `องค์กร (${me.organization})`
              : "ฉัน"}
          </h1>
          <p>
            ติดตามสถานะและข้อความตอบกลับจากทีมสนับสนุน รายการอัปเดตทุก 30 วินาที
          </p>
        </div>
        <Link href="/portal/new" className="button button-primary">
          <Plus size={16} aria-hidden /> แจ้งปัญหาใหม่
        </Link>
      </div>
      <section className="surface detail-card">
        {products.length > 1 ? (
          <label className="grid gap-2 mb-4">
            ผลิตภัณฑ์
            <SelectControl
              aria-label="ผลิตภัณฑ์"
              value={selectedProduct}
              onValueChange={(value) => {
                setCases(null);
                setProductChoice(value);
              }}
            >
              <option value="">ทั้งหมด</option>
              {products.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </SelectControl>
          </label>
        ) : products.length === 1 ? (
          <p className="mb-4">
            ผลิตภัณฑ์: <strong>{products[0].name}</strong>
          </p>
        ) : null}
        <Segment
          aria-label="สถานะเคส"
          value={filter}
          onChange={(value) => setFilter(String(value))}
          options={[
            { value: "open", label: "กำลังดำเนินการ" },
            { value: "resolved", label: "แก้ไขแล้ว" },
            { value: "closed", label: "ปิดเคสแล้ว" },
            { value: "all", label: "ทั้งหมด" },
          ]}
        />
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        {cases && cases.length === 0 && (
          <EmptyState
            title="ไม่มีเคสในหมวดนี้"
            description="ถ้าพบปัญหา กด “แจ้งปัญหาใหม่” ได้เลย"
          />
        )}
        <ul className="portal-case-list">
          {cases?.map((item) => (
            <li key={item.ticket_no}>
              <Link
                href={`/portal/cases/${item.ticket_no}`}
                className="portal-case"
              >
                <span className="portal-case-main">
                  <small>
                    {item.ticket_no} · {item.product || "ไม่ระบุผลิตภัณฑ์"} ·
                    แจ้งเมื่อ {formatDateTime(item.created_at)}
                    {me?.scope === "organization" && item.reporter
                      ? ` · ${item.reporter}`
                      : ""}
                  </small>
                  <strong>{item.subject}</strong>
                </span>
                {item.replies > 0 && (
                  <span className="portal-reply-count">
                    ตอบกลับ {item.replies}
                  </span>
                )}
                <StatusBadge status={item.status} />
              </Link>
            </li>
          ))}
        </ul>
      </section>
    </PortalShell>
  );
}
