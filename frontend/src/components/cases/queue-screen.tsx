"use client";
import { SelectControl } from "@/components/ui/company-fields";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { StatCard, Segment, Search as GetSearch } from "@DeverhoodHT/get-design";
import { Plus, SlidersHorizontal, RefreshCw, X, Search as SearchIcon } from "lucide-react";
import { AppShell } from "@/components/layout/app-shell";
import { useSession } from "@/components/providers/session-provider";
import { Button, ErrorState, TableSkeleton, cx } from "@/components/ui/primitives";
import { api, queueData, type QueueQuery } from "@/lib/api";
import { tierLabel, type RoutingState } from "@/lib/routing-types";
import { previewData, previewNow } from "@/lib/preview";
import {
  channelNames,
  severityNames,
  statusNames,
  tierNames,
  type QueueData,
} from "@/lib/types";
import { CaseTable } from "./case-table";
import { DraftList } from "./draft-list";
import { emptyFilters, FilterDrawer, type Filters } from "./filters";

type Scope = "open" | "all" | "mine" | "team" | "unassigned" | "today" | "risk";
const EXPORT_ROLES = new Set(["Admin", "Team Lead", "Executive"]);

function useDebounced<T>(value: T, delay: number) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

function dateRange(filters: Filters, now: Date) {
  const day = (date: Date) =>
    date.toLocaleDateString("en-CA", { timeZone: "Asia/Bangkok" });
  if (filters.date === "today") return { from: day(now), to: day(now) };
  if (filters.date === "7days")
    return { from: day(new Date(now.getTime() - 6 * 86400000)), to: day(now) };
  if (filters.date === "custom")
    return { from: filters.from || undefined, to: filters.to || undefined };
  return {};
}

// SRS 12.3: "งานของฉัน" opens on the cases this person is working on.
const WORKER_ROLES = new Set(["Agent", "Specialist", "Developer"]);

type QueueProps = {
  view?: "work" | "all" | "unassigned";
  initialQuery?: string;
  /** Product code from the URL, e.g. "examplus". */
  product?: string;
  /** Filters from the URL, e.g. /cases?sla=breached from a report link. */
  initialFilters?: Partial<Filters>;
  /** Start on another tab, e.g. "team" for a team lead coming from the team report. */
  initialScope?: "team";
};

export function QueueScreen(props: QueueProps) {
  // The default tab depends on the role, which is known only once the session loads.
  const { session } = useSession();
  return <QueueBody key={session?.role ?? ""} {...props} />;
}

function QueueBody({ view = "work", initialQuery = "", product, initialFilters, initialScope }: QueueProps) {
  const { session, preview, href } = useSession();
  const [data, setData] = useState<QueueData | null>(preview ? previewData : null),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false),
    [updated, setUpdated] = useState<Date | null>(null);
  const [query, setQuery] = useState(initialQuery),
    [scope, setScope] = useState<Scope>(
      initialScope ??
      (view === "unassigned"
        ? "unassigned"
        : view === "work" && WORKER_ROLES.has(session?.role ?? "")
          ? "mine"
          : "open"),
    ),
    [filters, setFilters] = useState<Filters>({ ...emptyFilters, ...initialFilters }),
    [pending, setPending] = useState<Filters>({ ...emptyFilters, ...initialFilters }),
    [drawer, setDrawer] = useState(false),
    [page, setPage] = useState(1),
    [pageSize, setPageSize] = useState(25),
    [selected, setSelected] = useState<Set<number>>(new Set()),
    [sort, setSort] = useState("sla");
  const [assignmentOpen, setAssignmentOpen] = useState(false);
  const [assignmentRows, setAssignmentRows] = useState<{ id: number; ticketNo: string; subject: string; state: RoutingState; assignee: string; reason: string }[]>([]);
  const [assignmentBusy, setAssignmentBusy] = useState(false);
  const [assignmentError, setAssignmentError] = useState("");
  const searchText = useDebounced(query, 300);
  const requestRef = useRef<AbortController | null>(null);
  const [mountedAt] = useState(() => new Date(preview ? previewNow : Date.now()));
  const now = updated || mountedAt;
  const withDrafts = view === "work" && !product;
  // Assignment (POST /assign) only accepts someone in the case's current tier;
  // moving a case to another tier goes through handoff/return on the case page.
  const sameTierUsers = (state: RoutingState) =>
    state.eligible_users.filter((user) => user.default_tier === state.tier);

  async function openAssignment() {
    if (!selected.size) return;
    setAssignmentBusy(true);
    setAssignmentError("");
    try {
      // Use the loaded page data directly so a selected row is not lost when
      // filters or pagination update between selecting and opening the panel.
      const rows = (data?.rows ?? []).filter((row) => selected.has(row.id));
      if (!rows.length) throw new Error("ไม่พบเคสที่เลือก กรุณาเลือกเคสใหม่อีกครั้ง");
      const loaded = await Promise.all(rows.map(async (row) => ({
        id: row.id,
        ticketNo: row.ticket_no || `#${row.id}`,
        subject: row.subject || "ยังไม่มีหัวข้อ",
        state: await api<RoutingState>(`/tickets/${row.id}/routing`),
        assignee: "",
        reason: "",
      })));
      setAssignmentRows(loaded);
      setAssignmentOpen(true);
      requestAnimationFrame(() => {
        document.querySelector('[aria-label="มอบหมายงานหลายเคส"]')?.scrollIntoView({
          behavior: "smooth",
          block: "start",
        });
      });
    } catch (e) {
      setAssignmentError(e instanceof Error ? e.message : "โหลดรายชื่อผู้รับงานไม่สำเร็จ");
    } finally {
      setAssignmentBusy(false);
    }
  }

  async function submitAssignments() {
    if (assignmentRows.some((row) => !row.assignee || !row.reason.trim())) return;
    setAssignmentBusy(true);
    setAssignmentError("");
    const done = new Set<number>();
    try {
      for (const row of assignmentRows) {
        try {
          await api(`/tickets/${row.id}/assign`, {
            method: "POST",
            body: JSON.stringify({
              assignee_id: Number(row.assignee),
              reason: row.reason.trim(),
              expected_version: row.state.version,
            }),
          });
          done.add(row.id);
        } catch (e) {
          const message = e instanceof Error ? e.message : "มอบหมายงานไม่สำเร็จ";
          const finished = assignmentRows.filter((item) => done.has(item.id)).map((item) => item.ticketNo);
          setAssignmentError(
            `${row.ticketNo}: ${message}` +
              (finished.length ? ` (มอบหมายสำเร็จแล้ว: ${finished.join(", ")})` : ""),
          );
          return;
        }
      }
      setAssignmentOpen(false);
      setSelected(new Set());
    } finally {
      // Keep only the cases that still need assigning, so a retry never repeats a finished one.
      setAssignmentRows((current) => (done.size === current.length ? [] : current.filter((item) => !done.has(item.id))));
      if (done.size) {
        setSelected((current) => new Set([...current].filter((id) => !done.has(id))));
        await load();
      }
      setAssignmentBusy(false);
    }
  }

  const request = useMemo<QueueQuery>(() => {
    const range = dateRange(filters, mountedAt);
    return {
      scope,
      product: product || filters.products[0],
      statuses: filters.statuses,
      severities: filters.priorities,
      tiers: filters.tiers,
      channels: filters.channels,
      sla: filters.sla,
      assignee: filters.assignee,
      createdFrom: range.from,
      createdTo: range.to,
      q: searchText,
      sort,
      offset: (page - 1) * pageSize,
      limit: pageSize,
    };
  }, [scope, product, filters, searchText, sort, page, pageSize, mountedAt]);

  const load = useCallback(async () => {
    if (preview || !session) return;
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setLoading(true);
    try {
      const result = await queueData(request, controller.signal, withDrafts);
      if (!controller.signal.aborted) {
        setData(result);
        setError("");
        setUpdated(new Date());
      }
    } catch (e) {
      if (!controller.signal.aborted)
        setError(e instanceof Error ? e.message : "โหลดรายการเคสไม่สำเร็จ");
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [preview, session, request, withDrafts]);

  useEffect(() => {
    const initial = setTimeout(load, 0);
    const interval = setInterval(load, 60000);
    return () => {
      clearTimeout(initial);
      clearInterval(interval);
      requestRef.current?.abort();
    };
  }, [load]);

  // Design preview has no API, so apply the same filters to the sample rows.
  const visibleRows = useMemo(() => {
    if (!preview || !data) return data?.rows ?? [];
    const productLabel = request.product
      ? data.products.find((row) => row.code === request.product)?.name ?? request.product
      : "";
    const text = request.q.trim().toLowerCase();
    return data.rows.filter(
      (row) =>
        (!productLabel || row.product === productLabel) &&
        (!request.severities.length || request.severities.includes(row.severity ?? "")) &&
        (!request.statuses.length || request.statuses.includes(row.status)) &&
        (!request.channels.length || request.channels.includes(row.channel ?? "")) &&
        (!text ||
          [row.ticket_no, row.subject, row.customer].some((value) =>
            String(value ?? "").toLowerCase().includes(text),
          )),
    );
  }, [preview, data, request]);

  // Without filters an empty tab is good news, not a failed search.
  const filtering =
    Boolean(searchText.trim()) ||
    Object.entries(filters).some(([key, value]) =>
      Array.isArray(value) ? value.length > 0 : value !== emptyFilters[key as keyof Filters],
    );
  const emptyMessage = filtering
    ? undefined
    : {
        mine: { title: "ยังไม่มีเคสที่คุณดำเนินการอยู่", description: "เคสที่คุณรับหรือถูกส่งต่อมาให้จะแสดงที่นี่" },
        team: { title: "ทีมของคุณยังไม่มีเคสที่เปิดอยู่", description: "เคสที่กฎอัตโนมัติมอบให้ทีมของคุณจะแสดงที่นี่" },
        unassigned: { title: "ไม่มีเคสที่รอผู้รับ", description: "ทุกเคสมีผู้ดำเนินการแล้ว" },
        today: { title: "วันนี้ยังไม่มีเคสใหม่", description: "เคสที่สร้างวันนี้จะแสดงที่นี่" },
        risk: { title: "ไม่มีเคสที่ใกล้หรือเกิน SLA", description: "ทุกเคสยังอยู่ในเวลาที่กำหนด" },
      }[scope as string] ?? { title: "ยังไม่มีเคสที่เปิดอยู่", description: "เคสใหม่จะแสดงที่นี่" };

  const productName =
    product &&
    (data?.products.find((p) => p.code === product)?.name ?? product);
  const title =
    productName ||
    { work: "งานของฉัน", all: "เคสทั้งหมด", unassigned: "เคสที่ยังไม่มีผู้รับ" }[view];
  const reset = () => {
    setPage(1);
    setSelected(new Set());
  };
  const changeScope = (next: Scope) => {
    setScope(next);
    reset();
  };
  const apply = (next: Filters) => {
    setFilters(next);
    reset();
  };
  const activeCount =
    filters.statuses.length +
    filters.products.length +
    filters.priorities.length +
    filters.tiers.length +
    filters.channels.length +
    filters.sla.length +
    Number(filters.assignee !== "any") +
    Number(filters.date !== "any");

  const single = (
    key: "products" | "priorities" | "tiers" | "channels" | "sla",
    label: string,
    placeholder: string,
    options: [string, string][],
  ) => (
    <SelectControl
      aria-label={label}
      className="filter-select"
      value={filters[key][0] || ""}
      onValueChange={(next) => apply({ ...filters, [key]: next ? [next] : [] })}
    >
      <option value="">{placeholder}</option>
      {options.map(([value, text]) => (
        <option key={value} value={value}>
          {text}
        </option>
      ))}
    </SelectControl>
  );
  const quickFilters = (
    <>
      {!product &&
        single(
          "products",
          "กรองตามผลิตภัณฑ์",
          "ผลิตภัณฑ์",
          (data?.products || []).map((p) => [p.code, p.name]),
        )}
      {single(
        "priorities",
        "กรองตามความรุนแรง",
        "ความรุนแรง",
        Object.entries(severityNames).map(([v, label]) => [v, `${v} ${label}`]),
      )}
      {single("tiers", "กรองตาม Tier", "Tier", Object.entries(tierNames).reverse())}
      {single("channels", "กรองตามช่องทาง", "ช่องทาง", Object.entries(channelNames))}
      {single("sla", "กรองตาม SLA", "SLA", [
        ["breached", "เกิน SLA แล้ว"],
        ["risk", "ใกล้ครบกำหนด"],
        ["safe", "ทันเวลา"],
      ])}
      <Button
        onClick={() => {
          setPending(structuredClone(filters));
          setDrawer(true);
        }}
        className="more-filters"
      >
        <SlidersHorizontal size={15} />
        ตัวกรองเพิ่มเติม
        {activeCount > 0 && <span className="small-count">{activeCount}</span>}
      </Button>
    </>
  );
  const search = (
    <GetSearch
      className="company-search"
      aria-label="ค้นหาเคส"
      placeholder="ค้นหาเลขเคส หัวข้อ หรือชื่อลูกค้า"
      value={query}
      onChange={(next) => {
        setQuery(next);
        reset();
      }}
    />
  );
  const chips: { key: string; label: string; remove: () => void }[] = [
    ...filters.statuses.map((value) => ({
      key: `s-${value}`,
      label: statusNames[value] || value,
      remove: () => apply({ ...filters, statuses: filters.statuses.filter((v) => v !== value) }),
    })),
    ...filters.products.map((value) => ({
      key: `p-${value}`,
      label: data?.products.find((p) => p.code === value)?.name || value,
      remove: () => apply({ ...filters, products: [] }),
    })),
    ...filters.priorities.map((value) => ({
      key: `r-${value}`,
      label: `${value} ${severityNames[value] || ""}`,
      remove: () => apply({ ...filters, priorities: filters.priorities.filter((v) => v !== value) }),
    })),
  ];

  return (
    <AppShell
      title={title}
      counts={data ? { mine: data.summary.mine, unassigned: data.summary.unassigned } : undefined}
    >
      <div className={cx("queue-page", view === "all" && "all-cases-page")}>
        <div className="page-heading">
          <div>
            <h1>
              {title}
              {view === "work" && !product && (
                <span className="heading-date">
                  {now.toLocaleDateString("th-TH", {
                    weekday: "long",
                    day: "numeric",
                    month: "long",
                    timeZone: "Asia/Bangkok",
                  })}
                </span>
              )}
            </h1>
            <p>
              {view === "all"
                ? "ค้นหาและเปิดดูเคสทุกสถานะที่คุณมีสิทธิ์เห็น"
                : view === "unassigned"
                  ? "เคสใหม่ที่ยังไม่มีใครรับ เลือกเคสเพื่อรับไปดำเนินการ"
                  : "เคสที่เปิดอยู่ เรียงจากเคสที่ใกล้ครบกำหนด SLA ก่อน"}
            </p>
          </div>
          <div className="heading-actions">
            <span className="last-updated" aria-live="polite">
              <span className="healthy-dot" />
              อัปเดต{" "}
              {updated?.toLocaleTimeString("th-TH", { hour: "2-digit", minute: "2-digit" }) ||
                "—"}{" "}
              น.
              <Button
                variant="ghost"
                size="icon"
                aria-label="โหลดรายการใหม่"
                onClick={() => load()}
              >
                <RefreshCw size={13} className={cx(loading && "animate-spin")} />
              </Button>
            </span>
            {view === "all" && session && EXPORT_ROLES.has(session.role) && (
              <Link href={href("/cases/search")} className="button button-secondary">
                <SearchIcon size={15} />
                ค้นหาขั้นสูง / ส่งออก
              </Link>
            )}
            {(session?.can_open_cases ?? session?.can_create_cases) && (
              <Link href={href("/cases/new")} className="button button-primary">
                <Plus size={16} />
                สร้างเคส
              </Link>
            )}
          </div>
        </div>
        {view === "work" && !product && (
          <div className="action-counts">
            {(
              [
                [data?.summary.unassigned, "ยังไม่มีผู้รับเคส", "users", "unassigned", "unassigned"],
                [data?.summary.sla_at_risk, "ใกล้ครบกำหนดหรือเกิน SLA", "clock", "risk", "risk"],
                [data?.summary.mine, "งานที่ฉันดำเนินการอยู่", "user", "mine", "mine"],
                [data?.summary.today, "เคสเข้าใหม่วันนี้", "folder", "today", "incoming"],
              ] as const
            ).map(([count, label, icon, itemScope, style]) => (
              <button
                key={itemScope}
                className={`native-stat-action stat-${style}`}
                aria-pressed={scope === itemScope}
                onClick={() => changeScope(scope === itemScope ? "open" : itemScope)}
              >
                <StatCard
                  size="small"
                  label={label}
                  value={count ?? "—"}
                  icon
                  iconName={icon}
                  iconColor="brand"
                  classNames={{
                    root: "work-stat",
                    icon: "work-stat-icon",
                    label: "work-stat-label",
                    value: "work-stat-value",
                    content: "work-stat-content",
                  }}
                />
              </button>
            ))}
          </div>
        )}
        <section className="surface queue-surface">
          <div className="queue-heading">
            <h2>{view === "all" ? "รายการเคส" : "เคสที่เปิดอยู่"}</h2>
            {view !== "unassigned" && (
              <Segment
                aria-label="มุมมองรายการ"
                value={scope}
                onChange={(next) => changeScope(next as Scope)}
                options={
                  view === "all"
                    ? [
                        { value: "open", label: "เปิดอยู่" },
                        { value: "all", label: "ทุกสถานะ" },
                        { value: "mine", label: "ของฉัน" },
                        // Shown when a team lead arrives from a team report link (?scope=team).
                        ...(initialScope === "team" ? [{ value: "team", label: "ทีมของฉัน" }] : []),
                        { value: "unassigned", label: "ยังไม่มีผู้รับ" },
                      ]
                    : [
                        { value: "open", label: "ทั้งหมด" },
                        { value: "mine", label: "ของฉัน" },
                        { value: "team", label: "ทีมของฉัน" },
                        { value: "unassigned", label: "ยังไม่มีผู้รับ" },
                      ]
                }
              />
            )}
            <div className="queue-heading-actions">
              <label className="sort-control">
                เรียงตาม
                <SelectControl
                  aria-label="เรียงรายการเคส"
                  value={sort}
                  onValueChange={(next) => {
                    setSort(next);
                    reset();
                  }}
                >
                  <option value="sla">ใกล้ครบกำหนด SLA ก่อน</option>
                  <option value="newest">สร้างล่าสุดก่อน</option>
                  <option value="oldest">สร้างเก่าสุดก่อน</option>
                </SelectControl>
              </label>
            </div>
          </div>
          <div className="queue-toolbar">
            <div className="quick-filters">{quickFilters}</div>
            {search}
          </div>
          {(chips.length > 0 || activeCount > chips.length) && (
            <div className="applied-filters">
              <span>ตัวกรองที่ใช้ {activeCount} รายการ</span>
              {chips.map((chip) => (
                <button key={chip.key} onClick={chip.remove} aria-label={`เอาตัวกรอง ${chip.label} ออก`}>
                  {chip.label}
                  <X size={12} />
                </button>
              ))}
              <button className="clear-filters" onClick={() => apply({ ...emptyFilters })}>
                ล้างตัวกรองเพิ่มเติม
              </button>
            </div>
          )}
          {error ? (
            <ErrorState message={error} onRetry={load} />
          ) : !data ? (
            <TableSkeleton />
          ) : (
            <>
              {selected.size > 0 && (
                <div className="queue-bulk-actions">
                  <Button variant="primary" disabled={assignmentBusy} onClick={() => void openAssignment()}>
                    มอบหมายงาน ({selected.size} เคส)
                  </Button>
                  <Button onClick={() => setSelected(new Set())}>ยกเลิกการเลือก</Button>
                </div>
              )}
              {assignmentError && !assignmentOpen && (
                <p role="alert" className="form-error">{assignmentError}</p>
              )}
              <CaseTable
                rows={visibleRows}
                total={preview ? undefined : data.total}
                variant={view === "all" ? "all" : "work"}
                page={page}
                pageSize={pageSize}
                onPage={setPage}
                onPageSize={(size) => {
                  setPageSize(size);
                  reset();
                }}
                selected={selected}
                onSelected={setSelected}
                onContextMenu={() => void openAssignment()}
                selectable
                empty={emptyMessage}
              />
              {assignmentOpen && (
                <section className="surface routing-panel" aria-label="มอบหมายงานหลายเคส">
                  <h2>มอบหมายงานแยกรายเคส</h2>
                  <p className="routing-note">
                    เลือกผู้รับใน Tier เดียวกับเคสและระบุเหตุผลแยกให้แต่ละเคส สามารถเลือกคนเดิมซ้ำหลายเคสได้ ·
                    ถ้าต้องส่งไป Tier อื่น ให้ใช้ปุ่ม &ldquo;ส่งต่อ&rdquo; ในหน้าเคส
                  </p>
                  {assignmentError && <p role="alert" className="form-error">{assignmentError}</p>}
                  {assignmentRows.map((row) => (
                    <label key={row.id}>
                      <strong>{row.ticketNo}</strong> · {row.subject}
                      <select
                        value={row.assignee}
                        onChange={(event) => setAssignmentRows((current) => current.map((item) => item.id === row.id ? { ...item, assignee: event.target.value } : item))}
                      >
                        <option value="">
                          {sameTierUsers(row.state).length ? "เลือกผู้รับงาน" : `ไม่มีผู้รับใน ${tierLabel(row.state.tier)}`}
                        </option>
                        <optgroup label={tierLabel(row.state.tier)}>
                          {sameTierUsers(row.state).map((user) => (
                            <option key={user.id} value={user.id}>{user.name}</option>
                          ))}
                        </optgroup>
                      </select>
                      <textarea
                        aria-label={`เหตุผลในการมอบหมาย ${row.ticketNo}`}
                        placeholder="เหตุผลในการมอบหมายเคสนี้"
                        value={row.reason}
                        rows={2}
                        onChange={(event) => setAssignmentRows((current) => current.map((item) => item.id === row.id ? { ...item, reason: event.target.value } : item))}
                      />
                    </label>
                  ))}
                  <div className="routing-actions">
                    <Button variant="primary" disabled={assignmentBusy || assignmentRows.some((row) => !row.assignee || !row.reason.trim())} onClick={() => void submitAssignments()}>
                      {assignmentBusy ? "กำลังบันทึก..." : "ยืนยันมอบหมายงาน"}
                    </Button>
                    <Button onClick={() => { setAssignmentOpen(false); setAssignmentError(""); }}>ยกเลิก</Button>
                  </div>
                </section>
              )}
            </>
          )}
        </section>
        {withDrafts && data && <DraftList rows={data.drafts} onRefresh={load} />}
        <FilterDrawer
          open={drawer}
          onClose={() => setDrawer(false)}
          value={pending}
          onChange={setPending}
          onApply={() => {
            apply(pending);
            setDrawer(false);
          }}
          products={data?.products || []}
          slaAvailable
        />
      </div>
    </AppShell>
  );
}
