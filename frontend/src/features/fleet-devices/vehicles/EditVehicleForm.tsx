import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Truck } from "lucide-react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { ApiError } from "../../../shared/api/types";
import { Button } from "../../../shared/components/Button/Button";
import { FormDrawer } from "../../../shared/components/Drawer/FormDrawer";
import { FormField } from "../../../shared/components/FormField/FormField";
import { Input } from "../../../shared/components/Input/Input";
import { useToast } from "../../../shared/components/Toast/toastStore";
import { Select } from "../../../shared/components/Select/Select";
import {
  updateVehicleDetails,
  type Vehicle,
  type VehicleServiceMode,
  type VehicleType,
} from "./api";
import { SERVICE_MODE_LABELS, VEHICLE_TYPE_LABELS } from "./labels";
import styles from "./CreateVehicleForm.module.css";

const schema = z.object({
  plateNo: z.string().trim().min(1, "Plate number is required").max(32, "Use 32 characters or fewer"),
  label: z.string().trim().max(120, "Use 120 characters or fewer"),
  vehicleType: z.enum(["school_bus", "minibus", "van", "car"]),
  serviceMode: z.enum(["monthly_students", "daily_fare"]),
  capacity: z.string().trim().refine((value) => value === "" || /^[1-9]\d*$/.test(value), {
    message: "Capacity must be a positive whole number",
  }),
});

type FormValues = z.infer<typeof schema>;

interface EditVehicleFormProps {
  vehicle: Vehicle | null;
  onClose: () => void;
  onSaved: (vehicle: Vehicle) => void;
}

export function EditVehicleForm({ vehicle, onClose, onSaved }: EditVehicleFormProps) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { plateNo: "", label: "", vehicleType: "school_bus", serviceMode: "monthly_students", capacity: "" },
  });

  useEffect(() => {
    if (vehicle) {
      reset({
        plateNo: vehicle.plateNo,
        label: vehicle.label ?? "",
        vehicleType: vehicle.vehicleType,
        serviceMode: vehicle.serviceMode,
        capacity: vehicle.capacity?.toString() ?? "",
      });
    }
  }, [vehicle, reset]);

  const mutation = useMutation({
    mutationFn: (values: FormValues) =>
      updateVehicleDetails(vehicle!.id, {
        plateNo: values.plateNo,
        label: values.label || null,
        capacity: values.capacity ? Number(values.capacity) : null,
        vehicleType: values.vehicleType,
        serviceMode: values.serviceMode,
      }),
    onSuccess: (updatedVehicle) => {
      queryClient.invalidateQueries({ queryKey: ["vehicles", "list"] });
      queryClient.invalidateQueries({ queryKey: ["vehicles", "detail", updatedVehicle.id] });
      toast.success("Vehicle updated", `${updatedVehicle.plateNo} has been updated.`);
      onSaved(updatedVehicle);
    },
    onError: (error) => {
      const message = error instanceof ApiError ? error.message : "Could not update the vehicle.";
      toast.error("Update failed", message);
    },
  });

  function close(): void {
    if (mutation.isPending) return;
    reset();
    mutation.reset();
    onClose();
  }

  const onValid = handleSubmit((values) => mutation.mutate(values));

  return (
    <FormDrawer
      open={vehicle !== null}
      onClose={close}
      icon={<Truck size={22} />}
      iconTint="var(--color-brand-primary-tint)"
      iconColor="var(--color-brand-primary)"
      title="Edit vehicle"
      subtitle={vehicle?.plateNo}
      footer={
        <div className={styles.footerActions}>
          <Button type="button" variant="secondary" onClick={close} disabled={mutation.isPending}>
            Cancel
          </Button>
          <Button type="button" variant="primary" loading={isSubmitting || mutation.isPending} onClick={onValid}>
            Save changes
          </Button>
        </div>
      }
    >
      <form className={styles.form} onSubmit={onValid} noValidate>
        <FormField label="Plate number" error={errors.plateNo?.message}>
          <Input placeholder="e.g. ABC-1234" invalid={!!errors.plateNo} {...register("plateNo")} />
        </FormField>
        <FormField label="Bus name" hint="Optional friendly name, such as Bus 12." error={errors.label?.message}>
          <Input placeholder="e.g. Bus 12" invalid={!!errors.label} {...register("label")} />
        </FormField>
        <FormField label="Vehicle type">
          <Select aria-label="Vehicle type" {...register("vehicleType")}>
            {(Object.keys(VEHICLE_TYPE_LABELS) as VehicleType[]).map((key) => (
              <option key={key} value={key}>
                {VEHICLE_TYPE_LABELS[key]}
              </option>
            ))}
          </Select>
        </FormField>
        <FormField
          label="Service"
          hint="A vehicle is either a monthly bus (students, parent invoices) or a daily-fare vehicle. Students already on a bus stay on its monthly invoices, so move them first."
        >
          <Select aria-label="Service" {...register("serviceMode")}>
            {(Object.keys(SERVICE_MODE_LABELS) as VehicleServiceMode[]).map((key) => (
              <option key={key} value={key}>
                {SERVICE_MODE_LABELS[key]}
              </option>
            ))}
          </Select>
        </FormField>
        <FormField label="Capacity" hint="Optional number of seats." error={errors.capacity?.message}>
          <Input placeholder="e.g. 32" invalid={!!errors.capacity} {...register("capacity")} />
        </FormField>
      </form>
    </FormDrawer>
  );
}
