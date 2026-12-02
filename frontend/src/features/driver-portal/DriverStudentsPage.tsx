import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ArrowRightLeft, Check, MapPin, Plus, Search, Trash2, UserPlus, Users } from "lucide-react";
import { usePageHeader } from "../../app/layout/PageHeaderContext";
import { Badge } from "../../shared/components/Badge/Badge";
import { Button } from "../../shared/components/Button/Button";
import { ConfirmDialog } from "../../shared/components/ConfirmDialog/ConfirmDialog";
import { DataTable } from "../../shared/components/Table/DataTable";
import { EmptyState } from "../../shared/components/EmptyState/EmptyState";
import { FormDrawer } from "../../shared/components/Drawer/FormDrawer";
import { FormField } from "../../shared/components/FormField/FormField";
import { Input } from "../../shared/components/Input/Input";
import { PhoneInput } from "../../shared/components/Input/PhoneInput";
import { Select } from "../../shared/components/Select/Select";
import { Tabs } from "../../shared/components/Tabs/Tabs";
import { Toggle } from "../../shared/components/Toggle/Toggle";
import { useToast } from "../../shared/components/Toast/toastStore";
import { ApiError } from "../../shared/api/types";
import {
  assignStudentStop,
  enrollDriverStudents,
  getDriverFinanceRoster,
  listDriverRoutes,
  listDriverStudents,
  listDriverTransferTargetVehicles,
  listDriverVehicles,
  listMyDriverRosterChanges,
  lookupDriverParentByPhone,
  removeDriverStudent,
  searchDriverTransferCandidates,
  setDriverStudentPaid,
  transferDriverStudent,
  type DriverRosterChangeItem,
  type DriverStudentOption,
  type DriverTransferCandidate,
} from "./api";
import styles from "./driverPortal.module.css";

interface ChildDraft {
  fullName: string;
  dateOfBirth: string;
  gender: "" | "male" | "female" | "other";
  externalRef: string;
  relationship: string;
  isPrimary: boolean;
  notes: string;
}

const EMPTY_CHILD: ChildDraft = {
  fullName: "",
  dateOfBirth: "",
  gender: "",
  externalRef: "",
  relationship: "",
  isPrimary: true,
  notes: "",
};

const E164_RE = /^\+[1-9]\d{6,14}$/;

export function DriverStudentsPage() {
  usePageHeader("Bus Students", "Add, transfer, or remove students on your assigned bus");
  const toast = useToast();
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<"roster" | "changes">("roster");
  const [selectedVehicleId, setSelectedVehicleId] = useState<string>("");

  // Add Student + Parent drawer
  const [addOpen, setAddOpen] = useState(false);
  const [parentPhone, setParentPhone] = useState("");
  const [debouncedPhone, setDebouncedPhone] = useState("");
  const [parentFullName, setParentFullName] = useState("");
  const [parentEmail, setParentEmail] = useState("");
  const [parentAltPhone, setParentAltPhone] = useState("");
  const [parentAddress, setParentAddress] = useState("");
  const [emergencyName, setEmergencyName] = useState("");
  const [emergencyPhone, setEmergencyPhone] = useState("");
  const [parentNotes, setParentNotes] = useState("");
  const [routeId, setRouteId] = useState("");
  const [pickupStopId, setPickupStopId] = useState("");
  const [dropoffStopId, setDropoffStopId] = useState("");
  const [enrollNote, setEnrollNote] = useState("");
  const [children, setChildren] = useState<ChildDraft[]>([{ ...EMPTY_CHILD }]);

  // Transfer Student drawer
  const [transferOpen, setTransferOpen] = useState(false);
  const [transferTargetBusId, setTransferTargetBusId] = useState("");
  const [transferSearch, setTransferSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [pickedCandidate, setPickedCandidate] = useState<DriverTransferCandidate | null>(null);
  const [transferRouteId, setTransferRouteId] = useState("");
  const [transferPickupId, setTransferPickupId] = useState("");
  const [transferDropoffId, setTransferDropoffId] = useState("");
  const [transferNote, setTransferNote] = useState("");

  // Assign Stop drawer
  const [stopStudent, setStopStudent] = useState<DriverStudentOption | null>(null);
  const [stopRouteId, setStopRouteId] = useState("");
  const [stopName, setStopName] = useState("");
  const [lat, setLat] = useState("");
  const [lng, setLng] = useState("");

  // Remove Confirm
  const [removeTarget, setRemoveTarget] = useState<DriverStudentOption | null>(null);
  const [removeNote, setRemoveNote] = useState("");

  const vehiclesQuery = useQuery({
    queryKey: ["driver", "vehicles"],
    queryFn: listDriverVehicles,
  });
  const vehicles = vehiclesQuery.data ?? [];
  const transferVehiclesQuery = useQuery({
    queryKey: ["driver", "transfer-target-vehicles"],
    queryFn: listDriverTransferTargetVehicles,
    enabled: transferOpen,
  });

  useEffect(() => {
    if (!selectedVehicleId && vehicles.length === 1) {
      setSelectedVehicleId(vehicles[0].id);
    }
  }, [vehicles, selectedVehicleId]);

  const effectiveVehicleId = selectedVehicleId || (vehicles.length === 1 ? vehicles[0].id : "");

  const studentsQuery = useQuery({
    queryKey: ["driver", "students", effectiveVehicleId],
    queryFn: () => listDriverStudents(effectiveVehicleId || undefined),
  });
  const financeQuery = useQuery({
    queryKey: ["driver", "finance", effectiveVehicleId],
    queryFn: () => getDriverFinanceRoster(effectiveVehicleId || undefined),
  });
  const financeMutation = useMutation({
    mutationFn: setDriverStudentPaid,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["driver", "finance"] });
      queryClient.invalidateQueries({ queryKey: ["school-finance"] });
      toast.success("Payment status updated", "The ERP payment ledger and reports have been updated.");
    },
    onError: (err) => toast.error("Payment update failed", err instanceof ApiError ? err.message : "Could not update payment."),
  });
  const financeByStudent = new Map((financeQuery.data?.students ?? []).map((item) => [item.studentId, item]));

  const changesQuery = useQuery({
    queryKey: ["driver", "roster-changes"],
    queryFn: listMyDriverRosterChanges,
  });

  const routesQuery = useQuery({
    queryKey: ["driver", "routes"],
    queryFn: () => listDriverRoutes(),
    enabled: addOpen || transferOpen || stopStudent !== null,
  });
  const routes = routesQuery.data ?? [];

  useEffect(() => {
    const h = setTimeout(() => setDebouncedPhone(parentPhone.trim()), 350);
    return () => clearTimeout(h);
  }, [parentPhone]);

  const lookupQuery = useQuery({
    queryKey: ["driver", "parent-lookup", debouncedPhone],
    queryFn: () => lookupDriverParentByPhone(debouncedPhone),
    enabled: addOpen && E164_RE.test(debouncedPhone),
    staleTime: 10_000,
  });
  const parentMatch = lookupQuery.data?.found ? lookupQuery.data : null;

  useEffect(() => {
    const h = setTimeout(() => setDebouncedSearch(transferSearch.trim()), 300);
    return () => clearTimeout(h);
  }, [transferSearch]);

  const candidatesQuery = useQuery({
    queryKey: ["driver", "transfer-candidates", debouncedSearch, effectiveVehicleId],
    queryFn: () => searchDriverTransferCandidates(debouncedSearch, effectiveVehicleId || undefined),
    enabled: transferOpen && debouncedSearch.length >= 2,
  });

  const enrollMutation = useMutation({
    mutationFn: () =>
      enrollDriverStudents({
        vehicleId: effectiveVehicleId || null,
        routeId: routeId || null,
        pickupStopId: pickupStopId || null,
        dropoffStopId: dropoffStopId || null,
        existingParentId: parentMatch?.parentId ?? null,
        parentFullName: parentMatch ? null : parentFullName,
        parentEmail: parentMatch ? null : parentEmail,
        parentPhone: parentPhone || null,
        parentAlternatePhone: parentMatch ? null : parentAltPhone,
        parentAddress: parentMatch ? null : parentAddress,
        parentEmergencyContactName: parentMatch ? null : emergencyName,
        parentEmergencyContactPhone: parentMatch ? null : emergencyPhone,
        parentNotes: parentMatch ? null : parentNotes,
        children,
        note: enrollNote,
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["driver", "students"] });
      queryClient.invalidateQueries({ queryKey: ["driver", "roster-changes"] });
      queryClient.invalidateQueries({ queryKey: ["driver", "trips"] });
      toast.success(
        "Student(s) added to bus",
        `${res.createdNewParent ? "New parent + student" : "Student linked to existing parent"} added to your bus immediately. Org Admin has been notified.`,
      );
      setAddOpen(false);
      setParentPhone("");
      setParentFullName("");
      setParentEmail("");
      setParentAltPhone("");
      setParentAddress("");
      setEmergencyName("");
      setEmergencyPhone("");
      setParentNotes("");
      setRouteId("");
      setPickupStopId("");
      setDropoffStopId("");
      setEnrollNote("");
      setChildren([{ ...EMPTY_CHILD }]);
    },
    onError: (err) => toast.error("Enrollment failed", err instanceof ApiError ? err.message : "Could not enroll student."),
  });

  const transferMutation = useMutation({
    mutationFn: () =>
      transferDriverStudent({
        studentId: pickedCandidate!.studentId,
        vehicleId: transferTargetBusId || null,
        routeId: transferRouteId || null,
        pickupStopId: transferPickupId || null,
        dropoffStopId: transferDropoffId || null,
        note: transferNote,
      }),
    onSuccess: (items) => {
      queryClient.invalidateQueries({ queryKey: ["driver", "students"] });
      queryClient.invalidateQueries({ queryKey: ["driver", "roster-changes"] });
      queryClient.invalidateQueries({ queryKey: ["driver", "trips"] });
      toast.success("Student transferred", `${items.length} student(s) moved to the selected bus.`);
      setTransferOpen(false);
      setPickedCandidate(null);
      setTransferSearch("");
      setTransferTargetBusId("");
      setTransferNote("");
    },
    onError: (err) => toast.error("Transfer failed", err instanceof ApiError ? err.message : "Could not transfer student."),
  });

  const removeMutation = useMutation({
    mutationFn: () => removeDriverStudent(removeTarget!.id, removeNote),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["driver", "students"] });
      queryClient.invalidateQueries({ queryKey: ["driver", "roster-changes"] });
      queryClient.invalidateQueries({ queryKey: ["driver", "trips"] });
      toast.success("Removed from bus", "Student removed and Org Admin notified.");
      setRemoveTarget(null);
      setRemoveNote("");
    },
    onError: (err) => toast.error("Remove failed", err instanceof ApiError ? err.message : "Could not remove student."),
  });

  const stopMutation = useMutation({
    mutationFn: () =>
      assignStudentStop({
        studentId: stopStudent!.id,
        routeId: stopRouteId,
        latitude: Number(lat),
        longitude: Number(lng),
        stopName: stopName.trim() || undefined,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["driver", "students"] });
      toast.success("Stop saved", "Pickup stop recorded for student.");
      setStopStudent(null);
    },
    onError: (err) => toast.error("Failed", err instanceof ApiError ? err.message : "Could not assign stop."),
  });

  const selectedRoute = routes.find((r) => r.id === routeId);
  const selectedTransferRoute = routes.find((r) => r.id === transferRouteId);

  const rosterColumns = useMemo<ColumnDef<DriverStudentOption, unknown>[]>(
    () => [
      {
        id: "name",
        header: "Student",
        cell: ({ row }) => (
          <div>
            <strong>{row.original.fullName}</strong>
            <div className={styles.muted}>
              {row.original.parentName
                ? `Parent: ${row.original.parentName}${row.original.parentPhone ? ` · ${row.original.parentPhone}` : ""}`
                : "No parent linked"}
            </div>
          </div>
        ),
      },
      {
        id: "route",
        header: "Route & Stop",
        cell: ({ row }) => (
          <div>
            <div>{row.original.currentRouteName ?? "No route yet"}</div>
            <div className={styles.muted}>{row.original.currentStopName ?? "No stop set"}</div>
          </div>
        ),
      },
      {
        id: "bus",
        header: "Bus",
        cell: ({ row }) => row.original.vehicleLabel ?? "Assigned bus",
      },
      {
        id: "finance",
        header: `Finance (${financeQuery.data?.period ?? ""})`,
        cell: ({ row }) => {
          const finance = financeByStudent.get(row.original.id);
          if (!finance) return <span className={styles.muted}>No current invoice</span>;
          const canToggle = finance.isPaid ? finance.canUnmarkPaid : Number(finance.balanceDue) > 0;
          return (
            <div className={styles.financeCell}>
              <div className={styles.financeAmounts}>
                <strong>{finance.currency} {finance.paidAmount} / {finance.billedAmount}</strong>
                <span className={styles.muted}>Due: {finance.currency} {finance.balanceDue}</span>
              </div>
              <Button
                size="sm"
                variant="secondary"
                className={finance.isPaid ? styles.paidButton : undefined}
                disabled={!canToggle || financeMutation.isPending}
                loading={financeMutation.isPending && financeMutation.variables?.studentId === finance.studentId}
                leadingIcon={finance.isPaid ? <Check size={13} /> : undefined}
                onClick={(e) => {
                  e.stopPropagation();
                  financeMutation.mutate({
                    studentId: finance.studentId,
                    vehicleId: finance.vehicleId,
                    paid: !finance.isPaid,
                  });
                }}
              >
                {finance.isPaid ? "Paid" : "Mark paid"}
              </Button>
            </div>
          );
        },
      },
      {
        id: "actions",
        header: "Actions",
        cell: ({ row }) => (
          <div className={styles.toolbarGroup}>
            <Button
              size="sm"
              variant="secondary"
              leadingIcon={<MapPin size={13} />}
              onClick={(e) => {
                e.stopPropagation();
                setStopStudent(row.original);
                setStopRouteId("");
                setStopName("");
                setLat("");
                setLng("");
              }}
            >
              Set Stop
            </Button>
            <Button
              size="sm"
              variant="danger"
              leadingIcon={<Trash2 size={13} />}
              onClick={(e) => {
                e.stopPropagation();
                setRemoveTarget(row.original);
                setRemoveNote("");
              }}
            >
              Remove
            </Button>
          </div>
        ),
      },
    ],
    [financeByStudent, financeMutation.isPending, financeMutation.variables, financeQuery.data?.period],
  );

  const changeColumns = useMemo<ColumnDef<DriverRosterChangeItem, unknown>[]>(
    () => [
      {
        id: "student",
        header: "Student & Parent",
        cell: ({ row }) => (
          <div>
            <strong>{row.original.studentName}</strong>
            <div className={styles.muted}>
              {row.original.parentName ?? "No parent"}
              {row.original.parentPhone ? ` · ${row.original.parentPhone}` : ""}
            </div>
          </div>
        ),
      },
      {
        id: "action",
        header: "Action",
        cell: ({ row }) => (
          <div className={styles.toolbarGroup}>
            <Badge variant="info">{row.original.actionType.replace(/_/g, " ")}</Badge>
            {row.original.createdNewParent && <Badge variant="warning">New Parent</Badge>}
          </div>
        ),
      },
      {
        id: "status",
        header: "Admin Status",
        cell: ({ row }) => {
          const st = row.original.approvalStatus;
          return (
            <div>
              <Badge variant={st === "approved" || st === "applied" ? "success" : st === "rejected" ? "danger" : "warning"} dot>
                {st}
              </Badge>
              {row.original.reviewNote && <div className={styles.muted}>{row.original.reviewNote}</div>}
            </div>
          );
        },
      },
    ],
    [],
  );

  const otherBusWarning =
    parentMatch &&
    parentMatch.existingVehicleIds.some((vid) => effectiveVehicleId && vid !== effectiveVehicleId);

  return (
    <div className={styles.page}>
      <div className={styles.toolbar}>
        <Tabs
          options={[
            { id: "roster", label: `My Bus Students (${studentsQuery.data?.length ?? 0})` },
            { id: "changes", label: `My Requests (${changesQuery.data?.length ?? 0})` },
          ]}
          activeId={tab}
          onSelect={(id) => setTab(id as "roster" | "changes")}
        />
        <div className={styles.toolbarGroup}>
          {vehicles.length > 1 && (
            <Select
              value={effectiveVehicleId}
              onChange={(e) => setSelectedVehicleId(e.target.value)}
              aria-label="Filter by assigned bus"
            >
              <option value="">All my buses</option>
              {vehicles.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label ? `${v.label} (${v.plateNo})` : v.plateNo}
                </option>
              ))}
            </Select>
          )}
          <Button
            variant="secondary"
            leadingIcon={<ArrowRightLeft size={15} />}
            onClick={() => setTransferOpen(true)}
          >
            Transfer Student
          </Button>
          <Button leadingIcon={<UserPlus size={15} />} onClick={() => setAddOpen(true)}>
            Add Student
          </Button>
        </div>
      </div>

      {financeQuery.data && (
        <div className={styles.noticeBanner}>
          <strong>{financeQuery.data.period} finance:</strong>{" "}
          {financeQuery.data.totals.paidCount} paid / {financeQuery.data.totals.unpaidCount} unpaid
          {Object.entries(financeQuery.data.totals.amountsByCurrency).map(([currency, totals]) => (
            <span key={currency}> · {currency} {totals.paidAmount} paid, {totals.balanceDue} due</span>
          ))}
        </div>
      )}
      {financeQuery.isError && <div className={styles.noticeWarning}>Could not load driver finance. Refresh the page and try again.</div>}

      {tab === "roster" ? (
        <DataTable
          columns={rosterColumns}
          data={studentsQuery.data ?? []}
          getRowId={(r) => r.id}
          isLoading={studentsQuery.isLoading}
          emptyState={
            <EmptyState
              icon={<Users size={22} />}
              title="No students on this bus"
              description="Add a new student or transfer an existing student onto your assigned bus."
            />
          }
        />
      ) : (
        <DataTable
          columns={changeColumns}
          data={changesQuery.data ?? []}
          getRowId={(r) => r.id}
          isLoading={changesQuery.isLoading}
          emptyState={
            <EmptyState
              icon={<Users size={22} />}
              title="No submitted changes yet"
              description="Students you add, transfer, or remove appear here with Org Admin approval status."
            />
          }
        />
      )}

      {/* Add Student + Parent Drawer (NO fee fields) */}
      <FormDrawer
        open={addOpen}
        onClose={() => setAddOpen(false)}
        icon={<UserPlus size={20} />}
        iconTint="var(--color-brand-primary-tint)"
        iconColor="var(--color-brand-primary)"
        title="Add Student to Bus"
        subtitle="Enter parent and student details (fees are set by school management only)"
        footer={
          <div className={styles.drawerFooterActions}>
            <Button variant="secondary" onClick={() => setAddOpen(false)}>
              Cancel
            </Button>
            <Button
              loading={enrollMutation.isPending}
              disabled={children.some((c) => !c.fullName.trim()) || (!parentMatch && !parentFullName.trim())}
              onClick={() => enrollMutation.mutate()}
            >
              Save to Bus
            </Button>
          </div>
        }
      >
        <div className={styles.stack}>
          {vehicles.length > 1 && (
            <FormField label="Target Assigned Bus *">
              <Select value={effectiveVehicleId} onChange={(e) => setSelectedVehicleId(e.target.value)}>
                <option value="">Select bus...</option>
                {vehicles.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.label ? `${v.label} (${v.plateNo})` : v.plateNo}
                  </option>
                ))}
              </Select>
            </FormField>
          )}

          <FormField label="Parent Phone Number *" hint="System checks automatically if parent exists">
            <PhoneInput value={parentPhone} onChange={(e) => setParentPhone(e.target.value)} />
          </FormField>

          {lookupQuery.isFetching && <span className={styles.muted}>Checking parent phone...</span>}

          {parentMatch ? (
            <div className={`${styles.noticeBanner} ${otherBusWarning ? styles.noticeWarning : styles.noticeSuccess}`}>
              <strong>Lambarkan waxaa hore u leh waalidka: {parentMatch.fullName}</strong>
              <div>
                Carruurta jira: {parentMatch.children.map((c) => c.fullName).join(", ") || "Midna"}.
              </div>
              {otherBusWarning && (
                <div>
                  <strong>Fiiro gaar ah (Hal Qoys = Hal Bas):</strong> Carruurta hore ee baska kale saaran (
                  {parentMatch.existingVehicleLabels.join(", ")}) si toos ah ayay ugu soo wareegayaan baskaaga.
                </div>
              )}
            </div>
          ) : (
            <div className={styles.stack}>
              <div className={styles.formGrid}>
                <FormField label="Parent Full Name *">
                  <Input value={parentFullName} onChange={(e) => setParentFullName(e.target.value)} />
                </FormField>
                <FormField label="Parent Email">
                  <Input type="email" value={parentEmail} onChange={(e) => setParentEmail(e.target.value)} />
                </FormField>
              </div>
              <div className={styles.formGrid}>
                <FormField label="Alternate Phone">
                  <PhoneInput value={parentAltPhone} onChange={(e) => setParentAltPhone(e.target.value)} />
                </FormField>
                <FormField label="Address">
                  <Input value={parentAddress} onChange={(e) => setParentAddress(e.target.value)} />
                </FormField>
              </div>
              <div className={styles.formGrid}>
                <FormField label="Emergency Contact Name">
                  <Input value={emergencyName} onChange={(e) => setEmergencyName(e.target.value)} />
                </FormField>
                <FormField label="Emergency Contact Phone">
                  <PhoneInput value={emergencyPhone} onChange={(e) => setEmergencyPhone(e.target.value)} />
                </FormField>
              </div>
              <FormField label="Parent Notes">
                <Input value={parentNotes} onChange={(e) => setParentNotes(e.target.value)} />
              </FormField>
            </div>
          )}

          <div className={styles.formGrid}>
            <FormField label="Route (optional)">
              <Select
                value={routeId}
                onChange={(e) => {
                  setRouteId(e.target.value);
                  setPickupStopId("");
                  setDropoffStopId("");
                }}
              >
                <option value="">Select route later...</option>
                {routes.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name}
                  </option>
                ))}
              </Select>
            </FormField>
            {selectedRoute && selectedRoute.stops.length > 0 && (
              <>
                <FormField label="Pickup Stop">
                  <Select value={pickupStopId} onChange={(e) => setPickupStopId(e.target.value)}>
                    <option value="">Optional...</option>
                    {selectedRoute.stops.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.sequenceNo}. {s.name}
                      </option>
                    ))}
                  </Select>
                </FormField>
                <FormField label="Dropoff Stop">
                  <Select value={dropoffStopId} onChange={(e) => setDropoffStopId(e.target.value)}>
                    <option value="">Optional...</option>
                    {selectedRoute.stops.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.sequenceNo}. {s.name}
                      </option>
                    ))}
                  </Select>
                </FormField>
              </>
            )}
          </div>

          <div className={styles.rowBetween}>
            <strong>Student(s) ({children.length})</strong>
            <Button
              size="sm"
              variant="secondary"
              leadingIcon={<Plus size={13} />}
              onClick={() => setChildren((prev) => [...prev, { ...EMPTY_CHILD, isPrimary: false }])}
            >
              Add Another Child
            </Button>
          </div>

          {children.map((child, idx) => (
            <div key={idx} className={styles.childCard}>
              <div className={styles.rowBetween}>
                <strong>Child #{idx + 1}</strong>
                {children.length > 1 && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setChildren((prev) => prev.filter((_, i) => i !== idx))}
                  >
                    Remove
                  </Button>
                )}
              </div>
              <div className={styles.formGrid}>
                <FormField label="Student Full Name *">
                  <Input
                    value={child.fullName}
                    onChange={(e) =>
                      setChildren((prev) =>
                        prev.map((c, i) => (i === idx ? { ...c, fullName: e.target.value } : c)),
                      )
                    }
                  />
                </FormField>
                <FormField label="Date of Birth">
                  <Input
                    type="date"
                    value={child.dateOfBirth}
                    onChange={(e) =>
                      setChildren((prev) =>
                        prev.map((c, i) => (i === idx ? { ...c, dateOfBirth: e.target.value } : c)),
                      )
                    }
                  />
                </FormField>
                <FormField label="Gender">
                  <Select
                    value={child.gender}
                    onChange={(e) =>
                      setChildren((prev) =>
                        prev.map((c, i) =>
                          i === idx ? { ...c, gender: e.target.value as ChildDraft["gender"] } : c,
                        ),
                      )
                    }
                  >
                    <option value="">Not set</option>
                    <option value="male">Male</option>
                    <option value="female">Female</option>
                    <option value="other">Other</option>
                  </Select>
                </FormField>
                <FormField label="External Reference / ID">
                  <Input
                    value={child.externalRef}
                    onChange={(e) =>
                      setChildren((prev) =>
                        prev.map((c, i) => (i === idx ? { ...c, externalRef: e.target.value } : c)),
                      )
                    }
                  />
                </FormField>
                <FormField label="Relationship">
                  <Input
                    placeholder="Mother / Father / Guardian"
                    value={child.relationship}
                    onChange={(e) =>
                      setChildren((prev) =>
                        prev.map((c, i) => (i === idx ? { ...c, relationship: e.target.value } : c)),
                      )
                    }
                  />
                </FormField>
              </div>
              <Toggle
                label="Primary guardian link"
                checked={child.isPrimary}
                onChange={(e) => {
                  const checked = e.target.checked;
                  setChildren((prev) => prev.map((c, i) => (i === idx ? { ...c, isPrimary: checked } : c)));
                }}
              />
              <FormField label="Student Notes">
                <Input
                  value={child.notes}
                  onChange={(e) =>
                    setChildren((prev) => prev.map((c, i) => (i === idx ? { ...c, notes: e.target.value } : c)))
                  }
                />
              </FormField>
            </div>
          ))}

          <FormField label="Note for School Management">
            <Input
              placeholder="e.g. Picked up from Hodan gate today"
              value={enrollNote}
              onChange={(e) => setEnrollNote(e.target.value)}
            />
          </FormField>
        </div>
      </FormDrawer>

      {/* Transfer Student Drawer */}
      <FormDrawer
        open={transferOpen}
        onClose={() => setTransferOpen(false)}
        icon={<ArrowRightLeft size={20} />}
        iconTint="var(--color-brand-primary-tint)"
        iconColor="var(--color-brand-primary)"
        title="Transfer Student to Another Bus"
        subtitle="Choose one student from your bus and select the destination bus"
        footer={
          <div className={styles.drawerFooterActions}>
            <Button variant="secondary" onClick={() => setTransferOpen(false)}>
              Cancel
            </Button>
            <Button
              loading={transferMutation.isPending}
              disabled={!pickedCandidate || !transferTargetBusId}
              onClick={() => transferMutation.mutate()}
            >
              Confirm Transfer
            </Button>
          </div>
        }
      >
        <div className={styles.stack}>
          <FormField label="Destination Bus *">
            <Select value={transferTargetBusId} onChange={(e) => setTransferTargetBusId(e.target.value)}>
              <option value="">Select destination bus...</option>
              {(transferVehiclesQuery.data ?? []).filter((v) => v.id !== effectiveVehicleId).map((v) => (
                <option key={v.id} value={v.id}>{v.label ? `${v.label} (${v.plateNo})` : v.plateNo}</option>
              ))}
            </Select>
          </FormField>
          <FormField label="Search Student Name">
            <Input
              icon={<Search size={14} />}
              placeholder="Type at least 2 characters..."
              value={transferSearch}
              onChange={(e) => setTransferSearch(e.target.value)}
            />
          </FormField>

          {(candidatesQuery.data ?? []).map((cand) => {
            const selected = pickedCandidate?.studentId === cand.studentId;
            return (
              <div
                key={cand.studentId}
                className={styles.passengerRow}
                style={{
                  borderColor: selected ? "var(--color-brand-primary)" : undefined,
                  cursor: "pointer",
                }}
                onClick={() => setPickedCandidate(cand)}
              >
                <div>
                  <strong>{cand.fullName}</strong>
                  <div className={styles.muted}>
                    {cand.currentVehicleLabel ? `Current bus: ${cand.currentVehicleLabel}` : "No bus assigned"}
                    {cand.parentName ? ` · Parent: ${cand.parentName}` : ""}
                  </div>
                </div>
                <Badge variant={selected ? "success" : "neutral"}>{selected ? "Selected" : "Select"}</Badge>
              </div>
            );
          })}

          {pickedCandidate && (
            <>
              <FormField label="Route on Your Bus (optional)">
                <Select
                  value={transferRouteId}
                  onChange={(e) => {
                    setTransferRouteId(e.target.value);
                    setTransferPickupId("");
                    setTransferDropoffId("");
                  }}
                >
                  <option value="">Keep existing route / assign later</option>
                  {routes.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </Select>
              </FormField>
              {selectedTransferRoute && selectedTransferRoute.stops.length > 0 && (
                <div className={styles.formGrid}>
                  <FormField label="Pickup Stop">
                    <Select value={transferPickupId} onChange={(e) => setTransferPickupId(e.target.value)}>
                      <option value="">Optional...</option>
                      {selectedTransferRoute.stops.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.sequenceNo}. {s.name}
                        </option>
                      ))}
                    </Select>
                  </FormField>
                  <FormField label="Dropoff Stop">
                    <Select value={transferDropoffId} onChange={(e) => setTransferDropoffId(e.target.value)}>
                      <option value="">Optional...</option>
                      {selectedTransferRoute.stops.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.sequenceNo}. {s.name}
                        </option>
                      ))}
                    </Select>
                  </FormField>
                </div>
              )}
              <FormField label="Reason / Note">
                <Input value={transferNote} onChange={(e) => setTransferNote(e.target.value)} />
              </FormField>
            </>
          )}
        </div>
      </FormDrawer>

      {/* Assign Student Stop Drawer */}
      <FormDrawer
        open={stopStudent !== null}
        onClose={() => setStopStudent(null)}
        icon={<MapPin size={20} />}
        iconTint="var(--color-brand-primary-tint)"
        iconColor="var(--color-brand-primary)"
        title={`Set Stop · ${stopStudent?.fullName ?? ""}`}
        footer={
          <div className={styles.drawerFooterActions}>
            <Button variant="secondary" onClick={() => setStopStudent(null)}>
              Cancel
            </Button>
            <Button
              loading={stopMutation.isPending}
              disabled={!stopRouteId || Number.isNaN(Number(lat)) || Number.isNaN(Number(lng)) || !lat || !lng}
              onClick={() => stopMutation.mutate()}
            >
              Save Stop
            </Button>
          </div>
        }
      >
        <div className={styles.stack}>
          <FormField label="Route *">
            <Select value={stopRouteId} onChange={(e) => setStopRouteId(e.target.value)}>
              <option value="">Select route...</option>
              {routes.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </Select>
          </FormField>
          <FormField label="Stop Name">
            <Input value={stopName} onChange={(e) => setStopName(e.target.value)} />
          </FormField>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => {
              if (!navigator.geolocation) {
                toast.error("GPS unavailable", "Browser geolocation is not supported.");
                return;
              }
              navigator.geolocation.getCurrentPosition(
                (pos) => {
                  setLat(pos.coords.latitude.toFixed(6));
                  setLng(pos.coords.longitude.toFixed(6));
                },
                (err) => toast.error("GPS error", err.message),
              );
            }}
          >
            Use Current Browser GPS
          </Button>
          <div className={styles.formGrid}>
            <FormField label="Latitude *">
              <Input value={lat} onChange={(e) => setLat(e.target.value)} placeholder="2.046900" />
            </FormField>
            <FormField label="Longitude *">
              <Input value={lng} onChange={(e) => setLng(e.target.value)} placeholder="45.318200" />
            </FormField>
          </div>
        </div>
      </FormDrawer>

      {/* Remove Student Confirm */}
      <ConfirmDialog
        open={removeTarget !== null}
        title={`Remove ${removeTarget?.fullName ?? "student"} from bus?`}
        description="This removes the student from your bus immediately and sends a notice to Org Admin for review."
        tone="danger"
        confirmLabel="Remove from Bus"
        loading={removeMutation.isPending}
        onCancel={() => setRemoveTarget(null)}
        onConfirm={() => removeMutation.mutate()}
      >
        <FormField label="Reason / Note (optional)">
          <Input value={removeNote} onChange={(e) => setRemoveNote(e.target.value)} />
        </FormField>
      </ConfirmDialog>
    </div>
  );
}
