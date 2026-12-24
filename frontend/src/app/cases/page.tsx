import { QueueScreen } from "@/components/cases/queue-screen";

const list = (value?: string) => (value ? value.split(",").filter(Boolean) : []);

type Params = {
  q?: string;
  sla?: string;
  severity?: string;
  status?: string;
  product?: string;
  assignee?: string;
  scope?: string;
};

/**
 * /cases?q=…&sla=breached&severity=S1&status=PENDING_CUSTOMER&product=geta&assignee=unassigned&scope=team
 * — report links open the list already filtered to the cases they counted.
 */
export default async function Page({ searchParams }: { searchParams: Promise<Params> }) {
  const params = await searchParams;
  const initialFilters = {
    sla: list(params.sla),
    priorities: list(params.severity),
    statuses: list(params.status),
    products: list(params.product),
    ...(params.assignee === "unassigned" ? { assignee: "unassigned" } : {}),
  };
  return (
    <QueueScreen
      key={Object.values(params).join("|")}
      view="all"
      initialQuery={params.q}
      initialFilters={initialFilters}
      initialScope={params.scope === "team" ? "team" : undefined}
    />
  );
}
