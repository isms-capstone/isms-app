"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { CloudOff, RefreshCw, CheckCircle2 } from "lucide-react";
import { useSession } from "@/components/providers/session-provider";
import {
  OFFLINE_EVENT,
  flushQueuedCases,
  queuedCases,
  type FlushResult,
} from "@/lib/offline-cases";

const RETRY_MS = 30_000;

/** NFR-04: shows the connection state and sends cases captured offline when it returns. */
export function OfflineSync() {
  const { session, preview, href } = useSession();
  const userId = session?.id;
  const [online, setOnline] = useState(true);
  const [waiting, setWaiting] = useState(0);
  const [lastError, setLastError] = useState("");
  const [done, setDone] = useState<FlushResult | null>(null);

  const refresh = useCallback(() => {
    if (!userId) return;
    const items = queuedCases(userId);
    setWaiting(items.length);
    setLastError(items.find((item) => item.last_error)?.last_error ?? "");
  }, [userId]);

  const flush = useCallback(async () => {
    if (!userId || preview || !navigator.onLine) return;
    const result = await flushQueuedCases(userId);
    if (result.sent.length || result.asDraft.length) setDone(result);
    refresh();
  }, [userId, preview, refresh]);

  useEffect(() => {
    if (!userId) return;
    // Deferred so the first state update does not run inside the effect body.
    const first = setTimeout(() => {
      setOnline(navigator.onLine);
      refresh();
      flush();
    }, 0);
    const goOnline = () => {
      setOnline(true);
      flush();
    };
    const goOffline = () => setOnline(false);
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", goOffline);
    window.addEventListener(OFFLINE_EVENT, refresh);
    window.addEventListener("storage", refresh);
    const timer = setInterval(flush, RETRY_MS);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
      window.removeEventListener("online", goOnline);
      window.removeEventListener("offline", goOffline);
      window.removeEventListener(OFFLINE_EVENT, refresh);
      window.removeEventListener("storage", refresh);
    };
  }, [userId, flush, refresh]);

  if (preview || !userId) return null;
  if (!online || waiting > 0)
    return (
      <div className={`offline-banner${online ? " is-online" : ""}`} role="status">
        {online ? <RefreshCw size={14} /> : <CloudOff size={14} />}
        <span>
          {online
            ? `มี ${waiting} เคสที่บันทึกตอนออฟไลน์ กำลังส่งเข้าระบบ`
            : `ออฟไลน์อยู่ · เคสที่สร้างตอนนี้จะเก็บไว้ในเครื่องและส่งให้อัตโนมัติเมื่อกลับมาออนไลน์${waiting ? ` (รอส่ง ${waiting} เคส)` : ""}`}
          {online && lastError && ` · ครั้งล่าสุดส่งไม่สำเร็จ: ${lastError}`}
        </span>
        {online && (
          <button type="button" onClick={flush}>
            ส่งตอนนี้
          </button>
        )}
      </div>
    );
  if (done)
    return (
      <div className="offline-banner is-done" role="status">
        <CheckCircle2 size={14} />
        <span>
          ส่งเคสที่บันทึกตอนออฟไลน์แล้ว:{" "}
          {[...done.sent, ...done.asDraft].map((ticket, index) => (
            <span key={ticket.id}>
              {index > 0 && ", "}
              <Link href={href(`/cases/${ticket.id}`)}>
                {ticket.ticket_no || `ร่าง #${ticket.id}`}
              </Link>
            </span>
          ))}
          {done.asDraft.length > 0 &&
            ` · ${done.asDraft.length} เคสเก็บเป็นร่าง กรุณาตรวจเคสที่คล้ายกันแล้วกดสร้างเคสในหน้า งานของฉัน`}
        </span>
        <button type="button" onClick={() => setDone(null)}>
          ปิด
        </button>
      </div>
    );
  return null;
}
