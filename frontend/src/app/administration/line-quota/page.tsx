"use client";

import { useCallback, useEffect, useState } from "react";
import { AppShell } from "@/components/layout/app-shell";
import { useSession } from "@/components/providers/session-provider";
import { Button } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";

type LineQuota = {
  type: "limited" | "none";
  limit: number | null;
  used: number;
  remaining_estimate: number | null;
  fetched_at: string;
  usage_is_approximate: boolean;
};

const numberFormat = new Intl.NumberFormat("th-TH");

export default function LineQuotaPage() {
  const { session } = useSession();
  const [quota, setQuota] = useState<LineQuota>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError("");
    try {
      const result = await api<LineQuota>("/admin/line-messages/quota", { signal });
      setQuota(result);
    } catch (cause) {
      if (!signal?.aborted) {
        setError(cause instanceof Error ? cause.message : "โหลดข้อมูลโควตาไม่สำเร็จ");
      }
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (session?.role !== "Admin") return;
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [session?.role, load]);

  return (
    <AppShell title="โควตาข้อความ LINE">
      <div className="page-heading">
        <div>
          <h1>โควตาข้อความ LINE</h1>
          <p>ยอดส่งข้อความของ OA ในเดือนปัจจุบัน</p>
        </div>
        <Button onClick={() => void load()} disabled={loading || session?.role !== "Admin"}>
          {loading ? "กำลังโหลด…" : "โหลดข้อมูลล่าสุด"}
        </Button>
      </div>

      {session?.role === "Admin" ? (
        <section className="surface detail-card">
          {error && <p role="alert" className="text-danger">{error}</p>}
          {!quota && loading ? <p role="status">กำลังดึงข้อมูลจาก LINE…</p> : null}
          {!quota && !loading && !error ? <p>ยังไม่มีข้อมูลโควตา</p> : null}
          {quota && (
            <>
              <div className="grid gap-4 sm:grid-cols-3">
                <div className="surface detail-card">
                  <p>ใช้ไปเดือนนี้</p>
                  <strong>{numberFormat.format(quota.used)} ข้อความ</strong>
                </div>
                <div className="surface detail-card">
                  <p>จำนวนข้อความที่ส่งได้เดือนนี้</p>
                  <strong>{quota.limit === null ? "LINE ไม่ได้ระบุจำนวนส่งสูงสุด" : `${numberFormat.format(quota.limit)} ข้อความ`}</strong>
                </div>
                <div className="surface detail-card">
                  <p>เหลือโดยประมาณ</p>
                  <strong>{quota.remaining_estimate === null ? "คำนวณไม่ได้" : `${numberFormat.format(quota.remaining_estimate)} ข้อความ`}</strong>
                </div>
              </div>
              <p className="mt-4 text-muted">
                ยอดใช้อาจเป็นค่าประมาณและอาจรวมข้อความที่ LINE กันไว้สำหรับการส่งตามกำหนด
              </p>
              <p className="mt-2 text-muted">อัปเดตล่าสุด: {formatDateTime(quota.fetched_at)}</p>
            </>
          )}
        </section>
      ) : (
        <section className="surface detail-card"><p role="alert">หน้านี้สำหรับผู้ดูแลระบบเท่านั้น</p></section>
      )}
    </AppShell>
  );
}
