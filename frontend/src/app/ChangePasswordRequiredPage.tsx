import { useState } from "react";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { Eye, EyeOff, KeyRound } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { changePassword } from "../shared/api/authApi";
import { ApiError } from "../shared/api/types";
import { getDashboardHomePath } from "../shared/auth/dashboard";
import { Button } from "../shared/components/Button/Button";
import { FormField } from "../shared/components/FormField/FormField";
import { Input } from "../shared/components/Input/Input";
import { useToast } from "../shared/components/Toast/toastStore";
import { useAuthStore } from "../shared/stores/authStore";
import styles from "./ChangePasswordRequiredPage.module.css";

const schema = z
  .object({
    currentPassword: z.string().optional(),
    newPassword: z.string().min(10, "Must be at least 10 characters"),
    confirmPassword: z.string(),
  })
  .refine((values) => values.newPassword === values.confirmPassword, {
    message: "Passwords do not match",
    path: ["confirmPassword"],
  });

type FormValues = z.infer<typeof schema>;

/**
 * ADR-0017 / ADR-0017 Amendment: `RouteGuard` (`enforcePasswordChange`) redirects here — before
 * any other `/platform`/`/org` route — whenever the signed-in principal still holds a one-time
 * hand-off temporary password (`Principal.isPasswordChangeRequired`, sourced from the backend's
 * own login/refresh response, not a client-only flag per `.claude/rules/frontend.md` #2).
 * Voluntary password changes (when `isPasswordChangeRequired` is false) also ask for
 * `current_password`, matching the backend's `ChangePasswordCommand` rule.
 */
export function ChangePasswordRequiredPage() {
  const toast = useToast();
  const navigate = useNavigate();
  const principal = useAuthStore((s) => s.principal);
  const clearPasswordChangeRequired = useAuthStore((s) => s.clearPasswordChangeRequired);
  const requiresCurrentPassword = principal?.isPasswordChangeRequired === false;

  const [showCurrentPassword, setShowCurrentPassword] = useState(false);
  const [showNewPassword, setShowNewPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);

  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { currentPassword: "", newPassword: "", confirmPassword: "" },
  });

  const mutation = useMutation({
    mutationFn: (values: FormValues) =>
      changePassword(values.newPassword, requiresCurrentPassword ? values.currentPassword : undefined),
    onSuccess: () => {
      clearPasswordChangeRequired();
      toast.success("Password changed", "You're all set.");
      navigate(principal ? getDashboardHomePath(principal.role) : "/", { replace: true });
    },
    onError: (error) => {
      const message =
        error instanceof ApiError ? error.message : "Could not change the password.";
      toast.error("Change failed", message);
    },
  });

  const onValid = handleSubmit((values) => {
    if (requiresCurrentPassword && !values.currentPassword?.trim()) {
      setError("currentPassword", { message: "Current password is required" });
      return;
    }
    mutation.mutate(values);
  });

  return (
    <main className={styles.page}>
      <div className={styles.card}>
        <div className={styles.brand}>
          <span className={styles.icon}>
            <KeyRound size={22} />
          </span>
          <div className={styles.heading}>Set a new password</div>
          <p className={styles.tagline}>
            {requiresCurrentPassword
              ? "Enter your current password and choose a new password."
              : "Your account was created with a temporary password. Choose a new one before continuing."}
          </p>
        </div>

        <form className={styles.form} onSubmit={onValid} noValidate>
          {requiresCurrentPassword && (
            <FormField label="Current password" error={errors.currentPassword?.message}>
              <div className={styles.passwordWrapper}>
                <Input
                  type={showCurrentPassword ? "text" : "password"}
                  autoComplete="current-password"
                  autoFocus
                  invalid={!!errors.currentPassword}
                  className={styles.passwordInput}
                  {...register("currentPassword")}
                />
                <button
                  type="button"
                  className={styles.passwordToggle}
                  onClick={() => setShowCurrentPassword((p) => !p)}
                  aria-label={showCurrentPassword ? "Hide password" : "Show password"}
                >
                  {showCurrentPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </FormField>
          )}
          <FormField label="New password" error={errors.newPassword?.message}>
            <div className={styles.passwordWrapper}>
              <Input
                type={showNewPassword ? "text" : "password"}
                autoComplete="new-password"
                autoFocus={!requiresCurrentPassword}
                invalid={!!errors.newPassword}
                className={styles.passwordInput}
                {...register("newPassword")}
              />
              <button
                type="button"
                className={styles.passwordToggle}
                onClick={() => setShowNewPassword((p) => !p)}
                aria-label={showNewPassword ? "Hide password" : "Show password"}
              >
                {showNewPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
          </FormField>
          <FormField label="Confirm password" error={errors.confirmPassword?.message}>
            <div className={styles.passwordWrapper}>
              <Input
                type={showConfirmPassword ? "text" : "password"}
                autoComplete="new-password"
                invalid={!!errors.confirmPassword}
                className={styles.passwordInput}
                {...register("confirmPassword")}
              />
              <button
                type="button"
                className={styles.passwordToggle}
                onClick={() => setShowConfirmPassword((p) => !p)}
                aria-label={showConfirmPassword ? "Hide password" : "Show password"}
              >
                {showConfirmPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
          </FormField>

          <Button
            type="submit"
            fullWidth
            loading={isSubmitting || mutation.isPending}
          >
            Change password
          </Button>
        </form>
      </div>
    </main>
  );
}
