"use client";
import { useCallback, useEffect, useState } from "react";
import { AppShell } from "@/components/layout/app-shell";
import { useSession } from "@/components/providers/session-provider";
import { Button, ErrorState, Input } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";

type Weight = {
  component: string;
  label: string;
  points: number;
  default: number;
  updated_at: string | null;
  updated_by: string | null;
};
type Change = {
  component: string;
  label: string;
  old_points: number | null;
  new_points: number;
  changed_by: string | null;
  changed_at: string;
};
type Payload = {
  weights: Weight[];
  history: Change[];
  refresh: { refreshed_at: string | null; tickets_refreshed: number; duration_ms: number };
  changed?: number;
};
const VIEWERS = ["Admin", "Team Lead", "Executive"];

/** P3-KPI-01 / ADM-04: workload points per severity and per hand-off, with change history. */
export default function WorkloadWeightsPage() {
  const { session } = useSession();
  const allowed = !!session && VIEWERS.includes(session.role);
  const editable = session?.role === "Admin";
  const [data, setData] = useState<Payload | null>(null),
    [draft, setDraft] = useState<Record<string, string>>({}),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const apply = (payload: Payload) => {
    setData(payload);
    setDraft(Object.fromEntries(payload.weights.map((row) => [row.component, String(row.points)])));
  };
  const [version, setVersion] = useState(0);
  const load = useCallback(() => setVersion((value) => value + 1), []);
  useEffect(() => {
    if (!allowed) return;
    const controller = new AbortController();
    api<Payload>("/admin/workload-weights", { signal: controller.signal })
      .then((payload) => {
        setError("");
        apply(payload);
      })
      .catch((e) => !controller.signal.aborted && setError(e.message));
    return () => controller.abort();
  }, [allowed, version]);

  const changes = data
    ? Object.fromEntries(
        data.weights
          .filter((row) => draft[row.component] !== undefined && Number(draft[row.component]) !== row.points)
          .map((row) => [row.component, draft[row.component]]),
      )
    : {};
  const invalid = Object.values(changes).some((value) => {
    const number = Number(value);
    return value.trim() === "" || Number.isNaN(number) || number < 0 || number > 100 || !/^\d+(\.\d{1,2})?$/.test(value.trim());
  });

  async function save() {
    setBusy(true);
    setNotice("");
    setError("");
    try {
      apply(await api<Payload>("/admin/workload-weights", { method: "PUT", body: JSON.stringify({ weights: changes }) }));
      // ADM-04: recompute now so the dashboards show the new weights straight away.
      await api("/reports/refresh", { method: "POST" });
      setNotice("บันทึกแล้ว และคำนวณคะแนนภาระงานใหม่ทั้งหมดเรียบร้อย");
      load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShell title="น้ำหนักคะแนนภาระงาน">
      <div className="page-heading">
        <div>
          <h1>น้ำหนักคะแนนภาระงาน</h1>
          <p>
            ใช้คิด KPI-02 คะแนนภาระงาน: เจ้าของเคสได้คะแนนตามความรุนแรงเมื่อแก้เคสเสร็จ และผู้รับได้คะแนนทุกครั้งที่มีเคสถูกส่งต่อเข้ามา
            เปลี่ยนแล้วแดชบอร์ดจะใช้ค่าใหม่กับทุกเคสย้อนหลัง
          </p>
          {data && (
            <p className="field-hint">
              คำนวณล่าสุด {data.refresh.refreshed_at ? formatDateTime(data.refresh.refreshed_at) : "—"}
            </p>
          )}
        </div>
      </div>
      {!allowed ? (
        <section className="surface detail-card" role="alert">
          <p>หน้านี้สำหรับผู้ดูแลระบบ หัวหน้าทีม และผู้บริหาร</p>
        </section>
      ) : error && !data ? (
        <ErrorState message={error} onRetry={load} />
      ) : data ? (
        <>
          <section className="surface detail-card">
            <h2>คะแนนต่อรายการ</h2>
            <table className="case-table weights-table">
              <thead>
                <tr>
                  <th>รายการ</th>
                  <th>คะแนน</th>
                  <th>ค่าเริ่มต้น</th>
                  <th>แก้ล่าสุด</th>
                </tr>
              </thead>
              <tbody>
                {data.weights.map((row) => (
                  <tr key={row.component}>
                    <td>{row.label}</td>
                    <td>
                      {editable ? (
                        <Input
                          type="number"
                          min={0}
                          max={100}
                          step={0.5}
                          value={draft[row.component] ?? ""}
                          onChange={(value) => setDraft({ ...draft, [row.component]: String(value) })}
                          aria-label={`คะแนน ${row.label}`}
                        />
                      ) : (
                        row.points
                      )}
                    </td>
                    <td>{row.default}</td>
                    <td>
                      {row.updated_by ? `${row.updated_by} · ${formatDateTime(row.updated_at ?? "")}` : "ค่าเริ่มต้น"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {editable && (
              <div className="flex items-center gap-3" style={{ marginTop: 12 }}>
                <Button variant="primary" onClick={save} disabled={busy || invalid || Object.keys(changes).length === 0}>
                  {busy ? "กำลังบันทึก…" : "บันทึกและคำนวณใหม่"}
                </Button>
                {invalid && <span className="form-error">ใส่ได้ 0–100 ทศนิยมไม่เกิน 2 ตำแหน่ง</span>}
                {notice && <span role="status">{notice}</span>}
                {error && (
                  <span className="form-error" role="alert">
                    {error}
                  </span>
                )}
              </div>
            )}
          </section>
          <section className="surface detail-card">
            <h2>ประวัติการเปลี่ยนแปลง</h2>
            {data.history.length === 0 ? (
              <p className="text-muted">ยังไม่มีการเปลี่ยนแปลง</p>
            ) : (
              <table className="case-table">
                <thead>
                  <tr>
                    <th>เมื่อ</th>
                    <th>ผู้แก้ไข</th>
                    <th>รายการ</th>
                    <th>จาก</th>
                    <th>เป็น</th>
                  </tr>
                </thead>
                <tbody>
                  {data.history.map((row, index) => (
                    <tr key={`${row.changed_at}-${row.component}-${index}`}>
                      <td>{formatDateTime(row.changed_at)}</td>
                      <td>{row.changed_by ?? "—"}</td>
                      <td>{row.label}</td>
                      <td>{row.old_points ?? "—"}</td>
                      <td>{row.new_points}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </>
      ) : (
        <section className="surface detail-card">
          <p className="text-muted">กำลังโหลด…</p>
        </section>
      )}
    </AppShell>
  );
}
