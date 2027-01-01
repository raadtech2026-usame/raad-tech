import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "../../shared/components/Button/Button";
import { ConfirmDialog } from "../../shared/components/ConfirmDialog/ConfirmDialog";
import { FormField } from "../../shared/components/FormField/FormField";
import { Input } from "../../shared/components/Input/Input";
import { useToast } from "../../shared/components/Toast/toastStore";
import { ApiError } from "../../shared/api/types";
import { formatAmount, listIncome, updateIncome, voidIncome, type LedgerEntry } from "./api";
import styles from "./OrgFinancePage.module.css";

type Action = { kind: "edit" | "undo"; entry: LedgerEntry };

/**
 * What one bus collected on one day, with a way to correct it. A day may hold several entries
 * (a part payment, then the rest), so each is corrected on its own. Undo voids the entry: it
 * stays on record with its reason and leaves every total, and the day is missing again.
 */
export function DailyCollectionEntries({
  vehicleId,
  busLabel,
  day,
  today,
}: {
  vehicleId: string;
  busLabel: string;
  day: string;
  today: string;
}) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [action, setAction] = useState<Action | null>(null);
  const [amount, setAmount] = useState("");
  const [newDay, setNewDay] = useState("");
  const [reason, setReason] = useState("");

  const entries = useQuery({
    queryKey: ["school-finance", "daily-fares", "entries", vehicleId, day],
    queryFn: () =>
      listIncome({
        page: 1,
        pageSize: 100,
        sort: { field: "created_at", direction: "asc" },
        filters: { vehicle_id: vehicleId, occurred_on: day, income_type: "daily_vehicle" },
        search: "",
      }),
  });
  const live = (entries.data?.data ?? []).filter((entry) => !entry.isVoided);

  const done = (title: string) => {
    queryClient.invalidateQueries({ queryKey: ["school-finance"] });
    toast.success(title, "The bus's totals, Profit & Loss and reports are updated.");
    setAction(null);
  };
  const failed = (title: string) => (error: unknown) =>
    toast.error(title, error instanceof ApiError ? error.message : "Please try again.");

  const edit = useMutation({
    // The update replaces the whole record, so what this dialog does not show is sent back as is.
    mutationFn: (entry: LedgerEntry) =>
      updateIncome(entry.id, {
        amount: amount.trim(),
        currency: entry.currency,
        occurredOn: newDay,
        incomeType: "daily_vehicle",
        vehicleId,
        categoryId: entry.categoryId,
        description: entry.description,
        reference: entry.reference,
      }),
    onSuccess: () => done("Collection corrected"),
    onError: failed("Could not correct the collection"),
  });
  const undo = useMutation({
    mutationFn: (entry: LedgerEntry) => voidIncome(entry.id, reason.trim()),
    onSuccess: () => done("Collection undone"),
    onError: failed("Could not undo the collection"),
  });

  function open(next: Action): void {
    setAmount(next.entry.amount);
    setNewDay(next.entry.occurredOn);
    setReason("Entered by mistake");
    setAction(next);
  }

  return (
    <>
      {entries.isLoading ? (
        <p className={styles.note}>Loading…</p>
      ) : entries.isError ? (
        <p role="alert" className={styles.note}>Could not load this day's collections.</p>
      ) : (
        live.map((entry) => (
          <div key={entry.id} className={styles.rowActions}>
            <span>
              {formatAmount(entry.amount, entry.currency)}
              {entry.description ? ` · ${entry.description}` : ""}
            </span>
            <Button size="sm" variant="secondary" onClick={() => open({ kind: "edit", entry })}>
              Edit
            </Button>
            <Button size="sm" variant="secondary" onClick={() => open({ kind: "undo", entry })}>
              Undo
            </Button>
          </div>
        ))
      )}

      <ConfirmDialog
        open={action?.kind === "edit"}
        title={`Correct collection — ${busLabel}`}
        description="Every total is recalculated from the corrected amount and day."
        confirmLabel="Save changes"
        loading={edit.isPending}
        confirmDisabled={
          !/^\d{1,13}(\.\d{1,2})?$/.test(amount.trim()) || Number(amount) <= 0 || newDay === "" || newDay > today
        }
        onConfirm={() => action && edit.mutate(action.entry)}
        onCancel={() => setAction(null)}
      >
        <FormField label="Day">
          <Input type="date" value={newDay} max={today} onChange={(e) => setNewDay(e.target.value)} aria-label="Corrected day" />
        </FormField>
        <FormField label={`Amount (${action?.entry.currency ?? ""})`}>
          <Input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} aria-label="Corrected amount" />
        </FormField>
      </ConfirmDialog>

      <ConfirmDialog
        open={action?.kind === "undo"}
        title={`Undo collection — ${busLabel}`}
        description={
          action
            ? `${formatAmount(action.entry.amount, action.entry.currency)} on ${action.entry.occurredOn} will no longer count anywhere. It stays on record as voided.`
            : ""
        }
        confirmLabel="Undo collection"
        tone="danger"
        loading={undo.isPending}
        confirmDisabled={reason.trim() === ""}
        onConfirm={() => action && undo.mutate(action.entry)}
        onCancel={() => setAction(null)}
      >
        <FormField label="Reason">
          <Input value={reason} maxLength={255} onChange={(e) => setReason(e.target.value)} aria-label="Undo reason" />
        </FormField>
      </ConfirmDialog>
    </>
  );
}
