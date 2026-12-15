"use client";
import { formatDateTime } from "@/lib/format";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { statusNames, channelNames, type Ticket } from "@/lib/types";
import { Button } from "@/components/ui/primitives";
import { useSession } from "@/components/providers/session-provider";
import type { WorklogRecord } from "@/lib/worklog-contract";
import { TimelineAttachment } from "./case-attachments";

type TimelineEvent = {
  id: string;
  kind: string;
  body: string;
  actor: string | null;
  created_at: string;
  channel?: string | null;
  changes?: Record<string, unknown>;
  details?: Record<string, unknown>;
  /** Names the server resolved for id fields (assignee, team, product …). */
  display?: Record<string, DisplayPair | string>;
};
type DisplayPair = { old: string | null; new: string | null };
const labels: Record<string, string> = {
  internal_note: "บันทึกภายใน",
  public_reply: "ข้อความถึงลูกค้า",
  case_created: "สร้างเคส",
  status_changed: "เปลี่ยนสถานะ",
  categorization_updated: "เปลี่ยนหมวดหมู่",
  categorization_created: "จัดหมวดหมู่",
  attachment: "แนบไฟล์",
  ticket_fields_updated: "เปลี่ยนข้อมูลสำคัญของเคส",
  team_assigned: "กำหนดทีมที่รับผิดชอบ",
  request_start: "เริ่มดำเนินคำขอ",
  request_fulfil: "ส่งมอบผลคำขอ",
  request_confirm: "ยืนยันและปิดคำขอ",
  similarity_decision: "ตัดสินใจจากเคสที่คล้ายกัน",
};
const relationshipEvents: Record<string, string> = {
  relationship_received: "มีเคสอื่นเชื่อมมาที่เคสนี้",
  relationship_created: "เชื่อมโยงเคส",
  duplicate_merged: "รวมเคสซ้ำ",
  relationship_closure_notice: "บันทึกการแจ้งปิดเคส",
};
const relationshipTypes: Record<string, string> = {
  related: "เกี่ยวข้องกัน",
  duplicate: "เคสซ้ำ",
  "follow-up": "ติดตามผล",
  "caused-by": "เกิดจาก",
  "child-of": "เคสย่อยของเหตุการณ์หลัก",
};

const fieldLabels: Record<string, string> = {
  module_id: "โมดูล",
  category_id: "ประเภทปัญหา",
  symptom_id: "อาการ",
  service_stage_id: "ช่วงเวลาสอบ",
  ticket_type_id: "ประเภทเคส",
  product_instance_id: "ระบบที่ลูกค้าใช้งาน",
  impact_scope: "ขอบเขตผลกระทบ",
  is_exam_window: "ช่วงเวลาที่เกิดเหตุ",
  severity: "ความรุนแรง",
  severity_overridden_reason: "เหตุผลปรับความรุนแรง",
  root_cause_code_id: "รหัสสาเหตุ",
  root_cause_detail: "คำอธิบายสาเหตุ",
  resolution_code_id: "รหัสวิธีแก้",
  resolution_detail: "คำอธิบายวิธีแก้",
  tags: "แท็ก",
  action: "ขั้นตอนคำขอ",
  status: "สถานะ",
  feedback_id: "ผลการค้นหา",
  chosen_ticket_id: "เคสต้นทาง",
  decision: "แนวทางที่เลือก",
  related_ticket_id: "เคสที่เชื่อมโยง",
  source_ticket_id: "เคสต้นทาง",
  master_ticket_id: "เคสหลัก",
  relationship_type: "ประเภทความสัมพันธ์",
  reason: "เหตุผล",
  delivery_status: "สถานะการแจ้ง",
  message: "ข้อความ",
  contact_id: "ผู้แจ้ง",
  organization_id: "ลูกค้า",
  channel: "ช่องทาง",
  assignee_id: "ผู้ดำเนินการ",
  subject: "หัวข้อ",
  description: "รายละเอียด",
  team_id: "ทีมที่รับผิดชอบ",
  automation_rule_ids: "กฎอัตโนมัติที่ใช้",
  current_tier: "Tier",
};
const deliveryLabels: Record<string, string> = {
  pending: "รอส่ง",
  email: "ส่งอีเมลแล้ว",
  portal: "แจ้งในศูนย์ช่วยเหลือแล้ว",
  "email+portal": "ส่งอีเมลและแจ้งในศูนย์ช่วยเหลือแล้ว",
  manual_follow_up: "ไม่มีช่องทางอัตโนมัติ — ทีมต้องแจ้งลูกค้าเอง",
};

const impactLabels: Record<string, string> = {
  organization: "ทั้งองค์กร / ทั้งห้องสอบ",
  group: "บางกลุ่ม / บางรายวิชา",
  single_user: "ผู้ใช้รายเดียว",
  non_disruptive: "คำถาม / คำขอที่ไม่กระทบการใช้งาน",
};
const decisionLabels: Record<string, string> = {
  reuse: "ใช้วิธีแก้เดิม",
  link: "ผูกกับรายการเดิม",
  new: "เปิดสอบสวนใหม่",
};

/** Show an audit value the way staff talk about it, never as a raw id or code. */
function readable(key: string, value: unknown, name?: string | null): string {
  if (name) return name;
  if (value == null || value === "") return "—";
  if (typeof value === "boolean") {
    return key === "is_exam_window"
      ? value ? "ระหว่างสอบจริง" : "นอกช่วงสอบ"
      : value ? "ใช่" : "ไม่ใช่";
  }
  if (typeof value === "string") {
    const map: Record<string, Record<string, string>> = {
      status: statusNames,
      channel: channelNames,
      impact_scope: impactLabels,
      decision: decisionLabels,
      relationship_type: relationshipTypes,
      delivery_status: deliveryLabels,
    };
    return map[key]?.[value] ?? value;
  }
  if (Array.isArray(value)) return value.map(String).join(", ");
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

export function WorklogPanel({
  ticket,
  onCustomerReply,
}: {
  ticket: Ticket;
  /** A customer reply changes first response and SLA, so the page refreshes them. */
  onCustomerReply?: () => void;
}) {
  const { session } = useSession();
  const [events, setEvents] = useState<TimelineEvent[]>([]);
  const [total, setTotal] = useState(0);
  const [kind, setKind] = useState("internal_note");
  const [body, setBody] = useState("");
  const [channel, setChannel] = useState("");
  const [filter, setFilter] = useState("all");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [source, setSource] = useState("");
  const [loadedCount, setLoadedCount] = useState(0);
  const editable =
    session?.can_create_cases &&
    (session.role === "Admin" ||
      [ticket.created_by_id, ticket.owner_id, ticket.assignee_id].includes(
        session.id,
      ));
  const loadMore = useCallback(async () => {
    setLoading(true);
    try {
      const result = await api<{ items: TimelineEvent[]; total: number }>(
        `/tickets/${ticket.id}/timeline?offset=${loadedCount}`,
      );
      setLoadedCount((previous) => previous + result.items.length);
      setEvents((previous) => mergeEvents(previous, result.items));
      setTotal(result.total);
    } catch (e) {
      setError(e instanceof Error ? e.message : "โหลดไม่สำเร็จ");
    } finally {
      setLoading(false);
    }
  }, [ticket.id, loadedCount]);
  useEffect(() => {
    const controller = new AbortController();
    api<{ items: TimelineEvent[]; total: number; source?: string }>(
      `/tickets/${ticket.id}/timeline`,
      { signal: controller.signal },
    )
      .then((result) => {
        setEvents(result.items);
        setLoadedCount(result.items.length);
        setTotal(result.total);
        setSource(result.source || "unified");
        setError("");
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [ticket, refresh]);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const saved = await api<WorklogRecord>(`/tickets/${ticket.id}/worklogs`, {
        method: "POST",
        body: JSON.stringify({
          kind,
          body,
          channel: kind === "public_reply" ? channel : null,
        }),
      });
      setEvents((previous) =>
        mergeEvents(previous, [{ ...saved, id: `worklog-${saved.id}` }]),
      );
      setTotal((previous) => previous + 1);
      setFilter("all");
      setBody("");
      setMessage("บันทึกข้อความแล้ว");
      if (kind === "public_reply") onCustomerReply?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "บันทึกไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="surface detail-card worklog-panel">
      <div className="timeline-heading">
        <h2>ไทม์ไลน์รวม</h2>
        <label>
          แสดง
          <select value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="all">ทั้งหมด</option>
            <option value="internal_note">บันทึกภายใน</option>
            <option value="public_reply">ข้อความถึงลูกค้า</option>
            <option value="categorization_updated">ประวัติหมวดหมู่</option>
          </select>
        </label>
      </div>
      {source === "worklogs" && (
        <p className="field-hint">
          แสดงเฉพาะข้อความที่บันทึก (ระบบนี้ยังไม่มีประวัติสถานะในไทม์ไลน์)
        </p>
      )}
      <ol className="worklog-timeline">
        {events
          .filter((event) => filter === "all" || event.kind === filter)
          // A status change already has its own entry; skip the duplicate field record.
          .filter(
            (event) =>
              !(
                event.kind === "ticket_fields_updated" &&
                event.changes &&
                Object.keys(event.changes).every((key) => key === "status")
              ),
          )
          .map((event) => (
            <li key={event.id} className={`timeline-event ${event.kind}`}>
              <div className="timeline-event-heading">
                <strong>{relationshipEvents[event.kind] || labels[event.kind] || event.kind}</strong>
                <span>{event.actor || "ระบบ"}</span>
                <time dateTime={event.created_at}>
                  {formatDateTime(event.created_at)}
                </time>
              </div>
              {event.channel && (
                <span className="delivery-channel">
                  ส่งจริงผ่าน {channelNames[event.channel] || event.channel}
                </span>
              )}
              {relationshipEvents[event.kind] ? null : event.kind ===
                  "status_changed" ? (
                <p>
                  {event.body
                    .split(" → ")
                    .map((code) => statusNames[code] || code)
                    .join(" → ")}
                </p>
              ) : event.kind ===
                  "attachment" && /^attachment-\d+$/.test(event.id) ? (
                <TimelineAttachment
                  ticketId={ticket.id}
                  attachmentId={Number(event.id.slice(11))}
                  filename={event.body}
                />
              ) : (
                <p>
                  {event.body}
                  {changedFields(event.changes).length > 0 &&
                    `: ${changedFields(event.changes).join(", ")}`}
                </p>
              )}
              {event.changes && Object.keys(event.changes).length > 0 && (
                <details>
                  <summary className="timeline-detail-trigger">{relationshipEvents[event.kind] ? "ดูรายละเอียด" : "ค่าเดิม / ค่าใหม่"}</summary>
                  <dl>
                    {Object.entries(event.changes)
                      .filter(([, change]) => !(Array.isArray(change) && change.length === 0))
                      .map(([key, change]) => {
                      const pair = change as { old: unknown; new: unknown };
                      const shown = event.display?.[key];
                      return (
                        <div key={key}>
                          <dt>{fieldLabels[key] || key}</dt>
                          <dd>
                            {pair &&
                            typeof pair === "object" &&
                            "new" in pair ? (
                              <>
                                {readable(key, pair.old, (shown as DisplayPair | undefined)?.old)} →{" "}
                                {readable(key, pair.new, (shown as DisplayPair | undefined)?.new)}
                              </>
                            ) : typeof shown === "string" ? (
                              shown
                            ) : (
                              readable(key, change)
                            )}
                          </dd>
                        </div>
                      );
                    })}
                  </dl>
                </details>
              )}
            </li>
          ))}
      </ol>
      {!loading && events.length === 0 && <p>ยังไม่มีบันทึก</p>}
      {loading && <p role="status">กำลังโหลดไทม์ไลน์…</p>}
      {events.length < total && (
        <Button onClick={loadMore} disabled={loading}>
          โหลดเหตุการณ์เพิ่มเติม
        </Button>
      )}
      {editable && (
        <form className="worklog-composer" onSubmit={submit}>
          <div className="worklog-tabs" role="group" aria-label="ประเภทข้อความ">
            <Button
              aria-pressed={kind === "internal_note"}
              onClick={() => {
                setKind("internal_note");
                setChannel("");
              }}
            >
              บันทึกภายใน
            </Button>
            <Button
              aria-pressed={kind === "public_reply"}
              onClick={() => setKind("public_reply")}
            >
              ข้อความถึงลูกค้า
            </Button>
          </div>
          <p className="field-hint">
            {kind === "internal_note"
              ? "เห็นเฉพาะทีมงาน ลูกค้าไม่เห็นข้อความนี้ในทุกช่องทาง"
              : "บันทึกข้อความที่ตอบลูกค้าไปแล้ว และเลือกช่องทางที่ใช้ส่งจริง ถ้าเลือก \"พอร์ทัลลูกค้า\" ลูกค้าจะเห็นข้อความนี้ในหน้าแจ้งปัญหา"}
          </p>
          {kind === "public_reply" && (
            <label>
              ช่องทางที่ส่งจริง *
              <select
                aria-label="ช่องทางที่ส่งจริง *"
                required
                value={channel}
                onChange={(e) => setChannel(e.target.value)}
              >
                <option value="">เลือกช่องทางที่ส่งจริง</option>
                {Object.entries(channelNames).map(([key, name]) => (
                  <option key={key} value={key}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label>
            ข้อความ *
            <textarea
              aria-label="ข้อความ *"
              required
              maxLength={20000}
              rows={4}
              value={body}
              onChange={(e) => setBody(e.target.value)}
            />
          </label>
          <Button
            type="submit"
            variant="primary"
            disabled={busy || loading || !body.trim()}
          >
            {busy ? "กำลังบันทึก…" : "บันทึกข้อความ"}
          </Button>
        </form>
      )}
      {error && (
        <p role="alert" className="form-error">
          {error}{" "}
          <button type="button" onClick={() => setRefresh((n) => n + 1)}>
            โหลดไทม์ไลน์อีกครั้ง
          </button>
        </p>
      )}
      {message && (
        <p role="status" className="form-message">
          {message}
        </p>
      )}
    </section>
  );
}

function mergeEvents(previous: TimelineEvent[], incoming: TimelineEvent[]) {
  const events = new Map(previous.map((event) => [event.id, event]));
  incoming.forEach((event) => events.set(event.id, event));
  return [...events.values()].sort(
    (a, b) =>
      a.created_at.localeCompare(b.created_at) ||
      a.id.localeCompare(b.id, undefined, { numeric: true }),
  );
}

// Labels of the fields whose old and new values differ, so the timeline says
// what changed without opening the details.
function changedFields(changes: Record<string, unknown> | null | undefined) {
  if (!changes) return [];
  return Object.entries(changes)
    .filter(([, change]) => {
      const pair = change as { old?: unknown; new?: unknown } | null;
      return (
        pair !== null &&
        typeof pair === "object" &&
        "new" in pair &&
        JSON.stringify(pair.old ?? null) !== JSON.stringify(pair.new ?? null)
      );
    })
    .map(([key]) => fieldLabels[key] || key);
}
