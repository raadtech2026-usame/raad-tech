import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock } from "lucide-react";
import { Button } from "../../shared/components/Button/Button";
import { CardBody, CardHeader } from "../../shared/components/Card/Card";
import { ConfirmDialog } from "../../shared/components/ConfirmDialog/ConfirmDialog";
import { FormField } from "../../shared/components/FormField/FormField";
import { Input } from "../../shared/components/Input/Input";
import { useToast } from "../../shared/components/Toast/toastStore";
import { ApiError } from "../../shared/api/types";
import { closePeriod, listClosedPeriods, reopenPeriod } from "./api";
import styles from "./OrgFinancePage.module.css";

function previousMonth() {
  const now = new Date();
  const date = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
}

export function ClosedMonthsCard({ canManage }: { canManage: boolean }) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [period, setPeriod] = useState(previousMonth());
  const [confirmClose, setConfirmClose] = useState(false);
  const [reopening, setReopening] = useState<string | null>(null);
  const [reason, setReason] = useState("");

  const closed = useQuery({ queryKey: ["school-finance", "closed-periods"], queryFn: listClosedPeriods });
  const onError = (error: unknown) =>
    toast.error("Could not change the books", error instanceof ApiError ? error.message : "Please try again.");
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["school-finance", "closed-periods"] });

  const close = useMutation({
    mutationFn: () => closePeriod(period),
    onSuccess: () => { refresh(); toast.success("Month closed", period); setConfirmClose(false); },
    onError,
  });
  const reopen = useMutation({
    mutationFn: () => reopenPeriod(reopening!, reason.trim()),
    onSuccess: () => { refresh(); toast.success("Month reopened", reopening!); setReopening(null); setReason(""); },
    onError,
  });

  return (
    <>
      <CardHeader
        icon={<Lock size={18} />}
        title="Closed months"
        subtitle="A closed month's invoices, payments, income and expenses cannot be changed"
      />
      {canManage && (
        <CardBody className={styles.filterRow}>
          <FormField label="Month to close">
            <Input type="month" value={period} max={previousMonth()} onChange={(e) => setPeriod(e.target.value)} aria-label="Month to close" />
          </FormField>
          <Button size="sm" leadingIcon={<Lock size={14} />} disabled={!period} onClick={() => setConfirmClose(true)}>
            Close month
          </Button>
        </CardBody>
      )}
      <CardBody>
        {closed.isError ? (
          <p role="alert" className={styles.note}>Could not load closed months.</p>
        ) : closed.data?.length ? (
          <div className={styles.tableScroll}>
          <table className={styles.table}>
            <thead><tr><th>Month</th><th>Closed on</th><th /></tr></thead>
            <tbody>
              {closed.data.map((item) => (
                <tr key={item.period}>
                  <td className={styles.strong}>{item.period}</td>
                  <td>{item.closedAt.slice(0, 10)}</td>
                  <td className={styles.alignRight}>
                    {canManage && (
                      <Button size="sm" variant="secondary" onClick={() => setReopening(item.period)}>Reopen</Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        ) : (
          <p className={styles.note}>{closed.isLoading ? "Loading…" : "No month is closed."}</p>
        )}
      </CardBody>
      <ConfirmDialog
        open={confirmClose}
        title={`Close ${period}?`}
        description="Money dated in this month cannot be changed until you reopen it. Old debts can still be collected."
        confirmLabel="Close month"
        loading={close.isPending}
        onConfirm={() => close.mutate()}
        onCancel={() => setConfirmClose(false)}
      />
      <ConfirmDialog
        open={reopening !== null}
        title={`Reopen ${reopening}?`}
        confirmLabel="Reopen"
        tone="danger"
        loading={reopen.isPending}
        confirmDisabled={!reason.trim()}
        onConfirm={() => reopen.mutate()}
        onCancel={() => { setReopening(null); setReason(""); }}
      >
        <FormField label="Reason">
          <Input value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Reason for reopening" />
        </FormField>
      </ConfirmDialog>
    </>
  );
}
