import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Bus, Paperclip, Pencil, Plus, Search, UserRound } from "lucide-react";
import { usePageHeader } from "../../../app/layout/PageHeaderContext";
import { usePaginatedQuery } from "../../../shared/hooks/usePaginatedQuery";
import { useAuthStore } from "../../../shared/stores/authStore";
import { useToast } from "../../../shared/components/Toast/toastStore";
import { ApiError } from "../../../shared/api/types";
import { DataTable, type DataTableColumnMeta } from "../../../shared/components/Table/DataTable";
import { FilterChips, type FilterChipOption } from "../../../shared/components/Table/FilterChips";
import { Pagination } from "../../../shared/components/Table/Pagination";
import { MonoText } from "../../../shared/components/Table/cells";
import { DetailDrawer } from "../../../shared/components/Drawer/DetailDrawer";
import { EmptyState } from "../../../shared/components/EmptyState/EmptyState";
import { Badge } from "../../../shared/components/Badge/Badge";
import { Button } from "../../../shared/components/Button/Button";
import { Input } from "../../../shared/components/Input/Input";
import { Skeleton } from "../../../shared/components/Skeleton/Skeleton";
import { AssignToBusForm } from "../staff/AssignToBusForm";
import { StaffBusesSection } from "../staff/StaffSections";
import { CreateDriverForm } from "./CreateDriverForm";
import { EditDriverForm } from "./EditDriverForm";
import { listStaffDocuments, downloadStaffDocumentAttachment, type StaffDocument } from "../staff/api";
import {
  getDriver,
  listDrivers,
  listOrganizationsForPicker,
  updateDriverStatus,
  type DriverStatus,
  type DriverSummary,
} from "./api";
import { statusLabel, statusTone } from "./labels";
import styles from "./DriversPage.module.css";

const STATUS_FILTERS: FilterChipOption[] = [
  { id: "all", label: "All statuses", tone: "neutral" },
  { id: "active", label: "Active", tone: "success" },
  { id: "inactive", label: "Inactive", tone: "neutral" },
];

const ALL_STATUSES: DriverStatus[] = ["active", "inactive"];

const SEARCH_DEBOUNCE_MS = 300;

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

/**
 * `/platform/drivers` and `/org/drivers` (Phase 10.8's own flagged gap: API Contracts §4.3 lists
 * no `/drivers` resource row at all, unlike `/students`/`/parents` — built anyway on Database
 * Design §6.1/ADR-0001's unambiguous table ownership, the same precedent `student_parents`
 * already established for an identically undocumented sub-resource). One shared page component
 * reused at both routes, mirroring `StudentsPage`/`ParentsPage`'s identical posture.
 *
 * Per the seeded RBAC matrix, only `founder`/`org_admin` hold `transport_ops.drivers.create`/
 * `.update` — `regional_manager`/`support_staff` hold `.list`/`.read` only, and `finance_staff`/
 * `driver`/`parent` hold none at all. `canManage` below is a presentation-layer hint only
 * (`.claude/rules/frontend.md` #2); the backend's own `require_permission` is the real gate.
 *
 * **The list table shows only License No + Status** — `GET /drivers` returns
 * `DriverSummaryResponse` (`id`/`license_no`/`status` only, see `./api.ts`'s `DriverSummary`
 * docstring: `Driver` has no `full_name` column at all, unlike `Student`/`Parent`). Opening the
 * detail drawer issues a second `GET /drivers/{id}` for the organization/linked-user/timestamp
 * fields, shown once that request resolves (a `Skeleton` placeholder covers the gap, never a
 * fabricated value).
 *
 * Not yet scope-filtered server-side (CLAUDE.md's own flagged, system-wide gap), so every viewer
 * who can reach this route currently sees every driver, not just their own organization's.
 */
export function DriversPage() {
  usePageHeader("Drivers", "Drivers registered across the platform");

  const principal = useAuthStore((s) => s.principal);
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();

  const [selectedDriver, setSelectedDriver] = useState<DriverSummary | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [assignBusOpen, setAssignBusOpen] = useState(false);
  const [searchInput, setSearchInput] = useState("");

  const {
    rows,
    total,
    page,
    pageSize,
    sort,
    filters,
    isLoading,
    isError,
    error,
    setPage,
    toggleSort,
    setFilter,
    setSearch,
  } = usePaginatedQuery({
    queryKey: ["drivers", "list"],
    fetcher: listDrivers,
    initialSort: { field: "license_no", direction: "asc" },
  });

  useEffect(() => {
    const handle = setTimeout(() => setSearch(searchInput), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(handle);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchInput]);

  // Full-detail fetch for the drawer — see this component's own docstring for why the list row
  // alone (`DriverSummary`) can't supply organization/linked-user/timestamp fields.
  const detailQuery = useQuery({
    queryKey: ["drivers", "detail", selectedDriver?.id],
    queryFn: () => getDriver(selectedDriver!.id),
    enabled: selectedDriver !== null,
  });

  const driverDocsQuery = useQuery({
    queryKey: ["transport-staff", "documents", selectedDriver?.staffId],
    queryFn: () => listStaffDocuments(selectedDriver!.staffId),
    enabled: Boolean(selectedDriver?.staffId),
  });

  const organizationsLookup = useQuery({
    queryKey: ["organizations", "picker-lookup"],
    queryFn: () => listOrganizationsForPicker(""),
    enabled: principal?.role !== "org_admin",
    staleTime: 60_000,
  });

  const organizationNameById = useMemo(() => {
    const map = new Map<string, string>();
    for (const org of organizationsLookup.data ?? []) {
      map.set(org.id, org.name);
    }
    return map;
  }, [organizationsLookup.data]);

  const statusMutation = useMutation({
    mutationFn: (input: { id: string; status: DriverStatus }) => updateDriverStatus(input.id, input.status),
    onSuccess: (driver) => {
      queryClient.invalidateQueries({ queryKey: ["drivers", "list"] });
      queryClient.invalidateQueries({ queryKey: ["drivers", "detail", driver.id] });
      setSelectedDriver((current) => (current ? { ...current, status: driver.status } : current));
      toast.success("Driver updated", `${driver.licenseNo} is now ${statusLabel(driver.status).toLowerCase()}.`);
    },
    onError: (mutationError) => {
      const message =
        mutationError instanceof ApiError ? mutationError.message : "Could not update the driver.";
      toast.error("Update failed", message);
    },
  });

  function isPendingFor(status: DriverStatus): boolean {
    return (
      statusMutation.isPending &&
      statusMutation.variables?.id === selectedDriver?.id &&
      statusMutation.variables?.status === status
    );
  }

  const columns = useMemo<ColumnDef<DriverSummary, unknown>[]>(
    () => [
      {
        id: "fullName",
        header: "Name",
        meta: { sortField: "full_name" } satisfies DataTableColumnMeta,
        cell: ({ row }) => row.original.fullName ?? "—",
      },
      {
        id: "phone",
        header: "Phone",
        cell: ({ row }) => (row.original.phone ? <MonoText>{row.original.phone}</MonoText> : "—"),
      },
      {
        id: "licenseNo",
        header: "License No",
        meta: { sortField: "license_no" } satisfies DataTableColumnMeta,
        cell: ({ row }) => <MonoText>{row.original.licenseNo}</MonoText>,
      },
      {
        id: "assignedVehicleLabel",
        header: "Bus",
        cell: ({ row }) => row.original.assignedVehicleLabel ?? "Unassigned",
      },
      {
        id: "status",
        header: "Status",
        meta: { sortField: "status" } satisfies DataTableColumnMeta,
        cell: ({ row }) => (
          <Badge variant={statusTone(row.original.status)} dot>
            {statusLabel(row.original.status)}
          </Badge>
        ),
      },
    ],
    [],
  );

  const activeStatusFilter = filters.status ?? "all";

  // Coarse, presentation-only role gating (`.claude/rules/frontend.md` #2) — see this
  // component's own docstring for the exact RBAC citation.
  const canManage = principal?.role === "founder" || principal?.role === "org_admin";

  const detail = detailQuery.data;

  return (
    <div className={styles.page}>
      <div className={styles.toolbar}>
        <FilterChips
          options={STATUS_FILTERS}
          activeId={activeStatusFilter}
          onSelect={(id) => setFilter("status", id === "all" ? null : id)}
        />
        <div className={styles.toolbarActions}>
          <Input
            icon={<Search size={14} />}
            placeholder="Search by name, phone, or license no…"
            value={searchInput}
            onChange={(event) => setSearchInput(event.target.value)}
            aria-label="Search drivers"
          />
          {canManage && (
            <Button leadingIcon={<Plus size={15} />} onClick={() => setCreateOpen(true)}>
              New Driver
            </Button>
          )}
        </div>
      </div>

      {isError ? (
        <EmptyState
          icon={<UserRound size={22} />}
          title="Could not load drivers"
          description={error instanceof ApiError ? error.message : "Something went wrong. Please try again."}
        />
      ) : (
        <>
          <DataTable
            columns={columns}
            data={rows}
            getRowId={(row) => row.id}
            isLoading={isLoading}
            sort={sort}
            onSortChange={toggleSort}
            onRowClick={setSelectedDriver}
            emptyState={
              <EmptyState
                icon={<UserRound size={22} />}
                title="No drivers yet"
                description="Drivers you register will appear here."
                action={
                  canManage ? (
                    <Button variant="secondary" leadingIcon={<Plus size={15} />} onClick={() => setCreateOpen(true)}>
                      New Driver
                    </Button>
                  ) : undefined
                }
              />
            }
          />
          <Pagination page={page} pageSize={pageSize} total={total} onPageChange={setPage} />
        </>
      )}

      <DetailDrawer
        open={selectedDriver !== null}
        onClose={() => setSelectedDriver(null)}
        icon={<UserRound size={22} />}
        iconTint="var(--color-brand-primary-tint)"
        iconColor="var(--color-brand-primary)"
        title={detail?.fullName ?? selectedDriver?.fullName ?? selectedDriver?.licenseNo}
        subtitle={
          detail?.fullName || selectedDriver?.fullName
            ? `Licence ${detail?.licenseNo ?? selectedDriver?.licenseNo}`
            : undefined
        }
        status={
          selectedDriver && (
            <Badge variant={statusTone(selectedDriver.status)} dot>
              {statusLabel(selectedDriver.status)}
            </Badge>
          )
        }
        rows={
          selectedDriver
            ? detailQuery.isLoading
              ? [{ key: "Details", value: <Skeleton height={16} /> }]
              : detailQuery.isError || !detail
                ? [{ key: "Details", value: "Could not load details." }]
                : [
                    { key: "Phone", value: detail.phone ? <MonoText>{detail.phone}</MonoText> : "Not recorded" },
                    ...(detail.email ? [{ key: "Email", value: detail.email }] : []),
                    { key: "Assigned bus", value: detail.assignedVehicleLabel ?? "Unassigned" },
                    ...(detail.userRole
                      ? [
                          {
                            key: "Login role",
                            value:
                              detail.userRole === "driver" ? (
                                <Badge variant="success">Driver</Badge>
                              ) : (
                                <Badge variant="warning">
                                  {detail.userRole} (use Edit driver to create a Driver login)
                                </Badge>
                              ),
                          },
                        ]
                      : []),
                    {
                      key: "Organization",
                      value: organizationNameById.get(detail.organizationId) ?? detail.organizationId,
                    },
                    { key: "Linked user ID", value: <MonoText>{detail.userId}</MonoText> },
                    { key: "Driver ID", value: <MonoText>{detail.id}</MonoText> },
                    { key: "Created", value: formatDate(detail.createdAt) },
                    { key: "Updated", value: formatDate(detail.updatedAt) },
                  ]
            : []
        }
        children={
          selectedDriver?.staffId ? (
            <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-4)", marginTop: "var(--space-4)" }}>
              {detail?.organizationId && (
                <StaffBusesSection
                  staffId={selectedDriver.staffId}
                  organizationId={detail.organizationId}
                  canManage={canManage}
                  onAssign={() => setAssignBusOpen(true)}
                />
              )}
              <div>
                <div style={{ fontSize: "var(--text-sm)", fontWeight: "var(--font-weight-semibold)", color: "var(--color-text-secondary)", marginBottom: "var(--space-2)" }}>
                  Attachments / Identity Documents
                </div>
                {driverDocsQuery.isLoading ? (
                  <Skeleton height={36} />
                ) : driverDocsQuery.isError ? (
                  <div style={{ fontSize: "var(--text-sm)", color: "var(--color-text-muted)" }}>
                    Could not load identity documents.
                  </div>
                ) : (driverDocsQuery.data ?? []).length === 0 ? (
                  <div style={{ fontSize: "var(--text-sm)", color: "var(--color-text-muted)" }}>
                    No identity documents attached.
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-2)" }}>
                    {(driverDocsQuery.data ?? []).map((doc: StaffDocument) => (
                      <div
                        key={doc.id}
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          padding: "8px 12px",
                          background: "var(--color-bg-inset)",
                          borderRadius: "var(--radius-md)",
                          border: "1px solid var(--color-border-default)",
                        }}
                      >
                        <div style={{ display: "flex", flexDirection: "column" }}>
                          <span style={{ fontSize: "var(--text-sm)", fontWeight: "var(--font-weight-medium)" }}>
                            {doc.typeName}
                          </span>
                          <span style={{ fontSize: "var(--text-xs)", color: "var(--color-text-muted)" }}>
                            {doc.fileName ?? (doc.number ? `No. ${doc.number}` : "Document")}
                          </span>
                        </div>
                        {doc.hasAttachment && (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => downloadStaffDocumentAttachment(doc.id, doc.fileName ?? "document")}
                          >
                            <Paperclip size={13} /> View
                          </Button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ) : null
        }
        footer={
          selectedDriver &&
          (canManage || principal?.role === "regional_manager" || principal?.role === "support_staff") && (
            <div className={styles.drawerActions}>
              {canManage && (
                <Button
                  variant="secondary"
                  leadingIcon={<Pencil size={14} />}
                  disabled={!detail}
                  onClick={() => setEditOpen(true)}
                >
                  Edit driver
                </Button>
              )}
              {canManage && (
                <Button
                  variant="secondary"
                  leadingIcon={<Bus size={14} />}
                  disabled={!detail}
                  onClick={() => setAssignBusOpen(true)}
                >
                  Assign to bus
                </Button>
              )}
              <Button
                variant="secondary"
                onClick={() => {
                  const staffPath = principal?.role === "org_admin" ? "/org/staff" : "/platform/staff";
                  navigate(`${staffPath}?staff=${selectedDriver.staffId}`);
                }}
              >
                Open staff profile
              </Button>
              {canManage && ALL_STATUSES.filter((status) => status !== selectedDriver.status).map((status) => (
                <Button
                  key={status}
                  variant={status === "inactive" ? "danger" : "secondary"}
                  loading={isPendingFor(status)}
                  disabled={statusMutation.isPending}
                  onClick={() => statusMutation.mutate({ id: selectedDriver.id, status })}
                >
                  {status === "active" ? "Activate" : "Deactivate"}
                </Button>
              ))}
            </div>
          )
        }
      />

      <CreateDriverForm open={createOpen} onClose={() => setCreateOpen(false)} />
      <EditDriverForm
        open={editOpen}
        onClose={() => setEditOpen(false)}
        driver={detail ?? null}
        fallbackSummary={selectedDriver}
        onUpdated={(updated) => {
          setSelectedDriver((current) =>
            current
              ? {
                  ...current,
                  licenseNo: updated.licenseNo,
                  fullName: updated.fullName ?? current.fullName,
                  phone: updated.phone ?? current.phone,
                  email: updated.email ?? current.email,
                  userRole: updated.userRole ?? current.userRole,
                }
              : current,
          );
        }}
      />
      <AssignToBusForm
        open={assignBusOpen}
        onClose={() => setAssignBusOpen(false)}
        staffId={selectedDriver?.staffId}
        staffName={detail?.fullName ?? selectedDriver?.fullName ?? selectedDriver?.licenseNo}
        organizationId={detail?.organizationId ?? principal?.organizationId ?? null}
      />
    </div>
  );
}
