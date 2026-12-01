"use client";
import { formatDateTime, formatDuration } from "@/lib/format";
import { SelectControl, TextArea } from "@/components/ui/company-fields";
import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Clock3, CheckCircle2, Pencil, ChevronDown } from "lucide-react";
import { AppShell } from "@/components/layout/app-shell";
import { useSession } from "@/components/providers/session-provider";
import {
  Button,
  ErrorState,
  Input,
  TableSkeleton,
} from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { Ticket, Organization } from "@/lib/types";
import { channelNames, statusNames } from "@/lib/types";
import { previewData } from "@/lib/preview";
import { RoutingPanel } from "@/components/routing/routing-panel";
import { TicketRelationships } from "./ticket-relationships";
import { SimilarityPanel } from "./similarity-panel";
import { CaseIntakeEditor } from "./case-intake-editor";
import { CaseAttachments } from "./case-attachments";
import { LifecycleActions } from "./lifecycle-actions";
import { PriorityBadge, ChannelLabel, StatusBadge } from "./case-badges";
import { CategoryEditor } from "./category-editor";
import { WorklogPanel } from "./worklog-panel";
import { RequestWorkflow } from "./request-workflow";

export function CaseDetail({ id }: { id: number }) {
  const { session, preview, href } = useSession();
  const [ticket, setTicket] = useState<Ticket | null>(
      preview
        ? [...previewData.rows, ...previewData.drafts].find(
            (row) => row.id === id,
          ) || null
        : null,
    ),
    [customer, setCustomer] = useState(""),
    [reporter, setReporter] = useState(""),
    [error, setError] = useState(""),
    [field, setField] = useState("subject"),
    [value, setValue] = useState(""),
    [reported, setReported] = useState(""),
    [saving, setSaving] = useState(false),
    [message, setMessage] = useState(""),
    [attempt, setAttempt] = useState(0),
    [refresh, setRefresh] = useState(0);

  useEffect(() => {
    if (preview || !session) return;
    const controller = new AbortController();
    api<Ticket>(`/tickets/${id}`, { signal: controller.signal })
      .then(async (row) => {
        if (row.organization_id) {
          const org = await api<Organization>(
            `/customers/organizations/${row.organization_id}`,
            { signal: controller.signal },
          );
          setCustomer(org.name);
        }
        if (row.contact_id) {
          const contact = await api<{ name: string }>(
            `/customers/contacts/${row.contact_id}`,
            { signal: controller.signal },
          ).catch(() => null);
          setReporter(contact?.name || "");
        } else setReporter("");
        setTicket(row);
        setValue(row.subject || "");
        setReported(localDateTime(row.reported_at));
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [preview, session, id, attempt, refresh]);

  async function save(path: string, body: unknown) {
    setSaving(true);
    setError("");
    setMessage("");
    try {
      const updated = await api<Ticket>(`/tickets/${id}/${path}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      });
      setTicket(updated);
      setMessage("บันทึกข้อมูลแล้ว");
    } catch (e) {
      setError(e instanceof Error ? e.message : "บันทึกไม่สำเร็จ");
    } finally {
      setSaving(false);
    }
  }

  const editable = !preview && session?.can_create_cases;

  return (
    <AppShell title="รายละเอียดเคส">
      <div className="page-heading flex justify-between items-start">
        <div>
          <Link
            className="text-link inline-flex items-center gap-1 mb-3"
            href={href("/my-work")}
          >
            <ArrowLeft size={13} />
            กลับงานของฉัน
          </Link>
          <h1>{ticket?.ticket_no || "รายละเอียดเคสร่าง"}</h1>
          <p>{ticket?.subject || "รายละเอียดเคส"}</p>
        </div>

        {/* Status Badge สีสันชัดเจน ตาม BR-01..13 */}
        {ticket && <StatusBadge status={ticket.status} />}
      </div>

      {error && (
        <ErrorState message={error} onRetry={() => setAttempt((n) => n + 1)} />
      )}

      {!ticket ? (
        !error && <TableSkeleton />
      ) : (
        <>
          <section className="surface detail-card">
            {!preview && session?.can_create_cases && (
              <LifecycleActions ticket={ticket} onUpdated={(row) => {
                setTicket(row);
                setAttempt((n) => n + 1);
              }} />
            )}

            <h2>ข้อมูลเคส</h2>
            <dl className="detail-grid">
              {[
                [
                  "ลูกค้า",
                  preview
                    ? previewData.rows.find((row) => row.id === id)?.customer ||
                      "TU · คณะแพทยศาสตร์"
                    : customer || "ยังไม่ระบุ",
                ],
                ["ผู้แจ้ง", reporter || "ยังไม่ระบุ"],
                ["ระบบที่ลูกค้าใช้งาน", ticket.labels?.product_instance || "ยังไม่ระบุ"],
                [
                  "โมดูล / ประเภทปัญหา",
                  [ticket.labels?.module, ticket.labels?.category].filter(Boolean).join(" · ") ||
                    "ยังไม่จัดหมวดหมู่",
                ],
                [
                  "ผู้ดำเนินการ / ทีม",
                  [ticket.labels?.assignee || "ยังไม่มีผู้รับ", ticket.labels?.team].filter(Boolean).join(" · "),
                ],
                ["สถานะ", statusNames[ticket.status] || ticket.status],
                [
                  "เวลาที่ลูกค้าแจ้ง",
                  formatDateTime(ticket.reported_at),
                ],
                [
                  "เวลาที่บันทึกในระบบ",
                  formatDateTime(ticket.created_at),
                ],
                ["รายละเอียด", ticket.description || "ยังไม่มีรายละเอียด"],
              ].map(([label, text]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{text}</dd>
                </div>
              ))}
              {ticket.resolved_at && (
                <div>
                  <dt>แก้ไขเสร็จเมื่อ</dt>
                  <dd>{formatDateTime(ticket.resolved_at)}</dd>
                </div>
              )}
              <div>
                <dt>ช่องทาง</dt>
                <dd>
                  <ChannelLabel channel={ticket.channel} />
                </dd>
              </div>
              <div>
                <dt>ความรุนแรง</dt>
                <dd>
                  <PriorityBadge value={ticket.severity} />
                </dd>
              </div>
              <div>
                <dt>SLA</dt>
                <dd>
                  {ticket.sla ? (
                    <>
                      {ticket.sla.paused && (
                        <p className="sla-paused">หยุดนับเวลาระหว่างรอลูกค้า</p>
                      )}
                      {(
                        [
                          ["ตอบสนองครั้งแรก", ticket.sla.first_response],
                          ["แก้ไขให้เสร็จ", ticket.sla.resolution],
                        ] as const
                      ).map(([label, clock]) => (
                        <p
                          key={label}
                          className={clock.breached ? "sla-breached" : undefined}
                        >
                          {label}:{" "}
                          {clock.finished && !clock.breached
                            ? "ทำได้ตามเป้า"
                            : clock.breached
                              ? `เกินเป้า ${formatDuration(clock.elapsed_seconds - clock.target_seconds)}`
                              : `เหลือ ${formatDuration(clock.remaining_seconds)}`}{" "}
                          <small>(เป้าหมาย {formatDuration(clock.target_seconds)}
                          {ticket.severity === "S1" ? " นับ 24 ชม." : " เวลาทำการ"})</small>
                        </p>
                      ))}
                    </>
                  ) : ticket.severity ? (
                    "ยังไม่มีนโยบาย SLA สำหรับเคสนี้"
                  ) : (
                    <p className="sla-missing">
                      ยังไม่เริ่มนับ SLA เพราะยังไม่ได้ระบุความรุนแรง
                      {editable && (
                        <>
                          {" · "}
                          <button
                            type="button"
                            className="text-link"
                            onClick={() => {
                              const panel = document.querySelector<HTMLDetailsElement>(".case-edit-panel");
                              if (panel) {
                                panel.open = true;
                                panel.scrollIntoView({ behavior: "smooth", block: "start" });
                              }
                            }}
                          >
                            ระบุขอบเขตผลกระทบ
                          </button>
                        </>
                      )}
                    </p>
                  )}
                  {ticket.sla_breach_reason && (
                    <p>เหตุผลที่เกิน SLA: {ticket.sla_breach_reason}</p>
                  )}
                  {ticket.status === "PENDING_CUSTOMER" &&
                    ticket.pending_customer_reason && (
                      <p>กำลังรอจากลูกค้า: {ticket.pending_customer_reason}</p>
                    )}
                </dd>
              </div>
              {ticket.channel === "portal" && (
                <div>
                  <dt>ข้อมูลจากหน้าจอที่ลูกค้ากดแจ้ง</dt>
                  <dd className="break-all">หน้าที่แจ้ง: {ticket.source_url || "—"}</dd>
                  <dd>เบราว์เซอร์/อุปกรณ์: {ticket.browser_device || "—"}</dd>
                  <dd>รหัสการสอบ/รายวิชา: {ticket.exam_or_course_context || "—"}</dd>
                </div>
              )}
            </dl>

            {editable &&
              ticket.status === "DRAFT" &&
              ticket.created_by_id === session?.id && (
                <form
                  className="detail-edit"
                  onSubmit={(e) => {
                    e.preventDefault();
                    save("draft-field", { field, value: value || null });
                  }}
                >
                  <h3>เติมข้อมูลร่างทีละช่อง</h3>
                  <label>
                    ช่องที่ต้องการแก้ไข
                    <SelectControl
                      className="input"
                      value={field}
                      onValueChange={(next) => {
                        setField(next);
                        setValue(
                          String(
                            ticket[
                              next as "subject" | "description" | "channel"
                            ] || "",
                          ),
                        );
                      }}
                    >
                      <option value="subject">หัวข้อ</option>
                      <option value="description">รายละเอียด</option>
                      <option value="channel">ช่องทาง</option>
                    </SelectControl>
                  </label>
                  <label>
                    ข้อมูล
                    {field === "channel" ? (
                      <SelectControl
                        className="input"
                        value={value}
                        onValueChange={setValue}
                      >
                        <option value="">ยังไม่ระบุ</option>
                        {Object.entries(channelNames).map(([id, label]) => (
                          <option key={id} value={id}>
                            {label}
                          </option>
                        ))}
                      </SelectControl>
                    ) : field === "description" ? (
                      <TextArea
                        placeholder="อาการที่พบ ขั้นตอนที่ทำ และผลที่ลูกค้าเห็น"
                        maxLength={20000}
                        value={value}
                        onValueChange={setValue}
                      />
                    ) : (
                      <Input
                        maxLength={255}
                        value={value}
                        onChange={setValue}
                      />
                    )}
                  </label>
                  <div>
                    <Button variant="primary" type="submit" disabled={saving}>
                      บันทึกช่องนี้
                    </Button>
                    <span className="text-muted text-xs">
                      เคสยังคงเป็น Draft หลังบันทึก
                    </span>
                  </div>
                </form>
              )}

            {editable &&
              (session?.role === "Admin" ||
                [
                  ticket.created_by_id,
                  ticket.owner_id,
                  ticket.assignee_id,
                ].includes(session?.id ?? -1)) && (
                <details className="reported-time-edit">
                  <summary>
                    <Clock3 size={14} aria-hidden="true" /> แก้เวลาที่ลูกค้าแจ้ง
                  </summary>
                <form
                  className="detail-edit"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (reported)
                      save("reported-at", {
                        reported_at: new Date(reported).toISOString(),
                      });
                  }}
                >
                  <label>
                    เวลาที่ลูกค้าแจ้ง (ย้อนหลังได้ไม่เกิน 7 วัน)
                    <Input
                      type="datetime-local"
                      value={reported}
                      required
                      onChange={setReported}
                    />
                  </label>
                  <div>
                    <Button type="submit" disabled={saving}>
                      บันทึกเวลารับแจ้ง
                    </Button>
                  </div>
                </form>
                </details>
              )}

            {message && (
              <p role="status" className="form-message flex items-center gap-2">
                <CheckCircle2 size={15} />
                {message}
              </p>
            )}
          </section>
          {!preview && ticket && (
            <RoutingPanel
              ticketId={ticket.id}
              revision={`${ticket.status}:${ticket.assignee_id}:${attempt}:${refresh}`}
              onChanged={() => setAttempt((x) => x + 1)}
            />
          )}
          {!preview && session && (
            <CaseAttachments
              key={`attachments:${ticket.id}:${attempt}`}
              ticketId={ticket.id}
              canUpload={Boolean(
                editable &&
                  (session.role === "Admin" ||
                    [ticket.created_by_id, ticket.owner_id, ticket.assignee_id].includes(session.id)),
              )}
            />
          )}
          {!preview && session?.can_create_cases && (
            <details key={`case-edit-${ticket.id}`} className="surface detail-card case-edit-panel">
              <summary className="case-edit-trigger"><Pencil size={16} aria-hidden="true" /> แก้ไขข้อมูลเคส <ChevronDown size={16} aria-hidden="true" /></summary>
              {ticket.status === "NEW" &&
                (session.role === "Admin" ||
                  [
                    ticket.created_by_id,
                    ticket.owner_id,
                    ticket.assignee_id,
                  ].includes(session.id)) && (
                  <CaseIntakeEditor
                    key={`${ticket.id}-${ticket.subject}-${ticket.description}-${ticket.channel}`}
                    ticket={ticket}
                    onUpdated={setTicket}
                  />
                )}
              <CategoryEditor ticket={ticket} onUpdated={setTicket} />
            </details>
          )}
          {!preview && session?.can_create_cases && (
            <SimilarityPanel
              subject={ticket.subject || ""}
              description={ticket.description || ""}
              organizationId={ticket.organization_id}
              instanceId={ticket.product_instance_id}
              ticketId={ticket.id}
              autoSearch={false}
              onApplied={() => setAttempt((n) => n + 1)}
            />
          )}
          {!preview && session?.can_create_cases && (
            <RequestWorkflow ticket={ticket} onUpdated={setTicket} />
          )}
          {!preview && session?.can_create_cases && (
            <WorklogPanel
              key={`worklog:${ticket.id}:${attempt}`}
              ticket={ticket}
              onCustomerReply={() => setRefresh((n) => n + 1)}
            />
          )}
          {!preview && (
            <TicketRelationships id={id} editable={Boolean(editable && session?.role !== "Developer")}
              revision={`${ticket.status}:${attempt}`} onUpdated={() => setAttempt((n) => n + 1)} />
          )}
        </>
      )}
    </AppShell>
  );
}

function localDateTime(value: string) {
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
}
