import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Wallet } from "lucide-react";
import { Button } from "../../../shared/components/Button/Button";
import { FormDrawer } from "../../../shared/components/Drawer/FormDrawer";
import { FormField } from "../../../shared/components/FormField/FormField";
import { Input } from "../../../shared/components/Input/Input";
import { useToast } from "../../../shared/components/Toast/toastStore";
import { ApiError } from "../../../shared/api/types";
import { formatAmount, listExpenses, recordExpense } from "../../school-erp/api";
import { getStaff, listCrew, listStaff } from "./api";
import { salaryCategoryId } from "./salaryCategory";
import styles from "./Staff.module.css";

interface SalaryRow {
  staffId: string;
  organizationId: string;
  name: string;
  salary: string;
  currency: string;
  paid: boolean;
}

function today() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

/** Everyone with a monthly salary and whether `period` is already paid. */
async function loadRows(period: string): Promise<SalaryRow[]> {
  const summaries = [];
  for (let page = 1; ; page += 1) {
    const result = await listStaff({
      page, pageSize: 100, sort: { field: "full_name", direction: "asc" },
      filters: { status: "active" }, search: "",
    });
    summaries.push(...result.data);
    if (summaries.length >= result.page.total || result.data.length === 0) break;
  }
  const rows = await Promise.all(
    summaries.map(async (summary) => {
      const staff = await getStaff(summary.id);
      if (!staff.monthlySalary || Number(staff.monthlySalary) <= 0) return null;
      const reference = `SALARY-${staff.id}-${period}`;
      const expenses = await listExpenses({
        page: 1, pageSize: 1, sort: { field: "occurred_on", direction: "desc" },
        filters: { organization_id: staff.organizationId, reference, is_voided: "false" }, search: "",
      });
      return {
        staffId: staff.id,
        organizationId: staff.organizationId,
        name: staff.fullName,
        salary: staff.monthlySalary,
        currency: staff.salaryCurrency ?? "USD",
        paid: expenses.data.some((entry) => entry.reference === reference && !entry.isVoided),
      };
    }),
  );
  return rows.filter((row): row is SalaryRow => row !== null);
}

/** One expense per person, the same write as the single salary form (ADR-0065 §2). */
async function payRows(rows: SalaryRow[], period: string, occurredOn: string) {
  const failures: string[] = [];
  let paid = 0;
  const categories = new Map<string, string | null>();
  for (const row of rows) {
    try {
      if (!categories.has(row.organizationId)) {
        categories.set(row.organizationId, await salaryCategoryId(row.organizationId));
      }
      const buses = new Set((await listCrew({ staffId: row.staffId, current: true })).map((a) => a.vehicleId));
      await recordExpense({
        amount: row.salary,
        currency: row.currency,
        occurredOn,
        categoryId: categories.get(row.organizationId) ?? null,
        vehicleId: buses.size === 1 ? [...buses][0] : null,
        description: `Bus staff salary paid to ${row.name} for ${period}`,
        reference: `SALARY-${row.staffId}-${period}`,
      });
      paid += 1;
    } catch (error) {
      failures.push(`${row.name}: ${error instanceof ApiError ? error.message : "not recorded"}`);
    }
  }
  return { paid, failures };
}

export function PaySalariesDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [period, setPeriod] = useState(today().slice(0, 7));
  const [occurredOn, setOccurredOn] = useState(today());
  const [excluded, setExcluded] = useState<Set<string>>(new Set());
  const [failures, setFailures] = useState<string[]>([]);

  const rowsQuery = useQuery({
    queryKey: ["school-finance", "salary-run", period],
    queryFn: () => loadRows(period),
    enabled: open && /^\d{4}-\d{2}$/.test(period),
  });
  const rows = rowsQuery.data ?? [];
  const selected = rows.filter((row) => !row.paid && !excluded.has(row.staffId));
  const totals = new Map<string, number>();
  for (const row of selected) totals.set(row.currency, (totals.get(row.currency) ?? 0) + Number(row.salary));
  const totalLabel = [...totals].map(([currency, total]) => formatAmount(total.toFixed(2), currency)).join(" + ");

  const mutation = useMutation({
    mutationFn: () => payRows(selected, period, occurredOn),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["school-erp"] });
      queryClient.invalidateQueries({ queryKey: ["school-finance"] });
      setFailures(result.failures);
      if (result.failures.length === 0) {
        toast.success("Salaries recorded", `${result.paid} paid for ${period}`);
        onClose();
      } else {
        toast.error("Some salaries were not recorded", `${result.paid} paid, ${result.failures.length} failed`);
      }
    },
  });

  const toggle = (staffId: string) =>
    setExcluded((current) => {
      const next = new Set(current);
      if (next.has(staffId)) next.delete(staffId);
      else next.add(staffId);
      return next;
    });

  return (
    <FormDrawer
      open={open}
      onClose={() => !mutation.isPending && onClose()}
      icon={<Wallet size={22} />}
      iconTint="var(--color-brand-primary-tint)"
      iconColor="var(--color-brand-primary)"
      title="Pay salaries"
      subtitle="Each salary is recorded as a school expense."
      footer={
        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
          <Button variant="secondary" onClick={onClose} disabled={mutation.isPending}>Cancel</Button>
          <Button
            variant="primary"
            onClick={() => mutation.mutate()}
            loading={mutation.isPending}
            disabled={selected.length === 0 || !occurredOn || rowsQuery.isFetching}
          >
            {selected.length === 0 ? "Nothing to pay" : `Pay ${selected.length} · ${totalLabel}`}
          </Button>
        </div>
      }
    >
      <FormField label="Salary month">
        <Input type="month" value={period} onChange={(e) => { setPeriod(e.target.value); setFailures([]); }} aria-label="Salary month" />
      </FormField>
      <FormField label="Payment date">
        <Input type="date" value={occurredOn} onChange={(e) => setOccurredOn(e.target.value)} aria-label="Payment date" />
      </FormField>
      {rowsQuery.isLoading && <p role="status">Loading staff…</p>}
      {rowsQuery.isError && <p role="alert">Could not load salaries. Try again.</p>}
      {rowsQuery.data && rows.length === 0 && <p>No active staff member has a monthly salary set.</p>}
      {rows.map((row) => (
        <label key={row.staffId} style={{ display: "flex", gap: 8, alignItems: "center", padding: "6px 0" }}>
          <input
            type="checkbox"
            checked={!row.paid && !excluded.has(row.staffId)}
            disabled={row.paid || mutation.isPending}
            onChange={() => toggle(row.staffId)}
          />
          <span style={{ flex: 1 }}>{row.name}</span>
          <span>{formatAmount(row.salary, row.currency)}</span>
          <span className={styles.nameMeta}>{row.paid ? "Paid" : "Unpaid"}</span>
        </label>
      ))}
      {failures.map((failure) => <p key={failure} role="alert">{failure}</p>)}
    </FormDrawer>
  );
}
