"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import { AppShell } from "@/components/layout/app-shell";
import { useSession } from "@/components/providers/session-provider";
import { SelectControl } from "@/components/ui/company-fields";
import { Button, ErrorState } from "@/components/ui/primitives";
import { api } from "@/lib/api";

type Embed = {
  url: string;
  expires_at: string;
  team_id: number | null;
  team_locked: boolean;
  teams: { id: number; name: string }[];
  refreshed_at: string | null;
  grid_rows: number;
};

const ROLE_NAMES: Record<string, string> = {
  Executive: "ผู้บริหาร",
  Admin: "ผู้ดูแลระบบ",
  "Team Lead": "หัวหน้าทีม",
};

/** Metabase grid: 24 columns, row height grows with width (min ~47px) + filter bar and footer. */
function frameHeight(width: number, rows: number) {
  if (width < 752 || !rows) return undefined; // Metabase stacks cards on narrow screens: keep CSS height
  return Math.ceil(rows * Math.max(47, width / 24) + 150);
}

const when = (value: string | null) =>
  value
    ? new Date(value).toLocaleString("th-TH", { dateStyle: "medium", timeStyle: "short" })
    : "ยังไม่เคยรีเฟรช";

/**
 * DSH-03/04/06: a Metabase dashboard embedded with a link ISMS signs per request.
 * The role check and the team lock happen on the server; this page only shows
 * what the server allows. Links last 10 minutes, so an expired page re-signs
 * when the user comes back to it.
 */
export function ReportEmbed({
  dashboard,
  title,
  description,
  roles,
}: {
  dashboard: "executive" | "team" | "customers";
  title: string;
  description: string;
  roles: string[];
}) {
  const { session } = useSession();
  const allowed = !!session && roles.includes(session.role);
  const [team, setTeam] = useState("0"),
    [embed, setEmbed] = useState<Embed | null>(null),
    [error, setError] = useState(""),
    [version, setVersion] = useState(0);
  const expires = useRef(0);
  const [height, setHeight] = useState<number>();
  const observer = useRef<ResizeObserver | null>(null);
  const rows = embed?.grid_rows ?? 0;
  const frameRef = useCallback(
    (node: HTMLIFrameElement | null) => {
      observer.current?.disconnect();
      if (!node) return;
      const measure = () => setHeight(frameHeight(node.clientWidth, rows));
      observer.current = new ResizeObserver(measure);
      observer.current.observe(node);
      measure();
    },
    [rows],
  );
  const reload = useCallback(() => setVersion((value) => value + 1), []);

  useEffect(() => {
    if (!allowed) return;
    const controller = new AbortController();
    const query = dashboard === "executive" ? "" : `?team_id=${team}`;
    api<Embed>(`/reports/embed/${dashboard}${query}`, { signal: controller.signal })
      .then((data) => {
        expires.current = new Date(data.expires_at).getTime();
        setError("");
        setEmbed(data);
      })
      .catch((e) => !controller.signal.aborted && setError(e.message));
    return () => controller.abort();
  }, [allowed, dashboard, team, version]);
  useEffect(() => {
    const again = () => {
      if (document.visibilityState === "visible" && expires.current && Date.now() > expires.current - 30_000) reload();
    };
    document.addEventListener("visibilitychange", again);
    window.addEventListener("focus", again);
    return () => {
      document.removeEventListener("visibilitychange", again);
      window.removeEventListener("focus", again);
    };
  }, [reload]);

  return (
    <AppShell title={title}>
      <div className="page-heading">
        <div>
          <h1>{title}</h1>
          <p>{description}</p>
          {embed && (
            <p className="field-hint">
              ข้อมูลอัปเดตล่าสุด {when(embed.refreshed_at)} · ระบบสรุปตัวเลขใหม่ทุก 5 นาที
              {embed.team_locked && " · แสดงเฉพาะทีมของคุณ"}
            </p>
          )}
        </div>
        {allowed && (
          <div className="flex items-end gap-2">
            {embed && embed.teams.length > 0 && (
              <label className="sort-control">
                ทีม
                <SelectControl value={team} onValueChange={setTeam} aria-label="ทีม">
                  <option value="0">ทุกทีม</option>
                  {embed.teams.map((row) => (
                    <option key={row.id} value={String(row.id)}>
                      {row.name}
                    </option>
                  ))}
                </SelectControl>
              </label>
            )}
            <Button onClick={reload} aria-label="โหลดแดชบอร์ดใหม่">
              <RefreshCw size={15} aria-hidden /> โหลดใหม่
            </Button>
          </div>
        )}
      </div>
      {!allowed ? (
        <section className="surface detail-card" role="alert">
          <h2>ไม่มีสิทธิ์ดูรายงานนี้</h2>
          <p>
            รายงานนี้เปิดดูได้เฉพาะ{roles.map((role) => ROLE_NAMES[role] ?? role).join(" ")} หากต้องการดู
            โปรดติดต่อผู้ดูแลระบบ
          </p>
        </section>
      ) : error ? (
        <ErrorState message={error} onRetry={reload} />
      ) : embed ? (
        <section className="surface report-embed">
          <iframe
            key={embed.url}
            ref={frameRef}
            src={embed.url}
            style={height ? { height } : undefined}
            title={title}
            className="report-embed-frame"
            referrerPolicy="no-referrer"
          />
        </section>
      ) : (
        <section className="surface detail-card">
          <p className="text-muted">กำลังโหลดแดชบอร์ด…</p>
        </section>
      )}
    </AppShell>
  );
}
