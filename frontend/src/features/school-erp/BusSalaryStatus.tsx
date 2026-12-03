import { useQuery } from "@tanstack/react-query";
import { Badge } from "../../shared/components/Badge/Badge";
import { Skeleton } from "../../shared/components/Skeleton/Skeleton";
import { formatAmount, listExpenses } from "./api";
import { getStaff, listCrew } from "../transport-ops/staff/api";
import styles from "./OrgFinancePage.module.css";

interface CrewSalaryStatus {
  staffId: string;
  name: string;
  role: string | null;
  salary: string | null;
  currency: string;
  paid: boolean;
  paidAmount: string | null;
}

export function BusSalaryStatus({ vehicleId, period }: { vehicleId: string; period: string }) {
  const salaryStatus = useQuery({
    queryKey: ["school-finance", "bus-salary-status", vehicleId, period],
    queryFn: async (): Promise<CrewSalaryStatus[]> => {
      const crew = await listCrew({ vehicleId, current: true });
      return Promise.all(crew.map(async (assignment) => {
        const [staff, expenses] = await Promise.all([
          getStaff(assignment.staffId),
          listExpenses({
            page: 1,
            pageSize: 10,
            sort: { field: "occurred_on", direction: "desc" },
            filters: { reference: `SALARY-${assignment.staffId}-${period}`, is_voided: "false" },
            search: "",
          }),
        ]);
        const payment = expenses.data.find((expense) => !expense.isVoided);
        return {
          staffId: staff.id,
          name: staff.fullName,
          role: assignment.roleName ?? staff.roleName,
          salary: staff.monthlySalary ?? null,
          currency: staff.salaryCurrency ?? "USD",
          paid: Boolean(payment),
          paidAmount: payment?.amount ?? null,
        };
      }));
    },
    enabled: Boolean(vehicleId && /^\d{4}-\d{2}$/.test(period)),
    staleTime: 15_000,
  });

  return (
    <div className={styles.salaryStatus}>
      <div className={styles.salaryStatusHeading}>
        <div>
          <h3>Bus crew salary status</h3>
          <p>Current staff assigned to this bus for {period}.</p>
        </div>
      </div>
      {salaryStatus.isLoading ? (
        <div className={styles.salaryStatusLoading}>
          <Skeleton height={18} />
          <Skeleton height={18} />
        </div>
      ) : salaryStatus.isError ? (
        <p role="alert" className={styles.note}>Could not load this bus's salary status. Try again.</p>
      ) : salaryStatus.data?.length ? (
        <div className={styles.tableScroll}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>Staff member</th>
                <th>Role</th>
                <th className={styles.alignRight}>Monthly salary</th>
                <th>Payment status</th>
              </tr>
            </thead>
            <tbody>
              {salaryStatus.data.map((staff) => (
                <tr key={staff.staffId}>
                  <td className={styles.strong}>{staff.name}</td>
                  <td>{staff.role ?? <span className={styles.muted}>—</span>}</td>
                  <td className={styles.alignRight}>
                    {staff.salary ? formatAmount(staff.salary, staff.currency) : <span className={styles.muted}>Not set</span>}
                  </td>
                  <td>
                    <Badge variant={staff.paid ? "success" : "warning"} dot>
                      {staff.paid
                        ? `Paid${staff.paidAmount ? ` · ${formatAmount(staff.paidAmount, staff.currency)}` : ""}`
                        : "Unpaid"}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className={styles.note}>No current staff are assigned to this bus.</p>
      )}
    </div>
  );
}
