"use client";
import { useEffect, useState } from "react";
import {
  ArrowUpRight,
  CornerDownLeft,
  UserCheck,
  Clock3,
  GitBranch,
} from "lucide-react";
import { Button, ErrorState, TableSkeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import {
  type RoutingState,
  routingNames,
  routingDate,
  duration,
  tierLabel,
} from "@/lib/routing-types";
const SUCCESS_MESSAGES: Record<string, string> = {
  respond: "เริ่มดำเนินการแล้ว เคสอยู่ในความรับผิดชอบของคุณ",
  "self-assign": "รับเคสแล้ว",
  assign: "มอบหมายเคสแล้ว",
  handoff: "ส่งต่อเคสแล้ว ผู้รับได้รับแจ้งเตือน",
  return: "ส่งงานกลับแล้ว",
};

// Reasons recorded in English before the Thai wording was introduced.
const legacyReasons: Record<string, string> = {
  "Picked from the queue": "รับเคสจากคิว",
  "Operator acknowledged the case": "รับทราบและเริ่มตรวจสอบ",
};

export function RoutingPanel({
  ticketId,
  revision,
  onChanged,
}: {
  ticketId: number;
  revision: string;
  onChanged: () => void;
}) {
  const [state, setState] = useState<RoutingState | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [action, setAction] = useState(""),
    [recipient, setRecipient] = useState(""),
    [reason, setReason] = useState(""),
    [checked, setChecked] = useState(""),
    [requested, setRequested] = useState(""),
    [retry, setRetry] = useState(0),
    [message, setMessage] = useState("");
  useEffect(() => {
    const c = new AbortController();
    api<RoutingState>(`/tickets/${ticketId}/routing`, { signal: c.signal })
      .then((s) => {
        setState(s);
        setError("");
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e.message);
      });
    return () => c.abort();
  }, [ticketId, revision, retry]);
  async function send(requested_kind: string) {
    if (!state) return;
    // One "transfer" form: a person in a lower tier means escalate (ESC-02),
    // someone in the same tier means assign (ESC-07).
    const picked = state.eligible_users.find((u) => u.id === Number(recipient));
    const kind =
      requested_kind === "transfer"
        ? picked && picked.default_tier < state.tier
          ? "handoff"
          : "assign"
        : requested_kind;
    const tier = picked?.default_tier ?? state.tier;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const body: Record<string, unknown> = { expected_version: state.version };
      if (kind === "handoff")
        Object.assign(body, {
          tier,
          assignee_id: Number(recipient),
          reason,
          checked,
          requested,
        });
      if (kind === "assign")
        Object.assign(body, { assignee_id: Number(recipient), reason });
      if (kind === "return")
        Object.assign(body, { event_id: state.return_event_id, reason });
      setState(
        await api<RoutingState>(`/tickets/${ticketId}/${kind}`, {
          method: "POST",
          body: JSON.stringify(body),
        }),
      );
      setAction("");
      setRecipient("");
      setReason("");
      setChecked("");
      setRequested("");
      setMessage(SUCCESS_MESSAGES[kind] ?? "บันทึกแล้ว");
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "บันทึกไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  }
  if (!state)
    return (
      <section className="surface routing-panel">
        {error ? (
          <ErrorState message={error} onRetry={() => setRetry((x) => x + 1)} />
        ) : (
          <TableSkeleton />
        )}
      </section>
    );
  const sameTier = state.permissions.assign
    ? state.eligible_users.filter((u) => u.default_tier === state.tier)
    : [];
  const higherTiers = state.permissions.handoff
    ? [1, 0]
        .filter((t) => t < state.tier)
        .map((t) => ({
          tier: t,
          users: state.eligible_users.filter((u) => u.default_tier === t),
        }))
    : [];
  const picked = state.eligible_users.find((u) => u.id === Number(recipient));
  const escalating = action === "transfer" && !!picked && picked.default_tier < state.tier;
  const hasChoices =
    sameTier.length > 0 || higherTiers.some((group) => group.users.length > 0);
  return (
    <section
      className="surface routing-panel"
      aria-label="การส่งต่อเคส"
    >
      <div className="routing-heading">
        <div>
          <h2>
            <GitBranch size={18} /> การส่งต่อเคส
          </h2>
          <p>
            ใครกำลังทำเคสนี้ และส่งต่อให้ใคร · เจ้าของเคสยังเป็นคนคุยกับลูกค้าเสมอ
          </p>
        </div>
        <span className="routing-tier">{tierLabel(state.tier)}</span>
      </div>
      <dl className="routing-ownership">
        <div>
          <dt>เจ้าของเคส (คนคุยกับลูกค้า)</dt>
          <dd>{state.owner?.name || "ยังไม่ระบุ"}</dd>
        </div>
        <div>
          <dt>ผู้ดำเนินการตอนนี้</dt>
          <dd>
            {state.assignee?.name || "ยังไม่มีผู้รับ"}
            <small className="routing-who-tier">{tierLabel(state.tier)}</small>
          </dd>
        </div>
        <div>
          <dt>การตอบสนองครั้งแรก</dt>
          <dd>
            {state.first_response_at
              ? routingDate(state.first_response_at)
              : "ยังไม่ตอบสนอง"}
          </dd>
        </div>
      </dl>
      <div className="routing-actions">
        {state.permissions.self_assign && (
          <Button disabled={busy} onClick={() => send("self-assign")}>
            <UserCheck size={16} />
            รับเคสนี้
          </Button>
        )}
        {state.permissions.respond && (
          <Button
            variant="primary"
            disabled={busy}
            onClick={() => send("respond")}
          >
            เริ่มดำเนินการ
          </Button>
        )}
        {(state.permissions.handoff || state.permissions.assign) && (
          <Button
            onClick={() => {
              setAction("transfer");
              setRecipient("");
            }}
          >
            <ArrowUpRight size={16} />
            ส่งต่อ / มอบหมาย
          </Button>
        )}
        {state.permissions.return_case && (
          <Button variant="primary" onClick={() => setAction("return")}>
            <CornerDownLeft size={16} />
            ส่งงานกลับ
          </Button>
        )}
      </div>
      {error && (
        <div role="alert" className="routing-error">
          {error}{" "}
          <Button
            size="sm"
            onClick={() => {
              setAction("");
              setRetry((x) => x + 1);
            }}
          >
            โหลดข้อมูลล่าสุด
          </Button>
        </div>
      )}
      {message && (
        <p role="status" className="routing-success">
          {message}
        </p>
      )}
      {action && (
        <form
          className="routing-form"
          onSubmit={(e) => {
            e.preventDefault();
            void send(action);
          }}
        >
          <h3>
            {action === "return"
              ? `ส่งงานกลับไปที่ ${state.return_to?.name ?? `คิวของ ${tierLabel(state.return_to?.tier ?? 2)}`}`
              : escalating
                ? `ส่งต่อไป ${tierLabel(picked!.default_tier)}`
                : "ส่งต่อ / มอบหมาย"}
          </h3>
          {action === "return" && (
            <p className="routing-note">
              ใช้เมื่อตรวจหรือแก้ฝั่งคุณเสร็จแล้ว (หรือทำต่อไม่ได้)
              เคสจะกลับไปให้ทีมที่ส่งมาตรวจผล แจ้งลูกค้า และปิดเคสต่อ
            </p>
          )}
          {action === "transfer" && (
            <>
              <p className="routing-note">
                เลือกคนในทีมเดียวกันเพื่อมอบหมายงาน หรือเลือกคนใน Tier
                ที่สูงขึ้นเพื่อส่งต่อ (ต้องเล่าสิ่งที่ตรวจแล้วให้ปลายทาง)
              </p>
              <label>
                ผู้รับงาน *
                <select
                  required
                  value={recipient}
                  onChange={(e) => setRecipient(e.target.value)}
                >
                  <option value="">เลือกผู้รับงาน</option>
                  {sameTier.length > 0 && (
                    <optgroup label={`มอบหมายในทีมเดียวกัน · ${tierLabel(state.tier)}`}>
                      {sameTier.map((u) => (
                        <option key={u.id} value={u.id}>
                          {u.name} · Tier {u.default_tier}
                        </option>
                      ))}
                    </optgroup>
                  )}
                  {higherTiers
                    .filter((group) => group.users.length > 0)
                    .map((group) => (
                      <optgroup
                        key={group.tier}
                        label={`ส่งต่อไป ${tierLabel(group.tier)}`}
                      >
                        {group.users.map((u) => (
                          <option key={u.id} value={u.id}>
                            {u.name} · Tier {u.default_tier}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                </select>
                {!hasChoices && (
                  <small>
                    ไม่มีผู้พร้อมรับงาน กรุณาให้ Admin ตรวจทีมและ Tier
                    ของผลิตภัณฑ์
                  </small>
                )}
              </label>
            </>
          )}
          <label>
            {action === "return"
              ? "ผลการตรวจ / สิ่งที่แก้แล้ว และสิ่งที่ต้องทำต่อ"
              : "เหตุผลในการส่งงาน"}{" "}
            *
            <textarea
              required
              maxLength={5000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={3}
            />
          </label>
          {escalating && (
            <>
              <label>
                สิ่งที่ตรวจสอบไปแล้ว *
                <textarea
                  required
                  maxLength={5000}
                  value={checked}
                  onChange={(e) => setChecked(e.target.value)}
                  rows={3}
                />
              </label>
              <label>
                สิ่งที่ต้องการให้ช่วย *
                <textarea
                  required
                  maxLength={5000}
                  value={requested}
                  onChange={(e) => setRequested(e.target.value)}
                  rows={3}
                />
              </label>
            </>
          )}
          <div className="routing-actions">
            <Button
              type="submit"
              variant="primary"
              disabled={
                busy ||
                !reason.trim() ||
                (action === "transfer" && !recipient) ||
                (escalating && (!checked.trim() || !requested.trim()))
              }
            >
              {busy ? "กำลังบันทึก..." : "ยืนยันส่งงาน"}
            </Button>
            <Button disabled={busy} onClick={() => setAction("")}>
              ยกเลิก
            </Button>
          </div>
        </form>
      )}
      <div className="routing-times">
        {[2, 1, 0].map((t) => (
          <div key={t}>
            <Clock3 size={16} />
            <span>{tierLabel(t)}</span>
            <strong>{duration(state.seconds_by_tier[String(t)] || 0)}</strong>
          </div>
        ))}
      </div>
      <p className="routing-note">
        เวลาที่เคสอยู่ในแต่ละ Tier (นับต่อเนื่องรวมช่วงรอ จึงไม่เท่ากับเวลา SLA)
        {state.intervals.some((i) => i.is_estimated)
          ? " · ช่วงก่อนเริ่มใช้ระบบส่งต่อเป็นค่าประมาณจากวันที่สร้างเคส"
          : ""}
      </p>
      <h3>ประวัติการส่งงาน</h3>
      {!state.events.length ? (
        <p className="routing-note">ยังไม่มีการส่งต่อเคส</p>
      ) : (
        <ol className="routing-timeline">
          {[...state.events].reverse().map((event) => (
            <li key={event.id}>
              <div className="routing-event-heading">
                <strong>
                  {routingNames[event.kind] || event.kind} ·{" "}
                  {event.from_tier === event.to_tier
                    ? `Tier ${event.to_tier}`
                    : `Tier ${event.from_tier} → Tier ${event.to_tier}`}
                </strong>
                <time>{routingDate(event.created_at)}</time>
              </div>
              <p>
                {event.from_user?.name === event.to_user?.name
                  ? event.to_user?.name || "ยังไม่มีผู้รับ"
                  : `${event.from_user?.name || "ยังไม่มีผู้รับ"} → ${event.to_user?.name || "ยังไม่มีผู้รับ"}`}{" "}
                · โดย {event.actor?.name || "ระบบอัตโนมัติ"}
              </p>
              <dl>
                <dt>เหตุผล</dt>
                <dd>{legacyReasons[event.reason] || event.reason}</dd>
                {event.checked && (
                  <>
                    <dt>ตรวจสอบแล้ว</dt>
                    <dd>{event.checked}</dd>
                  </>
                )}
                {event.requested && (
                  <>
                    <dt>ขอให้ช่วย</dt>
                    <dd>{event.requested}</dd>
                  </>
                )}
              </dl>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
