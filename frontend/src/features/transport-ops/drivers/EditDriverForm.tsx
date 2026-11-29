import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Copy, Pencil } from "lucide-react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { ApiError } from "../../../shared/api/types";
import { Button } from "../../../shared/components/Button/Button";
import { FormDrawer } from "../../../shared/components/Drawer/FormDrawer";
import { FormField } from "../../../shared/components/FormField/FormField";
import { Input } from "../../../shared/components/Input/Input";
import { PhoneInput } from "../../../shared/components/Input/PhoneInput";
import { useToast } from "../../../shared/components/Toast/toastStore";
import { updateDriver, type Driver, type DriverSummary, type UpdateDriverInput } from "./api";
import styles from "./CreateDriverForm.module.css";

const FULL_NAME_MAX_LENGTH = 200;
const LICENSE_NO_MAX_LENGTH = 64;
const E164_PATTERN = /^\+[1-9]\d{1,14}$/;
const PHONE_MAX_LENGTH = 32;

const schema = z.object({
  fullName: z
    .string()
    .trim()
    .min(1, "Full name is required")
    .max(FULL_NAME_MAX_LENGTH, `Full name must be at most ${FULL_NAME_MAX_LENGTH} characters`),
  phone: z
    .string()
    .trim()
    .refine((value) => value === "" || (E164_PATTERN.test(value) && value.length <= PHONE_MAX_LENGTH), {
      message: "Phone must be E.164 format, e.g. +252612345678",
    }),
  email: z.string().trim().refine((value) => value === "" || z.string().email().safeParse(value).success, {
    message: "Must be a valid email address",
  }),
  licenseNo: z
    .string()
    .trim()
    .min(1, "License number is required")
    .max(LICENSE_NO_MAX_LENGTH, `License number must be at most ${LICENSE_NO_MAX_LENGTH} characters`),
});

type FormValues = z.infer<typeof schema>;

export interface EditDriverFormProps {
  open: boolean;
  onClose: () => void;
  driver: Driver | null;
  fallbackSummary?: DriverSummary | null;
  onUpdated?: (driver: Driver) => void;
}

/**
 * `PATCH /drivers/{id}` — edits driver profile fields (`fullName`, `phone`, `email`,
 * `licenseNo`), keeping `Driver`, `TransportStaff`, and linked `iam.User` in sync. If
 * re-linking a driver away from a non-driver account provisions a new driver login, shows the
 * one-time temporary password cleanly for hand-off.
 */
export function EditDriverForm({ open, onClose, driver, fallbackSummary, onUpdated }: EditDriverFormProps) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [issuedPassword, setIssuedPassword] = useState<string | null>(null);
  const [savedName, setSavedName] = useState("");
  const [copied, setCopied] = useState(false);

  const initialFullName = driver?.fullName ?? fallbackSummary?.fullName ?? "";
  const initialPhone = driver?.phone ?? fallbackSummary?.phone ?? "";
  const initialEmail = driver?.email ?? fallbackSummary?.email ?? "";
  const initialLicenseNo = driver?.licenseNo ?? fallbackSummary?.licenseNo ?? "";
  const currentUserRole = driver?.userRole ?? fallbackSummary?.userRole ?? null;

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      fullName: initialFullName,
      phone: initialPhone,
      email: initialEmail,
      licenseNo: initialLicenseNo,
    },
  });

  useEffect(() => {
    if (open) {
      reset({
        fullName: initialFullName,
        phone: initialPhone,
        email: initialEmail,
        licenseNo: initialLicenseNo,
      });
      setIssuedPassword(null);
      setSavedName("");
      setCopied(false);
    }
  }, [open, initialFullName, initialPhone, initialEmail, initialLicenseNo, reset]);

  const mutation = useMutation({
    mutationFn: (values: FormValues) => {
      if (!driver) throw new Error("No driver selected.");
      const payload: UpdateDriverInput = {
        fullName: values.fullName.trim(),
        licenseNo: values.licenseNo.trim(),
      };
      const normalizedPhone = values.phone.trim() || null;
      const normalizedEmail = values.email.trim() || null;
      if (normalizedPhone !== (initialPhone || null)) {
        payload.phone = normalizedPhone;
      }
      if (normalizedEmail !== (initialEmail || null)) {
        payload.email = normalizedEmail;
      }
      return updateDriver(driver.id, payload);
    },
    onSuccess: (updated, values) => {
      queryClient.invalidateQueries({ queryKey: ["drivers"] });
      queryClient.invalidateQueries({ queryKey: ["transport-staff"] });
      queryClient.invalidateQueries({ queryKey: ["users"] });
      onUpdated?.(updated);
      if (updated.temporaryPassword) {
        setIssuedPassword(updated.temporaryPassword);
        setSavedName(values.fullName.trim());
        return;
      }
      toast.success("Driver updated", `${values.fullName.trim()} (${updated.licenseNo})`);
      onClose();
    },
    onError: (mutationError) => {
      const message = mutationError instanceof ApiError ? mutationError.message : "Could not update the driver.";
      toast.error("Update failed", message);
    },
  });

  function handleClose(): void {
    if (mutation.isPending) return;
    setIssuedPassword(null);
    setSavedName("");
    setCopied(false);
    mutation.reset();
    onClose();
  }

  async function handleCopyPassword(): Promise<void> {
    if (!issuedPassword) return;
    try {
      await navigator.clipboard.writeText(issuedPassword);
      setCopied(true);
    } catch {
      toast.error("Could not copy", "Select and copy the password manually.");
    }
  }

  const onValid = handleSubmit((values) => mutation.mutate(values));

  if (issuedPassword) {
    return (
      <FormDrawer
        open={open}
        onClose={handleClose}
        icon={<CheckCircle2 size={22} />}
        iconTint="var(--color-success-tint)"
        iconColor="var(--color-success)"
        title="Driver login created"
        subtitle={`${savedName}'s dedicated driver login is ready`}
        footer={
          <div className={styles.footerActions}>
            <Button type="button" variant="primary" onClick={handleClose}>
              Done
            </Button>
          </div>
        }
      >
        <div className={styles.successPanel}>
          <p>
            Share this one-time password with <strong>{savedName}</strong> — it will not be shown again.
          </p>
          <div className={styles.passwordRow}>
            <code className={styles.password}>{issuedPassword}</code>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              leadingIcon={<Copy size={13} />}
              onClick={() => void handleCopyPassword()}
            >
              {copied ? "Copied" : "Copy"}
            </Button>
          </div>
        </div>
      </FormDrawer>
    );
  }

  return (
    <FormDrawer
      open={open}
      onClose={handleClose}
      icon={<Pencil size={20} />}
      iconTint="var(--color-brand-primary-tint)"
      iconColor="var(--color-brand-primary)"
      title="Edit driver"
      subtitle="Updates name, phone, license, and linked login"
      footer={
        <div className={styles.footerActions}>
          <Button type="button" variant="secondary" onClick={handleClose} disabled={mutation.isPending}>
            Cancel
          </Button>
          <Button type="button" variant="primary" loading={isSubmitting || mutation.isPending} onClick={onValid}>
            Save changes
          </Button>
        </div>
      }
    >
      <form className={styles.form} onSubmit={onValid} noValidate>
        <FormField label="Full name" error={errors.fullName?.message}>
          <Input placeholder="e.g. Hassan Warsame" invalid={!!errors.fullName} {...register("fullName")} />
        </FormField>

        <FormField
          label="Phone"
          hint={
            currentUserRole && currentUserRole !== "driver"
              ? `Linked account currently has role '${currentUserRole}'. Set this driver's own phone to provision a separate Driver login.`
              : "E.164 format, e.g. +252612345678."
          }
          error={errors.phone?.message}
        >
          <PhoneInput placeholder="+252612345678" invalid={!!errors.phone} {...register("phone")} />
        </FormField>

        <FormField label="Email" hint="Optional." error={errors.email?.message}>
          <Input type="email" placeholder="e.g. driver@example.com" invalid={!!errors.email} {...register("email")} />
        </FormField>

        <FormField label="License number" error={errors.licenseNo?.message}>
          <Input placeholder="e.g. DL-00231" invalid={!!errors.licenseNo} {...register("licenseNo")} />
        </FormField>
      </form>
    </FormDrawer>
  );
}
