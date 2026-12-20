import { useEffect, useMemo } from "react";
import { Wallet } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "../../../shared/components/Button/Button";
import { FormDrawer } from "../../../shared/components/Drawer/FormDrawer";
import { FormField } from "../../../shared/components/FormField/FormField";
import { Input } from "../../../shared/components/Input/Input";
import { Select } from "../../../shared/components/Select/Select";
import { useToast } from "../../../shared/components/Toast/toastStore";
import { ApiError } from "../../../shared/api/types";
import { createCategory, listCategories, listExpenses, listVehiclesForPicker, recordExpense } from "../../school-erp/api";
import { listCrew, type Staff } from "./api";

const schema = z.object({
  period: z.string().regex(/^\d{4}-\d{2}$/, "Choose a salary month"),
  occurredOn: z.string().min(1, "Choose the payment date"),
  amount: z.string().trim().regex(/^\d{1,10}(\.\d{1,2})?$/, "Enter a valid amount"),
  categoryId: z.string(),
  vehicleId: z.string(),
});
type Values = z.infer<typeof schema>;

function currentMonth() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
}

function localToday() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

export function SalaryPaymentForm({ open, onClose, staff }: { open: boolean; onClose: () => void; staff: Staff }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const period = currentMonth();
  const categoriesQuery = useQuery({
    queryKey: ["school-erp", "salary-expense-categories", staff.organizationId],
    queryFn: () => listCategories({
      page: 1, pageSize: 100, sort: { field: "name", direction: "asc" },
      filters: { organization_id: staff.organizationId, kind: "expense" }, search: "",
    }),
    enabled: open,
  });
  const crewQuery = useQuery({
    queryKey: ["transport-staff", "crew", "staff", staff.id, "current"],
    queryFn: () => listCrew({ staffId: staff.id, current: true }),
    enabled: open,
  });
  const vehiclesQuery = useQuery({
    queryKey: ["school-finance", "vehicles", "picker"],
    queryFn: () => listVehiclesForPicker(),
    enabled: open,
    staleTime: 5 * 60_000,
  });
  const { register, handleSubmit, watch, setValue, reset, formState: { errors } } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      period,
      occurredOn: localToday(),
      amount: staff.monthlySalary ?? "",
      categoryId: "",
      vehicleId: "",
    },
  });
  useEffect(() => {
    if (open) {
      reset({ period, occurredOn: localToday(), amount: staff.monthlySalary ?? "", categoryId: "", vehicleId: "" });
    }
  }, [open, period, reset, staff.id, staff.monthlySalary]);
  const currentVehicleIds = useMemo(
    () => new Set((crewQuery.data ?? []).map((assignment) => assignment.vehicleId)),
    [crewQuery.data],
  );
  const availableVehicles = useMemo(
    () => (vehiclesQuery.data ?? []).filter((vehicle) => currentVehicleIds.size === 0 || currentVehicleIds.has(vehicle.id)),
    [currentVehicleIds, vehiclesQuery.data],
  );
  useEffect(() => {
    const assigned = [...currentVehicleIds];
    if (open && assigned.length === 1) setValue("vehicleId", assigned[0]);
  }, [currentVehicleIds, open, setValue]);
  const selectedPeriod = watch("period");
  const reference = `SALARY-${staff.id}-${selectedPeriod}`;
  const priorExpenseQuery = useQuery({
    queryKey: ["school-erp", "salary-payment", reference],
    queryFn: () => listExpenses({
      page: 1, pageSize: 1, sort: { field: "occurred_on", direction: "desc" },
      filters: { organization_id: staff.organizationId, reference, is_voided: "false" }, search: "",
    }),
    enabled: open && /^\d{4}-\d{2}$/.test(selectedPeriod),
  });
  const categories = useMemo(() => categoriesQuery.data?.data ?? [], [categoriesQuery.data]);
  const mutation = useMutation({
    mutationFn: async (values: Values) => {
      let categoryId = values.categoryId || categories.find(
        (category) => category.status === "active" && category.name.trim().toLowerCase() === "bus staff salaries",
      )?.id;
      if (!categoryId) {
        try {
          categoryId = (await createCategory({
            name: "Bus staff salaries",
            kind: "expense",
            description: "Monthly salary payments to bus staff",
          })).id;
        } catch {
          categoryId = undefined;
        }
      }
      // The pre-selected bus depends on two queries finishing in order; decide at save time so a
      // payment is never saved without the one bus this person works on (ADR-0071).
      let vehicleId = values.vehicleId || null;
      if (!vehicleId) {
        const crew = await listCrew({ staffId: staff.id, current: true });
        const buses = new Set(crew.map((assignment) => assignment.vehicleId));
        if (buses.size === 1) vehicleId = [...buses][0];
      }
      return recordExpense({
        amount: values.amount,
        currency: staff.salaryCurrency ?? "USD",
        occurredOn: values.occurredOn,
        categoryId: categoryId ?? null,
        vehicleId,
        description: `Bus staff salary paid to ${staff.fullName} for ${values.period}`,
        reference: `SALARY-${staff.id}-${values.period}`,
      });
    },
    onSuccess: (_, values) => {
      queryClient.invalidateQueries({ queryKey: ["school-erp"] });
      queryClient.invalidateQueries({ queryKey: ["school-finance"] });
      toast.success("Salary payment recorded", `${staff.fullName} · ${values.period}`);
      onClose();
    },
    onError: (error) => toast.error("Could not record salary payment", error instanceof ApiError ? error.message : "Please try again."),
  });
  const alreadyPaid = Boolean(priorExpenseQuery.data?.data.some((entry) => entry.reference === reference && !entry.isVoided));
  const submit = handleSubmit((values) => mutation.mutate(values));

  return (
    <FormDrawer
      open={open}
      onClose={() => !mutation.isPending && onClose()}
      icon={<Wallet size={22} />}
      iconTint="var(--color-brand-primary-tint)"
      iconColor="var(--color-brand-primary)"
      title={`Pay ${staff.fullName}`}
      subtitle="The payment will be recorded as a school expense and reduce net income."
      footer={<div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
        <Button variant="secondary" onClick={onClose} disabled={mutation.isPending}>Cancel</Button>
        <Button variant="primary" onClick={submit} loading={mutation.isPending} disabled={alreadyPaid || priorExpenseQuery.isLoading || priorExpenseQuery.isError}>
          {alreadyPaid ? "Already recorded this month" : "Record salary payment"}
        </Button>
      </div>}
    >
      <form onSubmit={submit} noValidate>
        <FormField label="Salary month" error={errors.period?.message}>
          <Input type="month" {...register("period")} aria-label="Salary month" />
        </FormField>
        <FormField label="Payment date" error={errors.occurredOn?.message}>
          <Input type="date" {...register("occurredOn")} aria-label="Payment date" />
        </FormField>
        <FormField label={`Amount (${staff.salaryCurrency ?? "USD"})`} error={errors.amount?.message}>
          <Input type="number" min="0.01" step="0.01" {...register("amount")} aria-label="Salary payment amount" />
        </FormField>
        <FormField label="Bus (optional)" error={errors.vehicleId?.message} hint="This links the salary expense to the bus and its crew.">
          <Select {...register("vehicleId")} aria-label="Salary bus" disabled={vehiclesQuery.isLoading}>
            <option value="">No bus</option>
            {availableVehicles.map((vehicle) => (
              <option key={vehicle.id} value={vehicle.id}>
                {vehicle.label}
              </option>
            ))}
          </Select>
        </FormField>
        <FormField label="Expense category" hint="Optional; choose the salaries category if your school has created one.">
          <Select {...register("categoryId")} aria-label="Salary expense category">
            <option value="">Uncategorized salary expense</option>
            {categories.filter((category) => category.status === "active").map((category) => (
              <option key={category.id} value={category.id}>{category.name}</option>
            ))}
          </Select>
        </FormField>
      </form>
      {alreadyPaid && <p role="status">A salary expense for this employee and month is already recorded.</p>}
      {priorExpenseQuery.isError && <p role="alert">Could not verify whether this month's salary was already paid. Try again before recording it.</p>}
    </FormDrawer>
  );
}
