import { Fragment, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bus } from "lucide-react";
import { Button } from "../../shared/components/Button/Button";
import { CardBody, CardHeader } from "../../shared/components/Card/Card";
import { ConfirmDialog } from "../../shared/components/ConfirmDialog/ConfirmDialog";
import { FormField } from "../../shared/components/FormField/FormField";
import { Input } from "../../shared/components/Input/Input";
import { Select } from "../../shared/components/Select/Select";
import { useToast } from "../../shared/components/Toast/toastStore";
import { ApiError } from "../../shared/api/types";
import {
  clearDailyFareOffDay,
  formatAmount,
  getDailyFareReport,
  listDailyBuses,
  listDailyFares,
  markDailyFareOffDay,
  recordExpense,
  recordIncome,
  setDailyFare,
  type DailyBus,
  type DailyFare,
  type DailyFareDay,
  type DailyFareDayStatus,
  type OffDayReason,
} from "./api";
import { DailyCollectionEntries } from "./DailyCollectionEntries";
import styles from "./OrgFinancePage.module.css";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** A daily bus works all seven days; a day it does not work is marked off, one day at a time. */
const EVERY_DAY = [0, 1, 2, 3, 4, 5, 6];

const STATUS_LABEL: Record<DailyFareDayStatus, string> = {
  collected: "Collected",
  partial: "Part paid",
  missing: "Missing",
  off: "Day off",
  not_scheduled: "Not a working day",
  upcoming: "Upcoming",
};

const REASON_LABEL: Record<OffDayReason, string> = {
  technical: "Technical problem",
  holiday: "Holiday",
  other: "Other",
};

function isoDay(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function monthStart(): string {
  const now = new Date();
  return isoDay(new Date(now.getFullYear(), now.getMonth(), 1));
}

function describeFare(fare: DailyFare | undefined): string {
  if (!fare || fare.dailyFee === null) return "No fare set";
  // Fares saved when working days were still chosen keep their gap until the fare is saved again.
  const idle = EVERY_DAY.filter((d) => !fare.weekdays.includes(d)).map((d) => WEEKDAYS[d]);
  const days = idle.length ? `not ${idle.join(", ")}` : "every day";
  return `${formatAmount(fare.dailyFee, fare.currency)} / day · ${days}`;
}

type Dialog =
  | { kind: "fare"; bus: DailyBus }
  | { kind: "off"; bus: DailyBus; day: string }
  | { kind: "collect"; bus: DailyBus; day: string; amount: string }
  | { kind: "expense"; bus: DailyBus };

/**
 * ADR-0070. Daily buses must collect a fixed fare every day of the week. This tab shows, per bus,
 * what was expected, what arrived and what is missing, and lets the Org Admin set the fare, mark a
 * day off (breakdown, service, a day off) and record a day's collection. What is collected is
 * ordinary daily-vehicle income, so nothing is entered twice.
 */
export function DailyBusesSection({ canManage }: { canManage: boolean }) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [start, setStart] = useState(monthStart());
  const [end, setEnd] = useState(isoDay(new Date()));
  const [selected, setSelected] = useState<string | null>(null);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [correctingDay, setCorrectingDay] = useState<string | null>(null);

  const buses = useQuery({ queryKey: ["school-finance", "daily-buses"], queryFn: listDailyBuses });
  const fares = useQuery({ queryKey: ["school-finance", "daily-fares"], queryFn: listDailyFares });
  const report = useQuery({
    queryKey: ["school-finance", "daily-fares", "report", start, end],
    queryFn: () => getDailyFareReport(start, end),
    enabled: start !== "" && end !== "" && start <= end,
  });
  const detail = useQuery({
    queryKey: ["school-finance", "daily-fares", "report", start, end, selected],
    queryFn: () => getDailyFareReport(start, end, { vehicleId: selected! }),
    enabled: selected !== null && start <= end,
  });

  const fareById = useMemo(() => new Map((fares.data ?? []).map((f) => [f.vehicleId, f])), [fares.data]);
  const reportById = useMemo(
    () => new Map((report.data?.vehicles ?? []).map((v) => [v.vehicleId, v])),
    [report.data],
  );
  const currency = report.data?.currency ?? "USD";

  const refresh = () => queryClient.invalidateQueries({ queryKey: ["school-finance"] });
  const onError = (title: string) => (error: unknown) =>
    toast.error(title, error instanceof ApiError ? error.message : "Please try again.");

  // Form state for the open dialog.
  const [fee, setFee] = useState("");
  const [from, setFrom] = useState(isoDay(new Date()));
  const [reason, setReason] = useState<OffDayReason>("technical");
  const [note, setNote] = useState("");
  const [amount, setAmount] = useState("");
  const [day, setDay] = useState("");

  function open(next: Dialog): void {
    setDialog(next);
    if (next.kind === "fare") {
      const current = fareById.get(next.bus.id);
      setFee(current?.dailyFee ?? "");
      setFrom(isoDay(new Date()));
    } else if (next.kind === "off") {
      setDay(next.day);
      setReason("technical");
      setNote("");
    } else if (next.kind === "expense") {
      setDay(isoDay(new Date()));
      setAmount("");
      setNote("");
    } else {
      setDay(next.day);
      setAmount(next.amount);
    }
  }

  const saveFare = useMutation({
    mutationFn: (busId: string) =>
      setDailyFare(busId, { dailyFee: fee.trim(), currency, weekdays: EVERY_DAY, effectiveFrom: from }),
    onSuccess: () => { refresh(); toast.success("Fare saved", "Earlier days keep their old fare."); setDialog(null); },
    onError: onError("Could not save the fare"),
  });
  const markOff = useMutation({
    mutationFn: (busId: string) =>
      markDailyFareOffDay(busId, { day, reason, note: note.trim() || null }),
    onSuccess: () => { refresh(); toast.success("Day marked off", day); setDialog(null); },
    onError: onError("Could not mark the day"),
  });
  const clearOff = useMutation({
    mutationFn: (input: { busId: string; day: string }) => clearDailyFareOffDay(input.busId, input.day),
    onSuccess: () => { refresh(); toast.success("Day is expected again"); },
    onError: onError("Could not change the day"),
  });
  const collect = useMutation({
    mutationFn: (busId: string) =>
      recordIncome({
        amount: amount.trim(), currency, occurredOn: day, incomeType: "daily_vehicle", vehicleId: busId,
      }),
    onSuccess: () => { refresh(); toast.success("Collection recorded", day); setDialog(null); },
    onError: onError("Could not record the collection"),
  });

  const expense = useMutation({
    mutationFn: (busId: string) =>
      recordExpense({
        amount: amount.trim(), currency, occurredOn: day, vehicleId: busId,
        description: note.trim() || null,
      }),
    onSuccess: () => { refresh(); toast.success("Expense recorded", day); setDialog(null); },
    onError: onError("Could not record the expense"),
  });

  const rows = buses.data ?? [];
  const selectedBus = rows.find((b) => b.id === selected) ?? null;
  const selectedReport = selected ? detail.data?.vehicles[0] : undefined;
  const selectedFare = selected ? fareById.get(selected) : undefined;

  function remaining(d: DailyFareDay): string {
    const left = Number(d.expected) - Number(d.collected);
    return left > 0 ? left.toFixed(2) : "";
  }

  return (
    <>
      <CardHeader
        icon={<Bus size={18} />}
        title="Daily buses"
        subtitle="A daily bus must collect its fare every day, unless you mark that day off. Missing days are shown, never dropped."
      />
      <CardBody className={styles.filterRow}>
        <FormField label="From">
          <Input type="date" value={start} max={end} onChange={(e) => setStart(e.target.value)} aria-label="From" />
        </FormField>
        <FormField label="To">
          <Input type="date" value={end} min={start} onChange={(e) => setEnd(e.target.value)} aria-label="To" />
        </FormField>
      </CardBody>
      {report.data && (
        <CardBody>
          <p className={styles.note}>
            Expected <strong>{formatAmount(report.data.expectedAmount, currency)}</strong> · Collected{" "}
            <strong>{formatAmount(report.data.collectedAmount, currency)}</strong> · Missing{" "}
            <strong>{formatAmount(report.data.shortfallAmount, currency)}</strong> ({report.data.missingDays} days)
          </p>
          <p className={styles.note}>
            Collected <strong>{formatAmount(report.data.collectedAmount, currency)}</strong> − Expenses{" "}
            <strong>{formatAmount(report.data.expenseAmount, currency)}</strong> = Profit{" "}
            <strong>{formatAmount(report.data.netAmount, currency)}</strong>
          </p>
        </CardBody>
      )}
      <CardBody>
        {buses.isError || fares.isError || report.isError ? (
          <p role="alert" className={styles.note}>Could not load the daily buses.</p>
        ) : rows.length === 0 ? (
          <p className={styles.note}>
            {buses.isLoading
              ? "Loading…"
              : "No vehicle is set to the daily-fare service. Change a vehicle's service to \"Daily fare\" in Fleet → Vehicles."}
          </p>
        ) : (
          <div className={styles.tableScroll}>
          <table className={`${styles.table} ${styles.stickyActions}`}>
            <thead>
              <tr>
                <th>Bus</th><th>Fare</th><th>Expected</th><th>Collected</th><th>Missing</th><th>Missing days</th><th>Expenses</th><th>Profit</th><th />
              </tr>
            </thead>
            <tbody>
              {rows.map((bus) => {
                const fare = fareById.get(bus.id);
                const r = reportById.get(bus.id);
                return (
                  <tr key={bus.id}>
                    <td className={styles.strong}>{bus.label}</td>
                    <td className={styles.wrapCell}>{describeFare(fare)}</td>
                    <td>{r ? formatAmount(r.expectedAmount, r.currency) : "—"}</td>
                    <td>{r ? formatAmount(r.collectedAmount, r.currency) : "—"}</td>
                    <td>{r ? formatAmount(r.shortfallAmount, r.currency) : "—"}</td>
                    <td>{r ? r.missingDays + r.partialDays : "—"}</td>
                    <td>{r ? formatAmount(r.expenseAmount, r.currency) : "—"}</td>
                    <td className={styles.strong}>{r ? formatAmount(r.netAmount, r.currency) : "—"}</td>
                    <td className={styles.alignRight}>
                      <Button size="sm" variant="secondary" onClick={() => {
                        setSelected(selected === bus.id ? null : bus.id);
                        setCorrectingDay(null);
                      }}>
                        {selected === bus.id ? "Hide days" : "Days"}
                      </Button>{" "}
                      {canManage && (
                        <Button size="sm" variant="secondary" onClick={() => open({ kind: "expense", bus })}>
                          Add expense
                        </Button>
                      )}{" "}
                      {canManage && fare?.dailyFee && (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => open({ kind: "off", bus, day: isoDay(new Date()) })}
                        >
                          Day off
                        </Button>
                      )}{" "}
                      {canManage && (
                        <Button size="sm" onClick={() => open({ kind: "fare", bus })}>
                          {fare?.dailyFee ? "Change fare" : "Set fare"}
                        </Button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          </div>
        )}
      </CardBody>

      {selectedBus && (
        <CardBody>
          <h4>{selectedBus.label}</h4>
          {selectedFare?.upcomingEffectiveFrom && (
            <p className={styles.note}>
              New fare {formatAmount(selectedFare.upcomingDailyFee ?? "0", selectedFare.currency)} starts{" "}
              {selectedFare.upcomingEffectiveFrom}.
            </p>
          )}
          {detail.isLoading || !selectedReport ? (
            <p className={styles.note}>Loading…</p>
          ) : (
            <div className={styles.tableScroll}>
            <table className={styles.table}>
              <thead>
                <tr><th>Day</th><th>Status</th><th>Expected</th><th>Collected</th><th /></tr>
              </thead>
              <tbody>
                {selectedReport.days
                  .filter((d) => d.status !== "upcoming")
                  .map((d) => (
                    <Fragment key={d.day}>
                    <tr>
                      <td>{d.day}</td>
                      <td>
                        {STATUS_LABEL[d.status]}
                        {d.offReason ? ` · ${REASON_LABEL[d.offReason]}` : ""}
                      </td>
                      <td>{d.status === "not_scheduled" ? "—" : formatAmount(d.expected, currency)}</td>
                      <td>{formatAmount(d.collected, currency)}</td>
                      <td className={styles.alignRight}>
                        {canManage && (d.status === "missing" || d.status === "partial") && (
                          <>
                            <Button
                              size="sm"
                              onClick={() => open({ kind: "collect", bus: selectedBus, day: d.day, amount: remaining(d) })}
                            >
                              Record collection
                            </Button>{" "}
                            <Button size="sm" variant="secondary" onClick={() => open({ kind: "off", bus: selectedBus, day: d.day })}>
                              Mark day off
                            </Button>
                          </>
                        )}
                        {canManage && d.status === "off" && (
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => clearOff.mutate({ busId: selectedBus.id, day: d.day })}
                          >
                            Expect again
                          </Button>
                        )}{" "}
                        {canManage && Number(d.collected) > 0 && (
                          <Button
                            size="sm"
                            variant="secondary"
                            aria-expanded={correctingDay === d.day}
                            onClick={() => setCorrectingDay(correctingDay === d.day ? null : d.day)}
                          >
                            {correctingDay === d.day ? "Close" : "Edit or undo"}
                          </Button>
                        )}
                      </td>
                    </tr>
                    {canManage && correctingDay === d.day && Number(d.collected) > 0 && (
                      <tr>
                        <td colSpan={5}>
                          <DailyCollectionEntries
                            vehicleId={selectedBus.id}
                            busLabel={selectedBus.label}
                            day={d.day}
                            today={isoDay(new Date())}
                          />
                        </td>
                      </tr>
                    )}
                    </Fragment>
                  ))}
              </tbody>
            </table>
            </div>
          )}
        </CardBody>
      )}

      <ConfirmDialog
        open={dialog?.kind === "fare"}
        title={dialog?.kind === "fare" ? `Fare for ${dialog.bus.label}` : ""}
        description="The new fare applies from the date you choose. Earlier days keep the fare they had. The bus is expected to work all 7 days; mark a single day off when it does not."
        confirmLabel="Save fare"
        loading={saveFare.isPending}
        confirmDisabled={!/^\d+(\.\d{1,2})?$/.test(fee.trim()) || Number(fee) <= 0 || from === ""}
        onConfirm={() => dialog?.kind === "fare" && saveFare.mutate(dialog.bus.id)}
        onCancel={() => setDialog(null)}
      >
        <FormField label={`Fare per day (${currency})`}>
          <Input inputMode="decimal" value={fee} onChange={(e) => setFee(e.target.value)} aria-label="Daily fare" />
        </FormField>
        <FormField label="Applies from">
          <Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="Applies from" />
        </FormField>
      </ConfirmDialog>

      <ConfirmDialog
        open={dialog?.kind === "off"}
        title={dialog?.kind === "off" ? `Day off — ${dialog.bus.label}` : ""}
        description="No fare is expected from this bus on this day, so it is taken off what the bus owes."
        confirmLabel="Mark day off"
        loading={markOff.isPending}
        confirmDisabled={day === ""}
        onConfirm={() => dialog?.kind === "off" && markOff.mutate(dialog.bus.id)}
        onCancel={() => setDialog(null)}
      >
        <FormField label="Day">
          <Input type="date" value={day} onChange={(e) => setDay(e.target.value)} aria-label="Day" />
        </FormField>
        <FormField label="Reason">
          <Select value={reason} onChange={(e) => setReason(e.target.value as OffDayReason)} aria-label="Reason">
            {(Object.keys(REASON_LABEL) as OffDayReason[]).map((key) => (
              <option key={key} value={key}>{REASON_LABEL[key]}</option>
            ))}
          </Select>
        </FormField>
        <FormField label="Note (optional)">
          <Input value={note} maxLength={120} onChange={(e) => setNote(e.target.value)} aria-label="Note" />
        </FormField>
      </ConfirmDialog>

      <ConfirmDialog
        open={dialog?.kind === "expense"}
        title={dialog?.kind === "expense" ? `Expense — ${dialog.bus.label}` : ""}
        description="Charged to this bus and deducted from its collections to give its profit."
        confirmLabel="Record expense"
        loading={expense.isPending}
        confirmDisabled={!/^\d+(\.\d{1,2})?$/.test(amount.trim()) || Number(amount) <= 0 || day === ""}
        onConfirm={() => dialog?.kind === "expense" && expense.mutate(dialog.bus.id)}
        onCancel={() => setDialog(null)}
      >
        <FormField label="Day">
          <Input type="date" value={day} onChange={(e) => setDay(e.target.value)} aria-label="Expense day" />
        </FormField>
        <FormField label={`Amount (${currency})`}>
          <Input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} aria-label="Expense amount" />
        </FormField>
        <FormField label="What was it for (optional)">
          <Input value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} aria-label="Expense description" />
        </FormField>
      </ConfirmDialog>

      <ConfirmDialog
        open={dialog?.kind === "collect"}
        title={dialog?.kind === "collect" ? `Collection — ${dialog.bus.label}` : ""}
        description="Recorded as daily-vehicle income for that day."
        confirmLabel="Record"
        loading={collect.isPending}
        confirmDisabled={!/^\d+(\.\d{1,2})?$/.test(amount.trim()) || Number(amount) <= 0}
        onConfirm={() => dialog?.kind === "collect" && collect.mutate(dialog.bus.id)}
        onCancel={() => setDialog(null)}
      >
        <FormField label="Day">
          <Input type="date" value={day} onChange={(e) => setDay(e.target.value)} aria-label="Collection day" />
        </FormField>
        <FormField label={`Amount (${currency})`}>
          <Input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} aria-label="Amount collected" />
        </FormField>
      </ConfirmDialog>
    </>
  );
}
