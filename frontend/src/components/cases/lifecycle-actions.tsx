"use client";
import { SelectControl, TextArea } from "@/components/ui/company-fields";
import { useEffect, useState } from "react";
import { api, findCaseByNumber } from "@/lib/api";
import { SIM_MIN_QUERY } from "@/components/cases/similarity-panel";
import { channelNames, statusNames, type Ticket } from "@/lib/types";

const ACTION_LABELS: Record<string, string> = {
  NEW: "ส่งเป็นเคสใหม่",
  IN_PROGRESS: "กลับมาดำเนินการต่อ",
  PENDING_CUSTOMER: "รอข้อมูลจากลูกค้า",
  PENDING_EXTERNAL: "รอทีมพัฒนา/ภายนอก",
  RESOLVED: "แก้ปัญหาเสร็จแล้ว",
  CLOSED: "ปิดเคส (เสร็จสิ้น)",
  REOPENED: "เปิดเคสอีกครั้ง",
  DUPLICATE: "รวมเป็นเคสซ้ำ",
  CANCELLED: "ยกเลิกเคส (สร้างผิด)",
};
/** One line on what each status means, shown when it is picked (SRS 7.1). */
const ACTION_HINTS: Record<string, string> = {
  NEW: "ส่งเคสเข้าคิวของทีม เริ่มนับเวลา SLA",
  IN_PROGRESS: "ได้ข้อมูลที่รอแล้ว กลับมาทำเคสต่อ",
  PENDING_CUSTOMER: "พักเคสไว้ระหว่างรอลูกค้าตอบ (หยุดนับเวลา SLA)",
  PENDING_EXTERNAL:
    "พักเคสไว้ระหว่างรอผลจากนอกทีมซัพพอร์ต เช่น ทีมพัฒนาหรือผู้ให้บริการภายนอก ถ้าแค่จะให้คนอื่นในระบบทำต่อ ใช้ “ส่งต่อ / มอบหมาย” ในกล่องการส่งต่อเคส",
  RESOLVED:
    "แก้ปัญหาของลูกค้าเสร็จและแจ้งลูกค้าแล้ว เคสจะรอลูกค้ายืนยัน และปิดเองอัตโนมัติถ้าลูกค้าไม่แย้งภายใน 3 วันทำการ",
  CLOSED: "ลูกค้ายืนยันแล้ว จบเคสสมบูรณ์",
  REOPENED: "ลูกค้าแจ้งว่ายังเจอปัญหาเดิม (ภายใน 14 วันหลังปิด)",
  CANCELLED: "ไม่ใช่เคสจริง เช่น สร้างผิด เคสจะไม่ถูกลบ แต่ไม่นับในรายงาน",
};
const REASON_LABELS: Record<string, string> = {
  cancel_reason: "เหตุผลที่ยกเลิก",
  reopen_reason: "ลูกค้าแจ้งว่ายังพบปัญหาอะไร",
  pending_external_reason: "เหตุผลที่ส่งต่อให้ทีมพัฒนา/ภายนอก",
  pending_customer_reason: "กำลังรออะไรจากลูกค้า",
  sla_breach_reason: "เคสนี้เกิน SLA — เหตุผลที่เกิน (ใช้วิเคราะห์เชิงระบบ ไม่ใช่การลงโทษ)",
};
import { Button, Input } from "@/components/ui/primitives";
import { useSession } from "@/components/providers/session-provider";
import { CustomerSystemEditor } from "./customer-system-editor";
type Choice = { id: number; name: string };
type Options = {
  actions: string[];
  assignees: Choice[];
  causes: Choice[];
  solutions: Choice[];
  instances: (Choice & { product_id: number })[];
  has_customer_reply?: boolean;
};

export function LifecycleActions({
  ticket,
  onUpdated,
}: {
  ticket: Ticket;
  onUpdated: (ticket: Ticket) => void;
}) {
  const { session } = useSession();
  const [options, setOptions] = useState<Options | null>(null);
  const [target, setTarget] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [editingSystems, setEditingSystems] = useState(false);
  const [changingSystem, setChangingSystem] = useState(false);
  const resolving = target === "RESOLVED";
  useEffect(() => {
    const controller = new AbortController();
    api<Options>(`/tickets/${ticket.id}/lifecycle-options`, {
      signal: controller.signal,
    })
      .then(setOptions)
      .catch(() => setOptions(null));
    return () => controller.abort();
    // Re-read when the resolve form opens, so a reply sent meanwhile counts (BR-05).
  }, [ticket.id, ticket.status, resolving]);
  const [catalog, setCatalog] = useState<{
    product_id: number;
    modules: Choice[];
    problem_types: (Choice & { module_id: number })[];
  }>();
  const instance = options?.instances.find((row) => row.id === Number(values.product_instance_id));
  const productId = target === "RESOLVED" ? instance?.product_id : undefined;
  useEffect(() => {
    if (!productId) return;
    const controller = new AbortController();
    api<NonNullable<typeof catalog>>(`/products/${productId}/case-options`, { signal: controller.signal })
      .then(setCatalog)
      .catch(() => {
        if (!controller.signal.aborted) setError("โหลดโมดูลและประเภทปัญหาไม่สำเร็จ");
      });
    return () => controller.abort();
  }, [productId]);
  if (!options?.actions.length) return null;
  const activeCatalog = productId && catalog?.product_id === productId ? catalog : undefined;
  const modules = activeCatalog?.modules ?? [];
  // One pick for "what kind of problem": each type already belongs to a module.
  const problemTypes = (activeCatalog?.problem_types ?? []).filter((row) =>
    modules.some((module) => module.id === row.module_id),
  );
  const typeNames = [...new Set(problemTypes.map((row) => row.name))];
  const canResolve = Boolean(instance);
  const needsInstance =
    target === "RESOLVED" &&
    !options.instances.some(
      (instance) => instance.id === ticket.product_instance_id,
    );
  const missingInstance = needsInstance && options.instances.length === 0;
  const canManageSystems = Boolean(
    ticket.organization_id && session?.can_edit_customers,
  );
  // BR-05: the customer must have heard back before a case counts as resolved.
  const needsReply = target === "RESOLVED" && options?.has_customer_reply === false;
  const missingForResolve =
    target === "RESOLVED"
      ? [
          !instance && "ระบบที่ลูกค้าใช้งาน",
          !values.root_cause_detail?.trim() && "สาเหตุของปัญหา",
          !values.resolution_detail?.trim() && "วิธีแก้ปัญหา",
          needsReply && !values.reply_body?.trim() && "ข้อความแจ้งลูกค้า",
          needsReply && !values.reply_channel && "ช่องทางที่แจ้งลูกค้า",
        ].filter(Boolean)
      : [];
  function choice(field: string, label: string, rows: Choice[], required = true) {
    return (
      <label key={field}>
        {label} {required && <span className="required">*</span>}
        <SelectControl
          required={required}
          value={values[field] || ""}
          onValueChange={(nextValue) =>
            setValues((current) => ({ ...current, [field]: nextValue,
              ...(field === "product_instance_id" ? { module_id: "", category_id: "" } : {}),
              ...(field === "module_id" ? { category_id: "" } : {}),
            }))
          }
        >
          <option value="">{required ? `เลือก${label}` : "ไม่ระบุ"}</option>
          {rows.map((row) => (
            <option key={row.id} value={row.id}>
              {row.name}
            </option>
          ))}
        </SelectControl>
      </label>
    );
  }
  /** SIM-05: publishing a draft without picking a similar case means "a new, separate issue". */
  async function confirmNotDuplicate() {
    const q = `${ticket.subject || ""} ${ticket.description || ""}`.trim();
    if (q.length < SIM_MIN_QUERY) return;
    const params = new URLSearchParams({ q, ticket_id: String(ticket.id) });
    if (ticket.organization_id) params.set("organization_id", String(ticket.organization_id));
    if (ticket.product_instance_id) params.set("product_instance_id", String(ticket.product_instance_id));
    const found = await api<{ feedback_id: number | null; decision_required: boolean }>(
      `/tickets/similar?${params}`,
    ).catch(() => null);
    if (!found?.decision_required || !found.feedback_id) return;
    await api(`/tickets/similarity-feedback/${found.feedback_id}`, {
      method: "POST",
      body: JSON.stringify({ decision: "new", chosen_ticket_id: null, ticket_id: ticket.id, reuse_values: null }),
    }).catch(() => undefined);
  }
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    const body: Record<string, string | number> = { status: target };
    const formOnly = ["master_ticket_no", "problem_text", "reply_body", "reply_channel"];
    Object.entries(values).forEach(([key, value]) => {
      if (value && !formOnly.includes(key))
        body[key] = key.endsWith("_id") ? Number(value) : value;
    });
    try {
      if (target === "DUPLICATE")
        body.master_ticket_id = await findCaseByNumber(values.master_ticket_no || "");
      if (needsReply)
        await api(`/tickets/${ticket.id}/worklogs`, {
          method: "POST",
          body: JSON.stringify({
            kind: "public_reply",
            body: values.reply_body.trim(),
            channel: values.reply_channel,
          }),
        });
      const send = () =>
        api<Ticket>(`/tickets/${ticket.id}/status`, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
      let updated: Ticket;
      try {
        updated = await send();
      } catch (e) {
        // Only when the server asks for a similar-case decision the user never made.
        if (!(target === "NEW" && ticket.status === "DRAFT" && e instanceof Error && e.message.includes("เคสที่คล้ายกัน")))
          throw e;
        await confirmNotDuplicate();
        updated = await send();
      }
      onUpdated(updated);
      setTarget("");
      setValues({});
      setMessage(target === "DUPLICATE" && updated.status !== "DUPLICATE"
        ? "รวมข้อมูลแล้ว เคสนี้จะเปลี่ยนเป็นเคสซ้ำเมื่อปิดเคสหลัก"
        : "เปลี่ยนสถานะแล้ว");
    } catch (e) {
      setError(e instanceof Error ? e.message : "เปลี่ยนสถานะไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  }
  const reason =
    target === "CANCELLED"
      ? "cancel_reason"
      : target === "REOPENED"
        ? "reopen_reason"
        : target === "PENDING_EXTERNAL"
          ? "pending_external_reason"
          : target === "PENDING_CUSTOMER"
            ? "pending_customer_reason"
            : target === "CLOSED" && ticket.sla_breached
              ? "sla_breach_reason"
              : null;
  // "Start" lives in the routing box; merging duplicates lives in related cases.
  const actions = options.actions.filter(
    (action) =>
      action !== "DUPLICATE" &&
      !(action === "IN_PROGRESS" && ["NEW", "REOPENED"].includes(ticket.status)),
  );
  return (
    <section className="lifecycle-panel">
      <h3>อัปเดตสถานะเคส</h3>
      <p className="field-hint">
        สถานะตอนนี้: <strong>{statusNames[ticket.status] ?? ticket.status}</strong>
        {["NEW", "REOPENED"].includes(ticket.status) &&
          " · กด “เริ่มดำเนินการ” ในกล่องการส่งต่อเคสเมื่อเริ่มทำ"}
      </p>
      {session?.role === "Developer" && (
        <p className="field-hint lifecycle-developer-hint">
          แก้เสร็จแล้ว? กด <strong>“ส่งงานกลับ”</strong> ในกล่องการส่งต่อเคส
          พร้อมเขียนผลการแก้ ทีมที่ดูแลลูกค้าจะตรวจ แจ้งลูกค้า และปิดเคสต่อ
        </p>
      )}
      <div className="lifecycle-buttons">
        {actions.map((action) => (
          <Button
            key={action}
            disabled={busy || editingSystems}
            onClick={() => {
              setTarget(action);
              setValues(action === "RESOLVED" ? {
                product_instance_id: options.instances.some((row) => row.id === ticket.product_instance_id)
                  ? String(ticket.product_instance_id) : "",
                module_id: ticket.module_id ? String(ticket.module_id) : "",
                category_id: ticket.category_id ? String(ticket.category_id) : "",
                problem_text: ticket.labels?.category ?? "",
                root_cause_code_id: options.causes.some((cause) => cause.id === ticket.root_cause_code_id)
                  ? String(ticket.root_cause_code_id) : "",
                root_cause_detail: ticket.root_cause_detail ?? "",
                resolution_code_id: options.solutions.some((solution) => solution.id === ticket.resolution_code_id)
                  ? String(ticket.resolution_code_id) : "",
                resolution_detail: ticket.resolution_detail ?? "",
                reply_channel: ticket.channel && ticket.channel in channelNames ? ticket.channel : "",
              } : {});
              setChangingSystem(false);
              setError("");
              setMessage("");
            }}
          >
            {ACTION_LABELS[action] || statusNames[action] || action}
          </Button>
        ))}
      </div>
      {editingSystems && ticket.organization_id && (
        <CustomerSystemEditor
          key={ticket.organization_id}
          organizationId={ticket.organization_id}
          onCancel={() => setEditingSystems(false)}
          onSaved={(system) => {
            setOptions(
              (current) =>
                current && {
                  ...current,
                  instances: [
                    ...current.instances.filter(
                      (item) => item.id !== system.id,
                    ),
                    {
                      id: system.id,
                      name: system.name,
                      product_id: system.product_id,
                    },
                  ],
                },
            );
            setValues((current) => ({
              ...current,
              product_instance_id: String(system.id),
              module_id: "",
              category_id: "",
            }));
            setMessage(`เลือกใช้ระบบ ${system.name} แล้ว`);
            setEditingSystems(false);
          }}
        />
      )}
      {target && !editingSystems && (
        <form onSubmit={submit} className="lifecycle-form">
          <strong>
            {ACTION_LABELS[target] || statusNames[target] || target}
          </strong>
          {ACTION_HINTS[target] && (
            <p className="field-hint">{ACTION_HINTS[target]}</p>
          )}
          {target === "IN_PROGRESS" &&
            !ticket.assignee_id &&
            choice("assignee_id", "ผู้ดำเนินการ", options.assignees)}
          {target === "RESOLVED" && (
            <>
              {instance && !needsInstance && !changingSystem ? (
                <p className="lifecycle-fixed">
                  ระบบที่ลูกค้าใช้งาน: <strong>{instance.name}</strong>{" "}
                  <Button size="sm" onClick={() => setChangingSystem(true)}>
                    เปลี่ยน
                  </Button>
                </p>
              ) : missingInstance ? (
                <p role="alert" className="form-error">
                  {ticket.organization_id
                    ? canManageSystems
                      ? "ลูกค้านี้ยังไม่มีระบบที่เปิดใช้งาน เพิ่มหรือเปิดใช้งานระบบได้ด้านล่าง"
                      : "ลูกค้านี้ยังไม่มีระบบที่เปิดใช้งาน ให้ผู้ที่มีสิทธิ์แก้ข้อมูลลูกค้าเปิดหน้านี้เพื่อเพิ่มระบบ"
                    : "เคสนี้ยังไม่ได้ระบุลูกค้า จึงไม่มีระบบให้เลือก"}
                </p>
              ) : (
                choice(
                  "product_instance_id",
                  "ระบบที่ลูกค้าใช้งาน",
                  options.instances,
                )
              )}
              {needsInstance && canManageSystems && (
                <div>
                  <Button
                    onClick={() => setEditingSystems(true)}
                    disabled={busy}
                  >
                    เพิ่มหรือเปิดใช้งานระบบของลูกค้า
                  </Button>
                </div>
              )}
              {values.product_instance_id && !activeCatalog && (
                <p className="field-hint">กำลังโหลดประเภทปัญหาของระบบนี้…</p>
              )}
              {values.product_instance_id && (
                <label>
                  ประเภทปัญหา (ไม่บังคับ)
                  <Input
                    aria-label="ประเภทปัญหา"
                    list="resolve-problem-types"
                    maxLength={64}
                    placeholder="เลือกจากรายการ หรือพิมพ์เอง เช่น ล็อกอินไม่ได้"
                    value={values.problem_text || ""}
                    onChange={(text) => {
                      const match = problemTypes.find(
                        (row) => row.name.trim().toLowerCase() === text.trim().toLowerCase(),
                      );
                      // A listed type is stored as the category; anything else
                      // becomes a tag (CAT-05) for admins to turn into a type.
                      setValues((current) => ({
                        ...current,
                        problem_text: text,
                        category_id: match ? String(match.id) : "",
                        module_id: match ? String(match.module_id) : "",
                        problem_tag: match ? "" : text.trim(),
                      }));
                    }}
                  />
                  <datalist id="resolve-problem-types">
                    {typeNames.map((name) => (
                      <option key={name} value={name} />
                    ))}
                  </datalist>
                  <small className="field-hint">
                    {values.problem_tag
                      ? "ไม่ตรงกับรายการ จะบันทึกเป็นแท็กให้ผู้ดูแลพิจารณาเพิ่มเป็นประเภทใหม่"
                      : "ใช้จัดกลุ่มในรายงาน ถ้าไม่มีอันที่ตรงก็เว้นว่างหรือพิมพ์เองได้"}
                  </small>
                </label>
              )}
              <label>
                <span>สาเหตุของปัญหา <span className="required">*</span></span>
                <TextArea
                  required
                  placeholder="ปัญหาเกิดจากอะไร เช่น ลูกค้าใช้เบราว์เซอร์เก่า ไฟล์ใหญ่เกินกำหนด"
                  maxLength={20000}
                  value={values.root_cause_detail || ""}
                  onValueChange={(nextValue) =>
                    setValues((current) => ({ ...current, root_cause_detail: nextValue }))
                  }
                />
              </label>
              <label>
                <span>วิธีแก้ปัญหา <span className="required">*</span></span>
                <TextArea
                  required
                  placeholder="แก้อย่างไร และผลที่ลูกค้าได้รับ"
                  maxLength={20000}
                  value={values.resolution_detail || ""}
                  onValueChange={(nextValue) =>
                    setValues((current) => ({ ...current, resolution_detail: nextValue }))
                  }
                />
              </label>
              {needsReply && (
                <fieldset className="lifecycle-reply">
                  <legend>
                    แจ้งลูกค้าว่าแก้แล้ว <span className="required">*</span>
                  </legend>
                  <p className="field-hint">
                    เคสนี้ยังไม่เคยมีข้อความถึงลูกค้า ต้องแจ้งลูกค้าก่อนจึงจะบันทึกว่าแก้เสร็จได้
                    ข้อความนี้จะลงในบันทึกการทำงานของเคสด้วย
                  </p>
                  <label>
                    ช่องทางที่แจ้งลูกค้า
                    <SelectControl
                      required
                      value={values.reply_channel || ""}
                      onValueChange={(next) =>
                        setValues((current) => ({ ...current, reply_channel: next }))
                      }
                    >
                      <option value="">เลือกช่องทาง</option>
                      {Object.entries(channelNames).map(([key, name]) => (
                        <option key={key} value={key}>
                          {name}
                        </option>
                      ))}
                    </SelectControl>
                  </label>
                  <label>
                    ข้อความที่แจ้งลูกค้า
                    <TextArea
                      required
                      maxLength={20000}
                      placeholder="เช่น แก้ไขเรียบร้อยแล้ว ลองใช้งานอีกครั้งได้เลยครับ"
                      value={values.reply_body || ""}
                      onValueChange={(next) =>
                        setValues((current) => ({ ...current, reply_body: next }))
                      }
                    />
                  </label>
                </fieldset>
              )}
              <details className="lifecycle-optional">
                <summary>จัดกลุ่มสาเหตุ/วิธีแก้สำหรับรายงาน (ไม่บังคับ)</summary>
                {choice("root_cause_code_id", "กลุ่มสาเหตุ", options.causes, false)}
                {choice("resolution_code_id", "กลุ่มวิธีแก้", options.solutions, false)}
              </details>
            </>
          )}
          {reason && (
            <label>
              <span>{REASON_LABELS[reason]} <span className="required">*</span></span>
              <Input
                required
                maxLength={
                  reason === "pending_customer_reason" ||
                  reason === "sla_breach_reason"
                    ? 2000
                    : 20000
                }
                aria-label="เหตุผลเปลี่ยนสถานะ"
                value={values[reason] || ""}
                onChange={(value) => setValues({ ...values, [reason]: value })}
              />
            </label>
          )}
          {target === "PENDING_EXTERNAL" && (
            <>
              <label>
                <span>สิ่งที่ตรวจสอบแล้วและผลลัพธ์ <span className="required">*</span></span>
                <TextArea
                  required
                  maxLength={20000}
                  placeholder="ทำซ้ำอย่างไร เจออะไร ตัดสาเหตุใดออกไปแล้ว"
                  value={values.pending_external_checked || ""}
                  onValueChange={(next) => setValues({ ...values, pending_external_checked: next })}
                />
              </label>
              <label>
                <span>ผลที่คาดหวังจากปลายทาง <span className="required">*</span></span>
                <TextArea
                  required
                  maxLength={20000}
                  placeholder="ต้องการให้ทีมพัฒนา/ภายนอกทำอะไร"
                  value={values.pending_external_expected || ""}
                  onValueChange={(next) => setValues({ ...values, pending_external_expected: next })}
                />
              </label>
            </>
          )}
          {target === "DUPLICATE" && (
            <label>
              เลขเคสหลักที่จะรวมเข้าไป
              <Input
                required
                placeholder="เช่น DVHT-202611-00001"
                value={values.master_ticket_no || ""}
                onChange={(value) =>
                  setValues({ ...values, master_ticket_no: value })
                }
              />
            </label>
          )}
          {missingForResolve.length > 0 && (
            <p className="form-error" role="status">
              กดยืนยันได้เมื่อกรอกครบ · ยังขาด: {missingForResolve.join(", ")}
            </p>
          )}
          <div className="lifecycle-buttons">
            <Button onClick={() => setTarget("")}>ยกเลิก</Button>
            <Button
              type="submit"
              variant="primary"
              disabled={busy || (target === "RESOLVED" && (!canResolve || missingForResolve.length > 0))}
            >
              ยืนยันเปลี่ยนสถานะ
            </Button>
          </div>
        </form>
      )}
      {error && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      {message && <p role="status">{message}</p>}
    </section>
  );
}
