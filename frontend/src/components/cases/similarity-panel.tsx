"use client";
import { formatDateTime } from "@/lib/format";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { api, all } from "@/lib/api";
import { statusNames, type Instance } from "@/lib/types";
import { useSession } from "@/components/providers/session-provider";
import { SelectControl, TextArea } from "@/components/ui/company-fields";
import { Button, Input } from "@/components/ui/primitives";

/** SIM-01: same minimum as the API (SIM_MIN_QUERY_LENGTH). */
export const SIM_MIN_QUERY = 10;

export type ReuseValues = {
  product_instance_id: number;
  module_id: number | null;
  category_id: number | null;
  impact_scope:
    "organization" | "group" | "single_user" | "non_disruptive" | null;
  is_exam_window: boolean | null;
  severity_overridden_reason: string | null;
  severity: "S1" | "S2" | "S3" | "S4" | null;
  resolution_code_id: number | null;
  resolution_detail: string | null;
};
type SimilarCase = ReuseValues & {
  id: number;
  ticket_no: string | null;
  subject: string | null;
  product_id: number | null;
  source_type: string;
  status: string;
  hint: string;
  score: number;
  customer: string;
  product: string;
  assignee: string | null;
  last_activity: string;
  reopenable?: boolean;
};
type SearchResult = {
  feedback_id: number | null;
  items: SimilarCase[];
  decision_required: boolean;
  available: boolean;
};
type ProductOptions = {
  modules: { id: number; name: string }[];
  problem_types: { id: number; name: string; module_id: number }[];
};
type Props = {
  subject: string;
  description: string;
  organizationId: number | null;
  instanceId: number | null;
  ticketId?: number;
  autoSearch?: boolean;
  /** pendingId: feedback row awaiting a choice; callers may record "new" for it when the user just presses create. */
  onState?: (feedbackId: number | null, blocked: boolean, pendingId?: number | null) => void;
  onReuse?: (values: ReuseValues) => void;
  onApplied?: () => void;
  /** SRS 7.3: the reporter's problem came back within 14 days — reopen instead of a new case. */
  onReopened?: (ticketId: number) => void;
};

export function SimilarityPanel(props: Props) {
  const { href } = useSession();
  const {
    subject,
    description,
    organizationId,
    instanceId,
    ticketId,
    autoSearch = true,
  } = props;
  const callbacks = useRef(props);
  useEffect(() => {
    callbacks.current = props;
  });
  const [retry, setRetry] = useState(0);
  const [reopening, setReopening] = useState<number | null>(null);
  const [reopenReason, setReopenReason] = useState("");
  const [reopenError, setReopenError] = useState("");
  async function reopen(id: number) {
    setReopenError("");
    try {
      await api(`/tickets/${id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status: "REOPENED", reopen_reason: reopenReason.trim() }),
      });
      callbacks.current.onReopened?.(id);
    } catch (e) {
      setReopenError(e instanceof Error ? e.message : "เปิดเคสเดิมใหม่ไม่สำเร็จ");
    }
  }
  const [result, setResult] = useState<SearchResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [decision, setDecision] = useState<"reuse" | "link" | "new" | "">("");
  const [chosen, setChosen] = useState<number | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [reuse, setReuse] = useState<ReuseValues | null>(null);
  const [instanceResult, setInstanceResult] = useState<{
    organizationId: number;
    rows: Instance[] | null;
  } | null>(null);
  const [optionResult, setOptionResult] = useState<{
    productId: number;
    data: ProductOptions | null;
  } | null>(null);
  const [solutions, setSolutions] = useState<{ id: number; name: string }[]>(
    [],
  );
  const skipInstance = useRef<number | null>(null);
  const query = `${subject} ${description}`.trim();
  const currentInstances =
    instanceResult?.organizationId === organizationId ? instanceResult : null;
  const instances = currentInstances?.rows ?? [];
  const productId = instances.find(
    (item) => item.id === reuse?.product_instance_id,
  )?.product_id;
  const currentOptions =
    optionResult?.productId === productId ? optionResult : null;
  const options = currentOptions?.data;
  const categories = options?.problem_types.filter(
    (item) => !reuse?.module_id || item.module_id === reuse.module_id,
  );
  const instancePlaceholder = !organizationId
    ? "เลือกลูกค้า / ผู้แจ้งก่อน"
    : !currentInstances
      ? "กำลังโหลดผลิตภัณฑ์"
      : !currentInstances.rows
        ? "โหลดผลิตภัณฑ์ไม่สำเร็จ"
        : !instances.length
          ? "ลูกค้านี้ไม่มีผลิตภัณฑ์ที่เปิดใช้งาน"
          : "เลือกผลิตภัณฑ์";
  const optionPlaceholder = !productId
    ? "เลือกผลิตภัณฑ์ก่อน"
    : !currentOptions
      ? "กำลังโหลดตัวเลือก"
      : !options
        ? "โหลดตัวเลือกไม่สำเร็จ"
        : null;

  useEffect(() => {
    const controller = new AbortController();
    if (organizationId)
      all<Instance>(
        `/product-instances?organization_id=${organizationId}&is_active=true`,
        controller.signal,
      )
        .then((rows) => {
          if (!controller.signal.aborted)
            setInstanceResult({ organizationId, rows });
        })
        .catch(() => {
          if (!controller.signal.aborted)
            setInstanceResult({ organizationId, rows: null });
        });
    return () => controller.abort();
  }, [organizationId]);

  useEffect(() => {
    const controller = new AbortController();
    if (productId)
      api<ProductOptions>(`/products/${productId}/case-options`, {
        signal: controller.signal,
      })
        .then((data) => {
          if (!controller.signal.aborted) setOptionResult({ productId, data });
        })
        .catch(() => {
          if (!controller.signal.aborted)
            setOptionResult({ productId, data: null });
        });
    return () => controller.abort();
  }, [productId]);

  useEffect(() => {
    const controller = new AbortController();
    api<{ solutions: { id: number; name: string }[] }>(
      "/categorization/options",
      {
        signal: controller.signal,
      },
    )
      .then((data) => setSolutions(data.solutions))
      .catch(() => {});
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (skipInstance.current === instanceId && skipInstance.current !== null) {
      skipInstance.current = null;
      return;
    }
    setResult(null);
    setConfirmed(false);
    setDecision("");
    setChosen(null);
    setReuse(null);
    setError("");
    setNotice("");
    setLoading(false);
    callbacks.current.onState?.(null, false);
    if ((!autoSearch && retry === 0) || query.length < SIM_MIN_QUERY) return;
    const controller = new AbortController();
    let timeout: ReturnType<typeof setTimeout> | undefined;
    // Prevent submitting stale results during debounce, with a fixed 1.5s request deadline.
    callbacks.current.onState?.(null, true);
    const debounce = setTimeout(async () => {
      setLoading(true);
      timeout = setTimeout(() => {
        controller.abort();
        setLoading(false);
        setResult(null);
        callbacks.current.onState?.(null, false);
      }, 1500);
      try {
        const params = new URLSearchParams({ q: query });
        if (organizationId)
          params.set("organization_id", String(organizationId));
        if (instanceId) params.set("product_instance_id", String(instanceId));
        if (ticketId) params.set("ticket_id", String(ticketId));
        const data = await api<SearchResult>(`/tickets/similar?${params}`, {
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setResult(data);
        callbacks.current.onState?.(
          null,
          Boolean(data.decision_required),
          data.decision_required ? data.feedback_id : null,
        );
      } catch {
        if (!controller.signal.aborted)
          callbacks.current.onState?.(null, false);
        // SIM-10: search errors/timeouts are silent and must not block case capture.
      } finally {
        clearTimeout(timeout);
        if (!controller.signal.aborted) setLoading(false);
      }
    }, 500);
    return () => {
      clearTimeout(debounce);
      clearTimeout(timeout);
      controller.abort();
    };
  }, [query, organizationId, instanceId, ticketId, retry, autoSearch]);

  function choose(id: number) {
    setChosen(id);
    setError("");
    const item = result?.items.find((row) => row.id === id);
    if (!item) return;
    const matches = instances.filter(
      (row) => row.product_id === item.product_id,
    );
    const instance =
      matches.find((row) => row.id === item.product_instance_id) ||
      matches.find((row) => row.id === instanceId) ||
      (matches.length === 1 ? matches[0] : null);
    setReuse({
      product_instance_id: instance?.id || 0,
      module_id: item.module_id,
      category_id: item.category_id,
      impact_scope: item.impact_scope,
      is_exam_window: item.is_exam_window,
      severity_overridden_reason: item.severity_overridden_reason,
      severity: item.severity,
      resolution_code_id: item.resolution_code_id,
      resolution_detail: item.resolution_detail,
    });
  }

  async function confirm() {
    if (
      !result?.feedback_id ||
      !decision ||
      saving ||
      (decision !== "new" && !chosen)
    )
      return;
    if (decision === "reuse" && !reuse?.product_instance_id) {
      setError("กรุณาเลือกผลิตภัณฑ์ของลูกค้าปัจจุบันก่อนใช้ข้อมูลเดิม");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const saved = await api<{ reuse_values: ReuseValues | null }>(
        `/tickets/similarity-feedback/${result.feedback_id}`,
        {
          method: "POST",
          body: JSON.stringify({
            decision,
            chosen_ticket_id: decision === "new" ? null : chosen,
            ticket_id: ticketId || null,
            reuse_values: decision === "reuse" ? reuse : null,
          }),
        },
      );
      if (decision === "reuse" && saved.reuse_values) {
        if (!ticketId && saved.reuse_values.product_instance_id !== instanceId)
          skipInstance.current = saved.reuse_values.product_instance_id;
        callbacks.current.onReuse?.(saved.reuse_values);
      }
      setConfirmed(true);
      callbacks.current.onState?.(result.feedback_id, false);
      setNotice(
        ticketId
          ? "บันทึกผลการเลือกกับเคสแล้ว"
          : "ยืนยันแล้ว ผลการเลือกจะผูกกับเคสเมื่อบันทึก",
      );
      if (ticketId) callbacks.current.onApplied?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "บันทึกผลการเลือกไม่สำเร็จ");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section
      className="related-cases similarity-panel"
      aria-label="เคสที่คล้ายกัน"
    >
      <div className="related-heading">
        <h3>เคสที่คล้ายกัน</h3>
        <Button
          type="button"
          disabled={loading || saving}
          onClick={() => setRetry((n) => n + 1)}
        >
          ค้นหาเคสคล้ายอีกครั้ง
        </Button>
      </div>
      {loading && <p role="status">กำลังค้นหาเคสที่คล้ายกัน...</p>}
      {query.length < SIM_MIN_QUERY && (
        <p>กรอกหัวข้อหรือรายละเอียดอย่างน้อย {SIM_MIN_QUERY} ตัวอักษร ระบบจะหาเคสที่คล้ายกันให้</p>
      )}
      {result?.available && result.items.length === 0 && (
        <p>ยังไม่พบเคสที่คล้ายกัน</p>
      )}
      {result?.items.map((item) => (
        <div className="related-case" key={item.id}>
          <span className="match-score">{item.score}%</span>
          <div className="related-subject">
            <strong>
              {item.ticket_no} · {item.subject}
            </strong>
            <small>
              แหล่งที่มา: เคส · {statusNames[item.status] || item.status} · {item.hint}
            </small>
            <small>
              {item.product} · {item.customer} · ผู้รับผิดชอบ:{" "}
              {item.assignee || "ยังไม่ระบุ"}
            </small>
            <small>
              ล่าสุด: {formatDateTime(item.last_activity)}
            </small>
          </div>
          <label>
            <input
              type="radio"
              name={`similar-ticket-${ticketId || "capture"}`}
              disabled={confirmed || saving}
              checked={chosen === item.id}
              onChange={() => choose(item.id)}
            />
            เลือกเคสนี้
          </label>
          <Link href={href(`/cases/${item.id}`)}>ดูเคส</Link>
          {item.reopenable && !ticketId && props.onReopened && (
            <div className="similarity-reopen">
              <p>
                ลูกค้ารายนี้เพิ่งปิดเคสนี้ไปไม่เกิน 14 วัน ถ้าเป็นปัญหาเดิมให้เปิดเคสเดิมใหม่แทนการสร้างเคสใหม่
              </p>
              {reopening === item.id ? (
                <>
                  <label>
                    ลูกค้าแจ้งว่ายังพบปัญหาอะไร <span className="required">*</span>
                    <Input
                      value={reopenReason}
                      maxLength={20000}
                      onChange={setReopenReason}
                    />
                  </label>
                  <Button
                    type="button"
                    variant="primary"
                    disabled={!reopenReason.trim() || saving}
                    onClick={() => reopen(item.id)}
                  >
                    ยืนยันเปิดเคสเดิมใหม่
                  </Button>
                  {reopenError && (
                    <p role="alert" className="form-error">{reopenError}</p>
                  )}
                </>
              ) : (
                <Button type="button" onClick={() => setReopening(item.id)}>
                  เปิดเคสเดิมใหม่
                </Button>
              )}
            </div>
          )}
        </div>
      ))}
      {result?.feedback_id && (
        <fieldset
          className="similarity-decision"
          disabled={confirmed || saving}
        >
          <legend>
            {result.decision_required
              ? "ถ้าเป็นเคสเดิม ให้เลือกเคสด้านบน ถ้าไม่ใช่ กดสร้างเคสได้เลย"
              : "เลือกแนวทาง (ถ้าต้องการ)"}
          </legend>
          {(
            [
              ["link", "เป็นเรื่องเดียวกับเคสที่เลือก — เชื่อมเคสเข้าด้วยกัน"],
              ["reuse", "วิธีแก้เหมือนกัน — คัดลอกวิธีแก้จากเคสที่เลือก"],
            ] as const
          ).map(([key, label]) => (
            <label key={key}>
              <input
                type="radio"
                name={`similar-decision-${ticketId || "capture"}`}
                checked={decision === key}
                onChange={() => setDecision(key)}
              />
              {label}
            </label>
          ))}
          {decision === "reuse" && reuse && (
            <div className="detail-grid">
              <label>
                ผลิตภัณฑ์ของลูกค้าปัจจุบัน
                <SelectControl
                  value={reuse.product_instance_id || ""}
                  disabled={!instances.length}
                  onValueChange={(value) =>
                    setReuse({
                      ...reuse,
                      product_instance_id: Number(value),
                      module_id: null,
                      category_id: null,
                    })
                  }
                >
                  <option value="">{instancePlaceholder}</option>
                  {instances.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name} · {item.environment}
                    </option>
                  ))}
                </SelectControl>
              </label>
              <label>
                โมดูล
                <SelectControl
                  value={reuse.module_id || ""}
                  disabled={!options?.modules.length}
                  onValueChange={(value) =>
                    setReuse({
                      ...reuse,
                      module_id: Number(value) || null,
                      category_id: null,
                    })
                  }
                >
                  <option value="">
                    {optionPlaceholder ??
                      (options?.modules.length
                        ? "ยังไม่ระบุ"
                        : "ผลิตภัณฑ์นี้ไม่มีโมดูล")}
                  </option>
                  {options?.modules.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </SelectControl>
              </label>
              <label>
                หมวดหมู่
                <SelectControl
                  value={reuse.category_id || ""}
                  disabled={!categories?.length}
                  onValueChange={(value) =>
                    setReuse({
                      ...reuse,
                      category_id: Number(value) || null,
                    })
                  }
                >
                  <option value="">
                    {optionPlaceholder ??
                      (categories?.length
                        ? "ยังไม่ระบุ"
                        : "ไม่มีหมวดหมู่ให้เลือก")}
                  </option>
                  {categories?.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </SelectControl>
              </label>
              <label>
                ขอบเขตผลกระทบ
                <SelectControl
                  value={reuse.impact_scope || ""}
                  onValueChange={(value) =>
                    setReuse({
                      ...reuse,
                      impact_scope: (value ||
                        null) as ReuseValues["impact_scope"],
                    })
                  }
                >
                  <option value="">เลือกขอบเขตผลกระทบ</option>
                  <option value="organization">ทั้งองค์กร / ทั้งห้องสอบ</option>
                  <option value="group">บางกลุ่ม</option>
                  <option value="single_user">ผู้ใช้รายเดียว</option>
                  <option value="non_disruptive">ไม่กระทบการใช้งาน</option>
                </SelectControl>
              </label>
              <label>
                ระหว่างสอบจริง
                <SelectControl
                  value={
                    reuse.is_exam_window === null
                      ? ""
                      : String(reuse.is_exam_window)
                  }
                  onValueChange={(value) =>
                    setReuse({
                      ...reuse,
                      is_exam_window: value === "" ? null : value === "true",
                    })
                  }
                >
                  <option value="">ตรวจจากปฏิทิน</option>
                  <option value="true">ใช่</option>
                  <option value="false">ไม่ใช่</option>
                </SelectControl>
              </label>
              <label>
                เหตุผลปรับความรุนแรง
                <TextArea
                  value={reuse.severity_overridden_reason || ""}
                  maxLength={2000}
                  onValueChange={(value) =>
                    setReuse({
                      ...reuse,
                      severity_overridden_reason: value || null,
                    })
                  }
                />
              </label>
              <label>
                ความรุนแรง
                <SelectControl
                  value={reuse.severity || ""}
                  onValueChange={(value) =>
                    setReuse({
                      ...reuse,
                      severity: (value || null) as ReuseValues["severity"],
                    })
                  }
                >
                  <option value="">ยังไม่ระบุ</option>
                  {["S1", "S2", "S3", "S4"].map((value) => (
                    <option key={value}>{value}</option>
                  ))}
                </SelectControl>
              </label>
              <label>
                วิธีแก้
                <SelectControl
                  value={reuse.resolution_code_id || ""}
                  onValueChange={(value) =>
                    setReuse({
                      ...reuse,
                      resolution_code_id: Number(value) || null,
                    })
                  }
                >
                  <option value="">ยังไม่ระบุ</option>
                  {solutions.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </SelectControl>
              </label>
              <label>
                ขั้นตอนการแก้
                <TextArea
                  value={reuse.resolution_detail || ""}
                  maxLength={20000}
                  onValueChange={(value) =>
                    setReuse({
                      ...reuse,
                      resolution_detail: value || null,
                    })
                  }
                />
              </label>
            </div>
          )}
          {!chosen && (
            <p className="routing-note">
              เลือกวงกลม “เลือกเคสนี้” จากรายการด้านบนก่อน แล้วจึงยืนยันตัวเลือก
            </p>
          )}
          <Button
            type="button"
            disabled={!decision || (decision !== "new" && !chosen)}
            onClick={confirm}
          >
            {saving ? "กำลังบันทึก..." : "ยืนยันการเลือก"}
          </Button>
        </fieldset>
      )}
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
