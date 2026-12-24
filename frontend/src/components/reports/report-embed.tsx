"use client";
import Link from "next/link";
import { type CSSProperties, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  CalendarRange,
  FileDown,
  FilterX,
  Package,
  RefreshCw,
  TrendingDown,
  TrendingUp,
  UsersRound,
} from "lucide-react";
import { AppShell } from "@/components/layout/app-shell";
import { useSession } from "@/components/providers/session-provider";
import { SelectControl } from "@/components/ui/company-fields";
import { Button, ErrorState, cx } from "@/components/ui/primitives";
import { api } from "@/lib/api";

type Option = { value: string; label: string };
type Embed = {
  url: string;
  expires_at: string;
  team_id: number | null;
  team_locked: boolean;
  teams: { id: number; name: string }[];
  refreshed_at: string | null;
  grid_rows: number;
  months: Option[];
  products: string[];
};
type Tile = {
  key: string;
  label: string;
  value: number | null;
  unit: "cases" | "percent" | "minutes" | "hours";
  hint: string;
  previous: number | null;
  better: "up" | "down" | null;
  alert: boolean;
};
type Summary = {
  month: string;
  month_label: string;
  previous_label: string;
  now: Tile[];
  monthly: Tile[];
};
type Change = { text: string; tone: "good" | "bad" | "neutral"; up?: boolean };

const ROLE_NAMES: Record<string, string> = {
  Executive: "ผู้บริหาร",
  Admin: "ผู้ดูแลระบบ",
  "Team Lead": "หัวหน้าทีม",
};
/** Live cards that open the matching work queue. */
const TILE_LINKS: Record<string, string> = { unassigned: "/unassigned" };
const SERIOUS = new Set(["overdue", "s1"]);

const when = (value: string | null) =>
  value
    ? new Date(value).toLocaleString("th-TH", { dateStyle: "medium", timeStyle: "short" })
    : "ยังไม่เคยรีเฟรช";
const number = (value: number, digits = 0) =>
  value.toLocaleString("th-TH", { maximumFractionDigits: digits, minimumFractionDigits: 0 });

function show(value: number | null, unit: Tile["unit"]) {
  if (value === null) return "—";
  if (unit === "percent") return `${number(value * 100)}%`;
  if (unit === "minutes") {
    // Short on purpose: "59 นาที", "4.2 ชม." — never "4 ชม. 10 นาที", which wraps in a card.
    return value < 60 ? `${number(value)} นาที` : `${number(value / 60, 1)} ชม.`;
  }
  if (unit === "hours") return `${number(value, 1)} ชม.`;
  return `${number(value)} เคส`;
}

/** "เดือนก่อน 40 เคส · เพิ่ม 35" — a plain sentence instead of a percent of a percent. */
function compare(tile: Tile): Change {
  if (tile.value === null) return { text: "เดือนนี้ยังไม่มีข้อมูล", tone: "neutral" };
  if (tile.previous === null) return { text: "เดือนก่อนไม่มีข้อมูลให้เทียบ", tone: "neutral" };
  const scale = tile.unit === "percent" ? 100 : 1;
  const diff = (tile.value - tile.previous) * scale;
  const before = `เดือนก่อน ${show(tile.previous, tile.unit)}`;
  const step = tile.unit === "hours" ? 0.05 : 0.5;
  if (Math.abs(diff) < step) return { text: `${before} · เท่าเดิม`, tone: "neutral" };
  const amount =
    tile.unit === "percent"
      ? `${number(Math.abs(diff))} จุด`
      : tile.unit === "cases"
        ? number(Math.abs(diff))
        : show(Math.abs(diff), tile.unit);
  // Times read as faster/slower; everything else as more/less.
  const timed = tile.unit === "minutes" || tile.unit === "hours";
  const word = timed ? (diff > 0 ? "ช้าลง" : "เร็วขึ้น") : diff > 0 ? "เพิ่ม" : "ลด";
  const text = `${before} · ${word} ${amount}`;
  if (!tile.better) return { text, tone: "neutral", up: diff > 0 };
  const good = diff > 0 === (tile.better === "up");
  return { text, tone: good ? "good" : "bad", up: diff > 0 };
}

function SummaryTile({ tile, live }: { tile: Tile; live: boolean }) {
  const change = live ? null : compare(tile);
  const tone = live && tile.alert ? (SERIOUS.has(tile.key) ? "critical" : "warning") : "neutral";
  const body = (
    <>
      <span className="report-tile-label">{tile.label}</span>
      <strong className="report-tile-value">{show(tile.value, tile.unit)}</strong>
      {change ? (
        <span className={cx("report-tile-change", `is-${change.tone}`)}>
          {change.up !== undefined &&
            (change.up ? <TrendingUp size={14} aria-hidden /> : <TrendingDown size={14} aria-hidden />)}
          {change.text}
        </span>
      ) : (
        <span className="report-tile-hint">{tile.hint}</span>
      )}
    </>
  );
  const link = live && tile.value ? TILE_LINKS[tile.key] : undefined;
  const className = cx("report-tile", `is-${tone}`, link && "is-link");
  return link ? (
    <Link href={link} className={className} title={tile.hint}>
      {body}
    </Link>
  ) : (
    <div className={className} title={tile.hint}>
      {body}
    </div>
  );
}

/**
 * Metabase grid: 24 columns, row height grows with width (min ~47px), plus a 48px top
 * strip and the footer. The top strip only holds Metabase's own download button (it
 * cannot be turned off on the free edition), so the frame is shifted up by CROP to hide
 * it; the page's "บันทึก PDF" button is the single way to export.
 */
const CROP = 44;
function frameHeight(width: number, rows: number) {
  if (width < 752 || !rows) return undefined; // Metabase stacks cards on narrow screens: keep CSS height
  return Math.ceil(rows * Math.max(47, width / 24) + 48 + 80);
}

/**
 * DSH-03/04/06: summary cards from ISMS, then the Metabase dashboard embedded with a
 * link ISMS signs per request. Filters live here (not inside Metabase) and reach the
 * dashboard in the URL; the team stays locked inside the signed token.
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
    [monthFrom, setMonthFrom] = useState(""),
    [monthTo, setMonthTo] = useState(""),
    [product, setProduct] = useState(""),
    [embed, setEmbed] = useState<Embed | null>(null),
    [summary, setSummary] = useState<Summary | null>(null),
    [error, setError] = useState(""),
    [version, setVersion] = useState(0);
  const expires = useRef(0);
  const reload = useCallback(() => setVersion((value) => value + 1), []);
  const teamQuery = dashboard === "executive" ? "" : `team_id=${team}`;

  useEffect(() => {
    if (!allowed) return;
    const controller = new AbortController();
    api<Embed>(`/reports/embed/${dashboard}${teamQuery ? `?${teamQuery}` : ""}`, { signal: controller.signal })
      .then((data) => {
        expires.current = new Date(data.expires_at).getTime();
        setError("");
        setEmbed(data);
      })
      .catch((e) => !controller.signal.aborted && setError(e.message));
    return () => controller.abort();
  }, [allowed, dashboard, teamQuery, version]);

  useEffect(() => {
    if (!allowed) return;
    const controller = new AbortController();
    const query = new URLSearchParams(teamQuery);
    if (monthTo) query.set("month", monthTo);
    if (product) query.set("product", product);
    api<Summary>(`/reports/summary/${dashboard}?${query}`, { signal: controller.signal })
      .then(setSummary)
      .catch(() => !controller.signal.aborted && setSummary(null));
    return () => controller.abort();
  }, [allowed, dashboard, teamQuery, monthTo, product, version]);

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

  const src = useMemo(() => {
    if (!embed) return "";
    const [base, hash] = embed.url.split("#");
    const query = new URLSearchParams();
    if (monthFrom) query.set("month_from", monthFrom);
    if (monthTo) query.set("month_to", monthTo);
    if (product) query.set("product", product);
    const hidden = "hide_parameters=month_from,month_to,product";
    return `${base}${query.size ? `?${query}` : ""}#${hash}&${hidden}`;
  }, [embed, monthFrom, monthTo, product]);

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

  const chooseFrom = (value: string) => {
    setMonthFrom(value);
    if (value && monthTo && value > monthTo) setMonthTo(value);
  };
  const chooseTo = (value: string) => {
    setMonthTo(value);
    if (value && monthFrom && value < monthFrom) setMonthFrom(value);
  };
  const filtered = monthFrom || monthTo || product || team !== "0";
  const clear = () => {
    setMonthFrom("");
    setMonthTo("");
    setProduct("");
    setTeam("0");
  };

  return (
    <AppShell title={title}>
      <div className="page-heading report-heading">
        <div>
          <h1>{title}</h1>
          <p>{description}</p>
          {embed && (
            <p className="field-hint">
              ข้อมูล ณ {when(embed.refreshed_at)} (อัปเดตทุก 5 นาที)
              {embed.team_locked && " · แสดงเฉพาะทีมของคุณ"}
            </p>
          )}
        </div>
        {allowed && (
          <div className="report-actions">
            <Button onClick={reload} aria-label="โหลดข้อมูลใหม่">
              <RefreshCw size={16} aria-hidden /> โหลดใหม่
            </Button>
            <Button onClick={() => window.print()} aria-label="บันทึกหน้านี้เป็น PDF">
              <FileDown size={16} aria-hidden /> บันทึก PDF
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
        <>
          <section className="surface report-filters" aria-label="ตัวกรองรายงาน">
            {embed.teams.length > 0 && (
              <label className="report-filter">
                <span>
                  <UsersRound size={16} aria-hidden /> ทีม
                </span>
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
            <label className="report-filter">
              <span>
                <CalendarRange size={16} aria-hidden /> ตั้งแต่เดือน
              </span>
              <SelectControl value={monthFrom} onValueChange={chooseFrom} aria-label="ตั้งแต่เดือน">
                <option value="">ทุกเดือน</option>
                {embed.months.map((month) => (
                  <option key={month.value} value={month.value}>
                    {month.label}
                  </option>
                ))}
              </SelectControl>
            </label>
            <label className="report-filter">
              <span>
                <CalendarRange size={16} aria-hidden /> ถึงเดือน
              </span>
              <SelectControl value={monthTo} onValueChange={chooseTo} aria-label="ถึงเดือน">
                <option value="">เดือนนี้</option>
                {embed.months.map((month) => (
                  <option key={month.value} value={month.value}>
                    {month.label}
                  </option>
                ))}
              </SelectControl>
            </label>
            <label className="report-filter">
              <span>
                <Package size={16} aria-hidden /> ผลิตภัณฑ์
              </span>
              <SelectControl value={product} onValueChange={setProduct} aria-label="ผลิตภัณฑ์">
                <option value="">ทุกผลิตภัณฑ์</option>
                {embed.products.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </SelectControl>
            </label>
            {filtered && (
              <Button onClick={clear} className="report-clear" aria-label="ล้างตัวกรองทั้งหมด">
                <FilterX size={16} aria-hidden /> ล้างตัวกรอง
              </Button>
            )}
          </section>
          {summary && (
            <section className="report-summary" aria-label="สรุป">
              <div className="report-summary-group">
                <h2>ตอนนี้</h2>
                <div className="report-tiles" style={{ "--tiles": summary.now.length } as CSSProperties}>
                  {summary.now.map((tile) => (
                    <SummaryTile key={tile.key} tile={tile} live />
                  ))}
                </div>
              </div>
              <div className="report-summary-group">
                <h2>
                  {summary.month_label} <span>เทียบกับ {summary.previous_label}</span>
                </h2>
                <div className="report-tiles" style={{ "--tiles": summary.monthly.length } as CSSProperties}>
                  {summary.monthly.map((tile) => (
                    <SummaryTile key={tile.key} tile={tile} live={false} />
                  ))}
                </div>
              </div>
            </section>
          )}
          <section className="surface report-embed">
            <iframe
              key={src}
              ref={frameRef}
              src={src}
              title={title}
              className="report-embed-frame"
              style={{ marginTop: -CROP, ...(height ? { height } : {}) }}
              referrerPolicy="no-referrer"
            />
          </section>
        </>
      ) : (
        <section className="surface detail-card">
          <p className="text-muted">กำลังโหลดรายงาน…</p>
        </section>
      )}
    </AppShell>
  );
}
