import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { CheckCircle2, ClipboardCheck, DollarSign, XCircle } from "lucide-react";
import { apiRequest } from "../../../shared/api/client";
import { Badge } from "../../../shared/components/Badge/Badge";
import { Button } from "../../../shared/components/Button/Button";
import { ConfirmDialog } from "../../../shared/components/ConfirmDialog/ConfirmDialog";
import { DataTable } from "../../../shared/components/Table/DataTable";
import { EmptyState } from "../../../shared/components/EmptyState/EmptyState";
import { FilterChips, type FilterChipOption } from "../../../shared/components/Table/FilterChips";
import { FormDrawer } from "../../../shared/components/Drawer/FormDrawer";
import { FormField } from "../../../shared/components/FormField/FormField";
import { Input } from "../../../shared/components/Input/Input";
import { useToast } from "../../../shared/components/Toast/toastStore";
import { ApiError } from "../../../shared/api/types";

export interface AdminDriverRosterChange {
  id: string;
  organizationId: string;
  driverId: string;
  driverName: string | null;
  vehicleId: string;
  vehiclePlateNo: string | null;
  vehicleLabel: string | null;
  previousVehicleId: string | null;
  previousVehiclePlateNo: string | null;
  previousVehicleLabel: string | null;
  actionType: string;
  approvalStatus: "pending" | "approved" | "rejected" | "applied";
  studentId: string;
  studentName: string;
  parentId: string | null;
  parentName: string | null;
  parentPhone: string | null;
  createdNewStudent: boolean;
  createdNewParent: boolean;
  hasMonthlyFee: boolean;
  monthlyFee: string | null;
  currency: string | null;
  note: string | null;
  reviewNote: string | null;
  createdAt: string;
}

interface WireChange {
  id: string;
  organization_id: string;
  driver_id: string;
  driver_name: string | null;
  vehicle_id: string;
  vehicle_plate_no: string | null;
  vehicle_label: string | null;
  previous_vehicle_id: string | null;
  previous_vehicle_plate_no: string | null;
  previous_vehicle_label: string | null;
  action_type: string;
  approval_status: "pending" | "approved" | "rejected" | "applied";
  student_id: string;
  student_name: string;
  parent_id: string | null;
  parent_name: string | null;
  parent_phone: string | null;
  created_new_student: boolean;
  created_new_parent: boolean;
  has_monthly_fee: boolean;
  monthly_fee: string | null;
  currency: string | null;
  note: string | null;
  review_note: string | null;
  created_at: string;
}

export async function getPendingDriverRosterCount(): Promise<number> {
  const res = await apiRequest<{ pending_count: number }>("/driver-roster-changes/pending-count");
  return res.pending_count;
}

export async function listDriverRosterChanges(
  approvalStatus: string,
): Promise<{ pendingCount: number; items: AdminDriverRosterChange[] }> {
  const qs = approvalStatus && approvalStatus !== "all" ? `?approval_status=${approvalStatus}` : "";
  const res = await apiRequest<{ pending_count: number; items: WireChange[] }>(
    `/driver-roster-changes${qs}`,
  );
  return {
    pendingCount: res.pending_count,
    items: res.items.map((w) => ({
      id: w.id,
      organizationId: w.organization_id,
      driverId: w.driver_id,
      driverName: w.driver_name,
      vehicleId: w.vehicle_id,
      vehiclePlateNo: w.vehicle_plate_no,
      vehicleLabel: w.vehicle_label,
      previousVehicleId: w.previous_vehicle_id,
      previousVehiclePlateNo: w.previous_vehicle_plate_no,
      previousVehicleLabel: w.previous_vehicle_label,
      actionType: w.action_type,
      approvalStatus: w.approval_status,
      studentId: w.student_id,
      studentName: w.student_name,
      parentId: w.parent_id,
      parentName: w.parent_name,
      parentPhone: w.parent_phone,
      createdNewStudent: w.created_new_student,
      createdNewParent: w.created_new_parent,
      hasMonthlyFee: w.has_monthly_fee,
      monthlyFee: w.monthly_fee,
      currency: w.currency,
      note: w.note,
      reviewNote: w.review_note,
      createdAt: w.created_at,
    })),
  };
}

async function approveRosterChange(input: {
  changeId: string;
  reviewNote?: string;
  monthlyFee?: string;
  currency?: string;
  dueDay?: number;
}): Promise<void> {
  await apiRequest(`/driver-roster-changes/${input.changeId}/approve`, {
    method: "POST",
    body: {
      review_note: input.reviewNote || null,
      monthly_fee: input.monthlyFee || null,
      currency: input.currency || "USD",
      due_day: input.dueDay ?? 10,
    },
  });
}

async function rejectRosterChange(input: { changeId: string; reviewNote?: string }): Promise<void> {
  await apiRequest(`/driver-roster-changes/${input.changeId}/reject`, {
    method: "POST",
    body: { review_note: input.reviewNote || null },
  });
}

const FILTERS: FilterChipOption[] = [
  { id: "all", label: "All activity", tone: "neutral" },
  { id: "applied", label: "Applied", tone: "success" },
  { id: "pending", label: "Pending approval", tone: "warning" },
  { id: "approved", label: "Approved", tone: "success" },
  { id: "rejected", label: "Rejected", tone: "danger" },
];

export function DriverRosterReviewSection() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [statusFilter, setStatusFilter] = useState("all");
  const [approveTarget, setApproveTarget] = useState<AdminDriverRosterChange | null>(null);
  const [feeAmount, setFeeAmount] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [dueDay, setDueDay] = useState("10");
  const [reviewNote, setReviewNote] = useState("");
  const [rejectTarget, setRejectTarget] = useState<AdminDriverRosterChange | null>(null);
  const [rejectNote, setRejectNote] = useState("");

  const query = useQuery({
    queryKey: ["org", "driver-roster-changes", statusFilter],
    queryFn: () => listDriverRosterChanges(statusFilter),
  });

  const approveMutation = useMutation({
    mutationFn: () =>
      approveRosterChange({
        changeId: approveTarget!.id,
        reviewNote,
        monthlyFee: feeAmount.trim() || undefined,
        currency: currency.trim().toUpperCase() || "USD",
        dueDay: Number(dueDay) || 10,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["org", "driver-roster-changes"] });
      queryClient.invalidateQueries({ queryKey: ["students"] });
      queryClient.invalidateQueries({ queryKey: ["parents"] });
      toast.success("Approved", "Driver change approved and billing fee updated.");
      setApproveTarget(null);
      setFeeAmount("");
      setReviewNote("");
    },
    onError: (err) => toast.error("Approve failed", err instanceof ApiError ? err.message : "Failed."),
  });

  const rejectMutation = useMutation({
    mutationFn: () => rejectRosterChange({ changeId: rejectTarget!.id, reviewNote: rejectNote }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["org", "driver-roster-changes"] });
      queryClient.invalidateQueries({ queryKey: ["students"] });
      toast.success("Rejected & Reverted", "The student assignment was reverted.");
      setRejectTarget(null);
      setRejectNote("");
    },
    onError: (err) => toast.error("Reject failed", err instanceof ApiError ? err.message : "Failed."),
  });

  const columns = useMemo<ColumnDef<AdminDriverRosterChange, unknown>[]>(
    () => [
      {
        id: "student",
        header: "Student & Parent",
        cell: ({ row }) => (
          <div>
            <strong>{row.original.studentName}</strong>
            <div style={{ fontSize: "0.82rem", color: "var(--color-text-secondary)" }}>
              {row.original.parentName ?? "No parent"}
              {row.original.parentPhone ? ` · ${row.original.parentPhone}` : ""}
            </div>
            <div style={{ display: "flex", gap: 6, marginTop: 4, flexWrap: "wrap" }}>
              {row.original.createdNewStudent && <Badge variant="info">New Student</Badge>}
              {row.original.createdNewParent && <Badge variant="warning">New Parent</Badge>}
            </div>
          </div>
        ),
      },
      {
        id: "action",
        header: "Driver & Action",
        cell: ({ row }) => (
          <div>
            <Badge variant="neutral">{row.original.actionType.replace(/_/g, " ")}</Badge>
            <div style={{ fontSize: "0.82rem", color: "var(--color-text-secondary)", marginTop: 4 }}>
              Driver: {row.original.driverName ?? row.original.driverId} · Bus:{" "}
              {row.original.previousVehicleLabel ?? row.original.previousVehiclePlateNo ?? "—"}
              {" → "}
              {row.original.vehicleLabel ?? row.original.vehiclePlateNo ?? row.original.vehicleId}
            </div>
            {row.original.note && (
              <div style={{ fontSize: "0.8rem", color: "var(--color-text-secondary)" }}>
                Note: {row.original.note}
              </div>
            )}
          </div>
        ),
      },
      {
        id: "fee",
        header: "Monthly Fee",
        cell: ({ row }) =>
          row.original.actionType === "remove_from_bus" ? (
            <Badge variant="neutral">Removed</Badge>
          ) : row.original.hasMonthlyFee ? (
            <Badge variant="success">
              {row.original.currency ?? "USD"} {row.original.monthlyFee}
            </Badge>
          ) : (
            <Badge variant="warning">Unpriced</Badge>
          ),
      },
      {
        id: "status",
        header: "Status & Actions",
        cell: ({ row }) => {
          const item = row.original;
          return (
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <Badge
                variant={
                  item.approvalStatus === "approved" || item.approvalStatus === "applied"
                    ? "success"
                    : item.approvalStatus === "rejected"
                      ? "danger"
                      : "warning"
                }
                dot
              >
                {item.approvalStatus}
              </Badge>
              {(item.approvalStatus === "pending" || (item.approvalStatus === "applied" && !item.hasMonthlyFee)) && (
                <>
                  <Button
                    size="sm"
                    leadingIcon={<CheckCircle2 size={13} />}
                    onClick={() => {
                      setApproveTarget(item);
                      setFeeAmount(item.monthlyFee ?? "");
                      setReviewNote("");
                    }}
                  >
                    {item.approvalStatus === "applied" ? "Complete Profile / Set Fee" : "Approve & Set Fee"}
                  </Button>
                  {item.approvalStatus === "pending" && <Button
                    size="sm"
                    variant="danger"
                    leadingIcon={<XCircle size={13} />}
                    onClick={() => {
                      setRejectTarget(item);
                      setRejectNote("");
                    }}
                  >
                    Reject
                  </Button>}
                </>
              )}
            </div>
          );
        },
      },
    ],
    [],
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <FilterChips options={FILTERS} activeId={statusFilter} onSelect={setStatusFilter} />
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <Badge variant="warning">Pending: {query.data?.pendingCount ?? 0}</Badge>
          <Badge variant="success">Applied: {(query.data?.items ?? []).filter((i) => i.approvalStatus === "applied").length}</Badge>
          <Badge variant="neutral">Students added/transferred/removed: {query.data?.items.length ?? 0}</Badge>
        </div>
      </div>

      <DataTable
        columns={columns}
        data={query.data?.items ?? []}
        getRowId={(r) => r.id}
        isLoading={query.isLoading}
        emptyState={
          <EmptyState
            icon={<ClipboardCheck size={22} />}
            title="No driver roster changes"
            description="Driver additions and bus transfers appear here immediately with the driver, bus, and student recorded. Admins can complete missing profile and fee information."
          />
        }
      />

      <FormDrawer
        open={approveTarget !== null}
        onClose={() => setApproveTarget(null)}
        icon={<DollarSign size={20} />}
        iconTint="var(--color-brand-primary-tint)"
        iconColor="var(--color-brand-primary)"
        title={`Approve · ${approveTarget?.studentName ?? ""}`}
        subtitle="Confirm driver change and optionally assign monthly transportation fee"
        footer={
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
            <Button variant="secondary" onClick={() => setApproveTarget(null)}>
              Cancel
            </Button>
            <Button loading={approveMutation.isPending} onClick={() => approveMutation.mutate()}>
              Approve{feeAmount.trim() ? " & Save Fee" : ""}
            </Button>
          </div>
        }
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {approveTarget && approveTarget.actionType !== "remove_from_bus" && (
            <>
              <FormField label="Monthly Fee (optional — leave blank to price later)">
                <Input
                  placeholder="e.g. 25.00"
                  value={feeAmount}
                  onChange={(e) => setFeeAmount(e.target.value)}
                />
              </FormField>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                <FormField label="Currency">
                  <Input value={currency} onChange={(e) => setCurrency(e.target.value)} maxLength={3} />
                </FormField>
                <FormField label="Billing Due Day (1-28)">
                  <Input type="number" min={1} max={28} value={dueDay} onChange={(e) => setDueDay(e.target.value)} />
                </FormField>
              </div>
            </>
          )}
          <FormField label="Admin Review Note (optional)">
            <Input value={reviewNote} onChange={(e) => setReviewNote(e.target.value)} />
          </FormField>
        </div>
      </FormDrawer>

      <ConfirmDialog
        open={rejectTarget !== null}
        title={`Reject change for ${rejectTarget?.studentName ?? ""}?`}
        description="Rejecting reverts the student's bus assignment back to its previous state (or disables a newly enrolled student)."
        tone="danger"
        confirmLabel="Reject & Revert"
        loading={rejectMutation.isPending}
        onCancel={() => setRejectTarget(null)}
        onConfirm={() => rejectMutation.mutate()}
      >
        <FormField label="Reason for Rejection">
          <Input value={rejectNote} onChange={(e) => setRejectNote(e.target.value)} />
        </FormField>
      </ConfirmDialog>
    </div>
  );
}
