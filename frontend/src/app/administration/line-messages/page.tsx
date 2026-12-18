"use client";

import { useCallback, useEffect, useState } from "react";
import { AppShell } from "@/components/layout/app-shell";
import { useSession } from "@/components/providers/session-provider";
import { Button } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";

type FailedMessage = {
  id: number;
  direction: "in" | "out";
  message_type: string;
  body: string | null;
  ticket_id: number | null;
  ticket_no: string | null;
  attempts: number;
  last_error: string | null;
  created_at: string;
};
type FailedPage = { items: FailedMessage[]; total: number; limit: number; offset: number };

export default function LineFailedMessagesPage() {
  const { session } = useSession();
  const [data, setData] = useState<FailedPage>();
  const [busyId, setBusyId] = useState<number>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async (signal?: AbortSignal) => {
    const result = await api<FailedPage>("/admin/line-messages/failed?limit=100", { signal });
    setData(result);
  }, []);

  useEffect(() => {
    if (session?.role !== "Admin") return;
    const controller = new AbortController();
    load(controller.signal).catch((cause) => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "โหลดรายการไม่สำเร็จ");
    });
    return () => controller.abort();
  }, [session?.role, load]);

  async function retry(id: number) {
    setBusyId(id);
    setError("");
    setNotice("");
    try {
      await api(`/admin/line-messages/${id}/retry`, { method: "POST" });
      setData((current) => current && ({
        ...current,
        items: current.items.filter((item) => item.id !== id),
        total: Math.max(0, current.total - 1),
      }));
      setNotice("นำข้อความกลับเข้าคิวแล้ว ระบบจะลองประมวลผลใหม่");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "ส่งคำขอลองใหม่ไม่สำเร็จ");
    } finally {
      setBusyId(undefined);
    }
  }

  return (
    <AppShell title="ข้อความ LINE ที่ล้มเหลว">
        <div className="page-heading">
        <div>
          <h1>ข้อความ LINE ที่ล้มเหลว</h1>
          <p>ตรวจสาเหตุและนำข้อความกลับเข้าคิวให้ worker ลองใหม่</p>
        </div>
        <Button onClick={() => { setError(""); load().catch((cause) => setError(cause instanceof Error ? cause.message : "โหลดรายการไม่สำเร็จ")); }}>
          โหลดใหม่
        </Button>
      </div>
      {session?.role === "Admin" ? (
        <section className="surface detail-card">
          <p role="status">ล้มเหลว {data?.total ?? "—"} รายการ · ระบบหยุดลองอัตโนมัติเมื่อครบ 5 ครั้ง</p>
          {notice && <p role="status" className="text-success">{notice}</p>}
          {error && <p role="alert" className="text-danger">{error}</p>}
          {!data ? <p>กำลังโหลดรายการ…</p> : data.items.length === 0 ? (
            <p>ไม่มีข้อความ LINE ที่ล้มเหลว</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-left">
                <thead><tr>
                  <th className="p-3">เวลา</th><th className="p-3">ทิศทาง/ชนิด</th>
                  <th className="p-3">ข้อความ</th><th className="p-3">เคส</th>
                  <th className="p-3">ลองแล้ว</th><th className="p-3">สาเหตุล่าสุด</th><th className="p-3">จัดการ</th>
                </tr></thead>
                <tbody>
                  {data.items.map((item) => (
                    <tr key={item.id} className="border-t">
                      <td className="p-3 whitespace-nowrap">{formatDateTime(item.created_at)}</td>
                      <td className="p-3 whitespace-nowrap">{item.direction === "in" ? "รับเข้า" : "ส่งออก"} · {item.message_type}</td>
                      <td className="p-3 max-w-xs break-words">{item.body || `[${item.message_type}]`}</td>
                      <td className="p-3 whitespace-nowrap">{item.ticket_id ? <a className="text-link" href={`/cases/${item.ticket_id}`}>{item.ticket_no || `เคส #${item.ticket_id}`}</a> : "ยังไม่สร้างเคส"}</td>
                      <td className="p-3 text-center">{item.attempts}/5</td>
                      <td className="p-3 max-w-sm break-words">{item.last_error || "—"}</td>
                      <td className="p-3"><Button variant="primary" disabled={busyId === item.id} onClick={() => retry(item.id)}>{busyId === item.id ? "กำลังเข้าคิว…" : "ลองใหม่"}</Button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : (
        <section className="surface detail-card"><p role="alert">หน้านี้สำหรับผู้ดูแลระบบเท่านั้น</p></section>
      )}
    </AppShell>
  );
}
