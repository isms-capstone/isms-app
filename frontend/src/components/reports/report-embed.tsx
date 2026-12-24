"use client";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlarmClock,
  ArrowDown,
  ArrowRightLeft,
  ArrowUp,
  CalendarRange,
  Check,
  ChevronRight,
  CircleCheck,
  ClipboardCheck,
  Clock3,
  FileDown,
  FilePen,
  FilterX,
  Hourglass,
  Inbox,
  type LucideIcon,
  MessageSquareReply,
  Package,
  Paperclip,
  RefreshCw,
  RotateCcw,
  Siren,
  UserX,
  UsersRound,
  Wrench,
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
  target: number | null;
};
type Summary = {
  month: string;
  month_label: string;
  previous_label: string;
  now: Tile[];
  monthly: Tile[];
};
type Change = { text: string; full: string; tone: "good" | "bad" | "neutral"; up?: boolean };

const ROLE_NAMES: Record<string, string> = {
  Executive: "ผู้บริหาร",
  Admin: "ผู้ดูแลระบบ",
  "Team Lead": "หัวหน้าทีม",
};
/** Filters, on the case list, for the cases each "now" row counts. */
const NOW_FILTERS: Record<string, Record<string, string>> = {
  open: {},
  overdue: { sla: "breached" },
  at_risk: { sla: "risk" },
  s1: { severity: "S1" },
  unassigned: { assignee: "unassigned" },
  waiting: { status: "PENDING_CUSTOMER,PENDING_EXTERNAL" },
};
/** Report product groups that are one product on the case list (codes as in reporting.PRODUCT_GROUPS). */
const PRODUCT_CODES: Record<string, string> = { ExamPlus: "examplus", GetA: "geta", Logbook: "logbook" };

/**
 * Link for a "now" row, or undefined when the case list cannot show the same cases:
 * drafts (only the author sees them), one team chosen by an executive (the list filters
 * only by the viewer's own team) and "บริการอื่น" (many products).
 */
function nowLink(key: string, scope: { team: "all" | "own" | "other"; product: string }) {
  const filters = NOW_FILTERS[key];
  if (!filters || scope.team === "other") return undefined;
  const query = new URLSearchParams(filters);
  if (scope.product) {
    const code = PRODUCT_CODES[scope.product];
    if (!code) return undefined;
    query.set("product", code);
  }
  if (scope.team === "own") query.set("scope", "team");
  return `/cases${query.size ? `?${query.toString().replace(/%2C/g, ",")}` : ""}`;
}
const SERIOUS = new Set(["overdue", "s1"]);
const ICONS: Record<string, LucideIcon> = {
  open: Inbox,
  overdue: AlarmClock,
  at_risk: Clock3,
  s1: Siren,
  unassigned: UserX,
  waiting: Hourglass,
  drafts: FilePen,
  cases: Inbox,
  sla: AlarmClock,
  fcr: CircleCheck,
  handoff: ArrowRightLeft,
  frt: MessageSquareReply,
  mttr: Wrench,
  reopen: RotateCcw,
  complete: ClipboardCheck,
  evidence: Paperclip,
};

const when = (value: string | null) =>
  value
    ? new Date(value).toLocaleString("th-TH", { dateStyle: "medium", timeStyle: "short" })
    : "ยังไม่เคยรีเฟรช";
const number = (value: number, digits = 0) =>
  value.toLocaleString("th-TH", { maximumFractionDigits: digits, minimumFractionDigits: 0 });

/** [number, unit] — the unit is drawn smaller next to the number. */
function parts(value: number | null, unit: Tile["unit"]): [string, string] {
  if (value === null) return ["—", ""];
  if (unit === "percent") return [number(value * 100), "%"];
  // Short on purpose: "59 นาที", "4.2 ชม." — never "4 ชม. 10 นาที", which wraps.
  if (unit === "minutes") return value < 60 ? [number(value), "นาที"] : [number(value / 60, 1), "ชม."];
  if (unit === "hours") return [number(value, 1), "ชม."];
  return [number(value), "เคส"];
}
const show = (value: number | null, unit: Tile["unit"]) => parts(value, unit).join(unit === "percent" ? "" : " ");

/** Short chip ("เพิ่ม 35") plus the full sentence for the tooltip ("เดือนก่อน 40 เคส"). */
function compare(tile: Tile): Change | null {
  if (tile.value === null || tile.previous === null) return null;
  const scale = tile.unit === "percent" ? 100 : 1;
  const diff = (tile.value - tile.previous) * scale;
  const full = `เดือนก่อน ${show(tile.previous, tile.unit)}`;
  const step = tile.unit === "hours" ? 0.05 : 0.5;
  if (Math.abs(diff) < step) return { text: "เท่าเดือนก่อน", full, tone: "neutral" };
  const amount =
    tile.unit === "percent"
      ? `${number(Math.abs(diff))} จุด`
      : tile.unit === "cases"
        ? number(Math.abs(diff))
        : show(Math.abs(diff), tile.unit);
  // Times read as faster/slower; everything else as more/less.
  const timed = tile.unit === "minutes" || tile.unit === "hours";
  const word = timed ? (diff > 0 ? "ช้าลง" : "เร็วขึ้น") : diff > 0 ? "เพิ่ม" : "ลด";
  const text = `${word} ${amount}`;
  if (!tile.better) return { text, full, tone: "neutral", up: diff > 0 };
  const good = diff > 0 === (tile.better === "up");
  return { text, full, tone: good ? "good" : "bad", up: diff > 0 };
}

/** One row of "ต้องจัดการตอนนี้": icon, what it is, how many, and a link to those cases. */
function AttentionRow({ tile, href }: { tile: Tile; href?: string }) {
  const Icon = ICONS[tile.key] ?? Inbox;
  const count = tile.value ?? 0;
  const tone = !count ? "calm" : !tile.alert ? "info" : SERIOUS.has(tile.key) ? "critical" : "warning";
  const link = count ? href : undefined;
  const body = (
    <>
      <span className="report-attention-icon" aria-hidden>
        <Icon size={18} />
      </span>
      <span className="report-attention-text">
        <strong>{tile.label}</strong>
        <small>{tile.hint}</small>
      </span>
      <span className="report-attention-count">
        {number(count)} <small>เคส</small>
      </span>
      <span className="report-attention-go" aria-hidden>
        {link ? <ChevronRight size={18} /> : !count ? <Check size={16} /> : null}
      </span>
    </>
  );
  return (
    <li className={cx("report-attention-row", `is-${tone}`)}>
      {link ? (
        <Link href={link} aria-label={`ดู${tile.label} ${number(count)} เคส`}>
          {body}
        </Link>
      ) : (
        <div>{body}</div>
      )}
    </li>
  );
}

/** What "good" means for a row: the SLA target, or which way is better. */
function goal(tile: Tile) {
  if (tile.target !== null) return `${number(tile.target * 100)}% ขึ้นไป`;
  if (tile.better === "up") return "ยิ่งสูงยิ่งดี";
  if (tile.better === "down") return "ยิ่งต่ำยิ่งดี";
  return "—";
}

function MonthRow({ tile }: { tile: Tile }) {
  const Icon = ICONS[tile.key] ?? Inbox;
  const change = compare(tile);
  const tone =
    tile.target !== null && tile.value !== null
      ? tile.value >= tile.target
        ? "good"
        : "bad"
      : (change?.tone ?? "neutral");
  return (
    <tr>
      <th scope="row">
        <span className="report-month-label">
          <Icon size={16} aria-hidden />
          {tile.label}
        </span>
      </th>
      <td className={cx("report-month-now", `is-${tone}`)} title={change ? `${change.full} · ${change.text}` : undefined}>
        {show(tile.value, tile.unit)}
        {change?.up !== undefined && (
          <span className="report-month-change">
            {change.up ? <ArrowUp size={12} aria-hidden /> : <ArrowDown size={12} aria-hidden />}
            {change.text.split(" ").slice(1).join(" ")}
          </span>
        )}
      </td>
      <td>{show(tile.previous, tile.unit)}</td>
      <td className="report-month-goal">{goal(tile)}</td>
    </tr>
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
    const hidden = "hide_parameters=month_from,month_to,product&background=false";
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
  const linkScope = {
    team: embed?.team_locked ? ("own" as const) : team !== "0" ? ("other" as const) : ("all" as const),
    product,
  };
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
            <section className="report-overview" aria-label="สรุป">
              <div className="surface report-attention">
                <h2>
                  ต้องจัดการตอนนี้ <span>งานที่ยังเปิดอยู่ กดแถวเพื่อดูรายการเคส</span>
                </h2>
                <ul>
                  {summary.now.map((tile) => (
                    <AttentionRow key={tile.key} tile={tile} href={nowLink(tile.key, linkScope)} />
                  ))}
                </ul>
              </div>
              <div className="surface report-month">
                <h2>
                  ผลงาน {summary.month_label} <span>เทียบกับเดือนก่อน</span>
                </h2>
                <table>
                  <thead>
                    <tr>
                      <th scope="col">ตัวชี้วัด</th>
                      <th scope="col">{summary.month_label}</th>
                      <th scope="col">{summary.previous_label}</th>
                      <th scope="col">เป้า</th>
                    </tr>
                  </thead>
                  <tbody>
                    {summary.monthly.map((tile) => (
                      <MonthRow key={tile.key} tile={tile} />
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
          <section className="report-embed">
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
