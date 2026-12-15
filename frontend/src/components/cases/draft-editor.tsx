"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { channelNames, type SelectionContext, type Ticket } from "@/lib/types";
import { Button, Input } from "@/components/ui/primitives";
import { SelectControl, TextArea } from "@/components/ui/company-fields";
import { CustomerPicker } from "@/components/capture/customer-picker";

/** CAP-03: complete a draft in one form, then publish it with "ส่งเป็นเคสใหม่". */
export function DraftEditor({
  ticket,
  customer,
  onUpdated,
}: {
  ticket: Ticket;
  customer: string;
  onUpdated: (ticket: Ticket) => void;
}) {
  const [subject, setSubject] = useState(ticket.subject || ""),
    [channel, setChannel] = useState(ticket.channel || ""),
    [description, setDescription] = useState(ticket.description || ""),
    [picked, setPicked] = useState<SelectionContext | null>(null),
    [changingCustomer, setChangingCustomer] = useState(!ticket.organization_id),
    [saving, setSaving] = useState(false),
    [error, setError] = useState(""),
    [message, setMessage] = useState("");

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError("");
    setMessage("");
    const changes: [string, string | number | null][] = [];
    if (picked && picked.organization.id !== ticket.organization_id)
      changes.push(["organization_id", picked.organization.id]);
    if (picked && (picked.contact?.id ?? null) !== ticket.contact_id)
      changes.push(["contact_id", picked.contact?.id ?? null]);
    if (subject !== (ticket.subject || "")) changes.push(["subject", subject || null]);
    if (channel !== (ticket.channel || "")) changes.push(["channel", channel || null]);
    if (description !== (ticket.description || ""))
      changes.push(["description", description || null]);
    try {
      let row = ticket;
      for (const [field, value] of changes)
        row = await api<Ticket>(`/tickets/${ticket.id}/draft-field`, {
          method: "PATCH",
          body: JSON.stringify({ field, value }),
        });
      onUpdated(row);
      setChangingCustomer(!row.organization_id);
      setMessage(changes.length ? "บันทึกร่างแล้ว" : "ไม่มีข้อมูลที่เปลี่ยน");
    } catch (e) {
      setError(e instanceof Error ? e.message : "บันทึกไม่สำเร็จ");
    } finally {
      setSaving(false);
    }
  }

  const missing = [
    !(picked || ticket.organization_id) && "ลูกค้า",
    !subject.trim() && "หัวข้อ",
    !channel && "ช่องทาง",
  ].filter(Boolean);

  return (
    <form className="draft-editor" onSubmit={save}>
      <h3>กรอกเคสร่างให้ครบ</h3>
      <p className="field-hint">
        {missing.length
          ? `ยังขาด: ${missing.join(", ")} · กรอกแล้วกดบันทึก จากนั้นกด “ส่งเป็นเคสใหม่” ในกล่องอัปเดตสถานะเคส`
          : "ข้อมูลบังคับครบแล้ว กด “ส่งเป็นเคสใหม่” ในกล่องอัปเดตสถานะเคสเพื่อส่งเข้าคิว"}
      </p>
      {changingCustomer ? (
        <CustomerPicker value={picked} onChange={setPicked} onError={setError} />
      ) : (
        <div className="draft-editor-customer">
          <span>
            ลูกค้า: <strong>{customer || "ยังไม่ระบุ"}</strong>
          </span>
          <Button size="sm" onClick={() => setChangingCustomer(true)}>
            เปลี่ยนลูกค้า
          </Button>
        </div>
      )}
      <label>
        หัวข้อ <span className="required">*</span>
        <Input aria-label="หัวข้อเคสร่าง" value={subject} maxLength={255} onChange={setSubject} />
      </label>
      <label>
        ช่องทาง <span className="required">*</span>
        <SelectControl aria-label="ช่องทางเคสร่าง" value={channel} onValueChange={setChannel}>
          <option value="">ยังไม่ระบุ</option>
          {Object.entries(channelNames).map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </SelectControl>
      </label>
      <label>
        รายละเอียด
        <TextArea
          placeholder="อาการที่พบ ขั้นตอนที่ทำ และผลที่ลูกค้าเห็น"
          maxLength={20000}
          value={description}
          onValueChange={setDescription}
        />
      </label>
      <div>
        <Button variant="primary" type="submit" disabled={saving}>
          {saving ? "กำลังบันทึก..." : "บันทึกร่าง"}
        </Button>
        {message && <span role="status" className="text-muted text-xs">{message}</span>}
      </div>
      {error && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
    </form>
  );
}
