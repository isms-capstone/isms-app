"use client";
import { useState } from "react";
import Link from "next/link";
import { useSession } from "@/components/providers/session-provider";
import { api } from "@/lib/api";
import { channelNames, type CaseRow } from "@/lib/types";
import { Button, Input } from "@/components/ui/primitives";
import { SelectControl } from "@/components/ui/company-fields";
import { previewNow } from "@/lib/preview";
function relativeTime(value: string, now: number) {
  const hours = Math.max(0, Math.floor((now - Date.parse(value)) / 3600000));
  return hours >= 24
    ? `${Math.floor(hours / 24)} วันที่แล้ว`
    : hours
      ? `${hours} ชม. ที่แล้ว`
      : "ไม่ถึง 1 ชม. ที่แล้ว";
}
export function DraftList({
  rows,
  onRefresh,
}: {
  rows: CaseRow[];
  onRefresh: () => void;
}) {
  const { preview, session, href } = useSession();
  const [mountedAt] = useState(() => Date.now());
  const [editing, setEditing] = useState<number | null>(null),
    [subject, setSubject] = useState(""),
    [channel, setChannel] = useState(""),
    [saving, setSaving] = useState(false),
    [error, setError] = useState("");
  async function save(row: CaseRow) {
    if (preview) return;
    setSaving(true);
    setError("");
    try {
      // CAP-03: fill a draft one field at a time without opening the full form.
      if (subject.trim() && subject !== (row.subject || ""))
        await api(`/tickets/${row.id}/draft-field`, {
          method: "PATCH",
          body: JSON.stringify({ field: "subject", value: subject }),
        });
      if (channel && channel !== (row.channel || ""))
        await api(`/tickets/${row.id}/draft-field`, {
          method: "PATCH",
          body: JSON.stringify({ field: "channel", value: channel }),
        });
      setEditing(null);
      onRefresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "บันทึกไม่สำเร็จ");
    } finally {
      setSaving(false);
    }
  }
  const missing = (row: CaseRow) =>
    [
      !row.organization_id && "ลูกค้า",
      !row.subject?.trim() && "หัวข้อ",
      !row.channel && "ช่องทาง",
    ].filter(Boolean) as string[];
  return (
    <section className="surface drafts-section">
      <div className="drafts-heading">
        <h2>
          เคสร่างของคุณ <span>{rows.length} รายการ</span>
        </h2>
        <p>
          เคสที่บันทึกไว้แต่ยังไม่ได้ส่งเข้าคิว เปิดร่างเพื่อกรอกให้ครบแล้วกด
          “ส่งเป็นเคสใหม่”
        </p>
      </div>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <div className="draft-grid">
        {rows.length ? (
          rows.map((row, index) => {
            const lacks = missing(row);
            return (
              <article className="draft-item" key={row.id}>
                <div className="draft-copy">
                  <span className="draft-id">
                    {preview
                      ? `DVHT-202609-00${[425, 431, 432, 433][index]}`
                      : `ร่าง #${row.id}`}
                  </span>
                  <strong>{row.subject || "ยังไม่มีหัวข้อ"}</strong>
                  <small>
                    สร้างเมื่อ{" "}
                    {relativeTime(
                      row.created_at,
                      preview ? previewNow : mountedAt,
                    )}
                    {" · "}
                    {lacks.length
                      ? `ยังขาด: ${lacks.join(", ")}`
                      : "ข้อมูลครบ ส่งเป็นเคสใหม่ได้"}
                  </small>
                </div>
                <div className="draft-actions">
                  <Link
                    className="button button-primary button-sm"
                    href={href(`/cases/${row.id}`)}
                  >
                    เปิดร่าง
                  </Link>
                  {session?.can_create_cases && !preview && (
                    <Button
                      size="sm"
                      onClick={() => {
                        setEditing(editing === row.id ? null : row.id);
                        setSubject(row.subject || "");
                        setChannel(row.channel || "");
                      }}
                    >
                      แก้ด่วน
                    </Button>
                  )}
                </div>
                {editing === row.id && (
                  <form
                    className="draft-inline"
                    onSubmit={(e) => {
                      e.preventDefault();
                      save(row);
                    }}
                  >
                    <label>
                      หัวข้อเคส
                      <Input
                        aria-label="หัวข้อเคส"
                        value={subject}
                        maxLength={255}
                        onChange={setSubject}
                      />
                    </label>
                    <label>
                      ช่องทาง
                      <SelectControl
                        aria-label="ช่องทาง"
                        value={channel}
                        onValueChange={setChannel}
                      >
                        <option value="">ยังไม่ระบุ</option>
                        {Object.entries(channelNames).map(([id, label]) => (
                          <option key={id} value={id}>
                            {label}
                          </option>
                        ))}
                      </SelectControl>
                    </label>
                    <div>
                      <Button onClick={() => setEditing(null)}>ยกเลิก</Button>
                      <Button type="submit" variant="primary" disabled={saving}>
                        {saving ? "กำลังบันทึก..." : "บันทึก"}
                      </Button>
                    </div>
                  </form>
                )}
              </article>
            );
          })
        ) : (
          <p className="draft-empty">ยังไม่มีเคสร่างของคุณ</p>
        )}
      </div>
    </section>
  );
}
