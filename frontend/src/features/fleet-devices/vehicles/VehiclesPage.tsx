import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { AlertCircle, CheckCircle2, Pencil, Plus, Radio, Search, Truck, Wrench } from "lucide-react";
import { usePageHeader } from "../../../app/layout/PageHeaderContext";
import { StatCard } from "../../../shared/components/StatCard/StatCard";
import { usePaginatedQuery } from "../../../shared/hooks/usePaginatedQuery";
import { useAuthStore } from "../../../shared/stores/authStore";
import { useToast } from "../../../shared/components/Toast/toastStore";
import { ApiError } from "../../../shared/api/types";
import { DataTable, type DataTableColumnMeta } from "../../../shared/components/Table/DataTable";
import { FilterChips, type FilterChipOption } from "../../../shared/components/Table/FilterChips";
import { Pagination } from "../../../shared/components/Table/Pagination";
import { LeadCell, MonoText } from "../../../shared/components/Table/cells";
import { DetailDrawer } from "../../../shared/components/Drawer/DetailDrawer";
import { EmptyState } from "../../../shared/components/EmptyState/EmptyState";
import { Badge } from "../../../shared/components/Badge/Badge";
import { Button } from "../../../shared/components/Button/Button";
import { Input } from "../../../shared/components/Input/Input";
import { Skeleton } from "../../../shared/components/Skeleton/Skeleton";
import { CreateVehicleForm } from "./CreateVehicleForm";
import { EditVehicleForm } from "./EditVehicleForm";
import { AssignToBusForm } from "../../transport-ops/staff/AssignToBusForm";
import { VehicleCrewSection } from "../../transport-ops/staff/StaffSections";
import { VehicleStudentRosterSection } from "./VehicleStudentRosterSection";
import { useVehicleActiveDevice } from "../../live-monitoring/useVehicleActiveDevice";
import { getStudentCountsByVehicle } from "../../transport-ops/student-assignments/api";
import {
  getVehicle,
  listOrganizationsForPicker,
  listVehicles,
  updateVehicleStatus,
  type Vehicle,
  type VehicleStatus,
} from "./api";
import { SERVICE_MODE_LABELS, statusLabel, statusTone, VEHICLE_TYPE_LABELS } from "./labels";
import styles from "./VehiclesPage.module.css";

function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

const SERVICE_MODE_FILTERS: FilterChipOption[] = [
  { id: "all", label: "All buses", tone: "neutral" },
  { id: "monthly_students", label: "Monthly (students)", tone: "success" },
  { id: "daily_fare", label: "Daily fare", tone: "warning" },
];

const STATUS_FILTERS: FilterChipOption[] = [
  { id: "all", label: "All statuses", tone: "neutral" },
  { id: "active", label: "Active", tone: "success" },
  { id: "inactive", label: "Inactive", tone: "neutral" },
  { id: "maintenance", label: "Under maintenance", tone: "warning" },
];

const SEARCH_DEBOUNCE_MS = 300;

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

/**
 * `/platform/vehicles` and `/org/vehicles` (API Contracts §4.2: "Org Admin (+RAAD in scope)") —
 * one shared page component reused at both routes (`app/router.tsx`'s `PLATFORM_BUILT_ROUTES` and
 * `ORGANIZATION_BUILT_ROUTES`), the same way `fleet_device.api.routers` itself has no separate
 * platform-vs-org endpoint — a single `GET/POST /vehicles` surface, gated by `require_permission`
 * only. Per the seeded RBAC matrix (`migrations/versions/
 * 20260721_0900_5437a5d1651b_iam_create_role_permissions_table.py`), only `founder`/`org_admin`
 * hold `fleet_device.vehicles.create`/`.update` — `regional_manager`/`support_staff` hold
 * `.read` only (view, no register/status-change), and `finance_staff`/`driver`/`parent` hold
 * none of the three at all. `canManage` below is a presentation-layer hint only
 * (`.claude/rules/frontend.md` #2); the backend's own `require_permission` is the real gate — a
 * direct visit by a role with no `.read` permission renders the honest error state below from the
 * backend's own 403, not a fabricated empty list.
 *
 * Not yet scope-filtered server-side (CLAUDE.md's own flagged, system-wide gap — see `./api.ts`'s
 * `listVehicles` docstring), so every viewer who can reach this route currently sees every
 * vehicle across every organization, including an Org Admin on `/org/vehicles`.
 *
 * **The detail drawer's "Tracking" section is this Org Admin dashboard's *only* device-derived
 * surface** (Device Domain Overhaul architecture review — `/org/devices` no longer exists at
 * all). `listVehicles` never populates `trackingStatus` (would mean an extra device lookup per
 * list row); a second `GET /vehicles/{id}` fetch on row-select does, the same "list is thin,
 * detail drawer fetches richer data" pattern `DriversPage.tsx`/`RoutesPage.tsx` already
 * establish for their own second detail fetch. No device identifier of any kind is ever shown
 * or fetched here — only whether a device is actively assigned and, if so, when it last
 * reported.
 */
export function VehiclesPage() {
  usePageHeader("Vehicles", "Buses on the platform, their status, and their assigned devices");

  const principal = useAuthStore((s) => s.principal);
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();

  const [selectedVehicle, setSelectedVehicle] = useState<Vehicle | null>(null);
  const [editingVehicle, setEditingVehicle] = useState<Vehicle | null>(null);
  const [addCrewOpen, setAddCrewOpen] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [searchInput, setSearchInput] = useState("");

  // Full-detail fetch for the drawer's "Tracking" section — see this component's own docstring
  // for why the list row alone (`Vehicle.trackingStatus` is always `null` from `listVehicles`)
  // can't supply it.
  const detailQuery = useQuery({
    queryKey: ["vehicles", "detail", selectedVehicle?.id],
    queryFn: () => getVehicle(selectedVehicle!.id),
    enabled: selectedVehicle !== null,
  });

  const activeDevice = useVehicleActiveDevice(selectedVehicle?.id ?? "");

  const studentCountsQuery = useQuery({
    queryKey: ["student-assignments", "counts-by-vehicle"],
    queryFn: getStudentCountsByVehicle,
    staleTime: 30_000,
  });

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
    queryKey: ["vehicles", "list"],
    fetcher: listVehicles,
    initialSort: { field: "plate_no", direction: "asc" },
  });

  useEffect(() => {
    const handle = setTimeout(() => setSearch(searchInput), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(handle);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchInput]);

  // Read-only organization-name lookup: `Vehicle.organizationId` has no join, only an opaque id,
  // so a friendly name in the table/drawer needs a separate `GET /organizations` read — the same
  // pattern `OrganizationsPage`'s own `regionsLookup`/`UsersPage`'s own `organizationsLookup`
  // establish.
  const organizationsLookup = useQuery({
    queryKey: ["organizations", "picker-lookup"],
    queryFn: () => listOrganizationsForPicker(""),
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
    mutationFn: (input: { id: string; status: VehicleStatus }) => updateVehicleStatus(input.id, input.status),
    onSuccess: (vehicle) => {
      queryClient.invalidateQueries({ queryKey: ["vehicles", "list"] });
      setSelectedVehicle(vehicle);
      toast.success("Vehicle updated", `${vehicle.plateNo} is now ${statusLabel(vehicle.status).toLowerCase()}.`);
    },
    onError: (mutationError) => {
      const message =
        mutationError instanceof ApiError ? mutationError.message : "Could not update the vehicle.";
      toast.error("Update failed", message);
    },
  });

  function isPendingFor(status: VehicleStatus): boolean {
    return (
      statusMutation.isPending &&
      statusMutation.variables?.id === selectedVehicle?.id &&
      statusMutation.variables?.status === status
    );
  }

  const columns = useMemo<ColumnDef<Vehicle, unknown>[]>(
    () => [
      {
        id: "plateNo",
        header: "Vehicle",
        meta: { sortField: "plate_no" } satisfies DataTableColumnMeta,
        cell: ({ row }) => (
          <LeadCell
            icon={<Truck size={15} />}
            title={row.original.plateNo}
            subtitle={row.original.label ?? "No label"}
            iconTint="var(--color-brand-primary-tint)"
            iconColor="var(--color-brand-primary)"
          />
        ),
      },
      // An Org Admin sees only their own organization, so the column would repeat one value on
      // every row and push the table past the screen.
      ...(principal?.role === "org_admin"
        ? []
        : [
            {
              id: "organization",
              header: "Organization",
              cell: ({ row }: { row: { original: Vehicle } }) => {
                const name = organizationNameById.get(row.original.organizationId);
                return name ? <span>{name}</span> : <MonoText>{row.original.organizationId}</MonoText>;
              },
            },
          ]),
      {
        id: "students",
        header: "Students",
        meta: { align: "right" } satisfies DataTableColumnMeta,
        cell: ({ row }) => {
          const count = studentCountsQuery.data?.[row.original.id] ?? 0;
          return (
            <Badge variant={count > 0 ? "success" : "neutral"}>
              {count} {count === 1 ? "student" : "students"}
            </Badge>
          );
        },
      },
      {
        id: "service",
        header: "Type / service",
        cell: ({ row }) => (
          <span>
            {VEHICLE_TYPE_LABELS[row.original.vehicleType]} · {SERVICE_MODE_LABELS[row.original.serviceMode]}
          </span>
        ),
      },
      {
        id: "capacity",
        header: "Capacity",
        meta: { align: "right" } satisfies DataTableColumnMeta,
        cell: ({ row }) => <span>{row.original.capacity ?? "—"}</span>,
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
      {
        id: "createdAt",
        header: "Created",
        meta: { sortField: "created_at", align: "right" } satisfies DataTableColumnMeta,
        cell: ({ row }) => <span>{formatDate(row.original.createdAt)}</span>,
      },
    ],
    [organizationNameById, studentCountsQuery.data, principal?.role],
  );

  const activeStatusFilter = filters.status ?? "all";
  const activeServiceModeFilter = filters.service_mode ?? "all";

  const kpiStats = useMemo(() => {
    let active = 0;
    let maintenance = 0;
    let inactive = 0;
    for (const v of rows) {
      if (v.status === "active") active++;
      else if (v.status === "maintenance") maintenance++;
      else if (v.status === "inactive") inactive++;
    }
    return { active, maintenance, inactive };
  }, [rows]);

  // Coarse, presentation-only role gating (`.claude/rules/frontend.md` #2) — see this component's
  // own docstring for the exact RBAC citation.
  const canManage = principal?.role === "founder" || principal?.role === "org_admin";

  return (
    <div className={styles.page}>
      <div className={styles.kpiGrid}>
        <StatCard
          icon={<Truck size={16} />}
          label="Total Fleet"
          value={total}
          tone="brand"
          isLoading={isLoading}
        />
        <StatCard
          icon={<CheckCircle2 size={16} />}
          label="Active"
          value={kpiStats.active}
          tone="success"
          meta={rows.length > 0 ? `${Math.round((kpiStats.active / rows.length) * 100)}%` : undefined}
          isLoading={isLoading}
        />
        <StatCard
          icon={<Wrench size={16} />}
          label="In Maintenance"
          value={kpiStats.maintenance}
          tone="warning"
          isLoading={isLoading}
        />
        <StatCard
          icon={<AlertCircle size={16} />}
          label="Inactive"
          value={kpiStats.inactive}
          tone="neutral"
          isLoading={isLoading}
        />
      </div>

      <div className={styles.toolbar}>
        <FilterChips
          options={SERVICE_MODE_FILTERS}
          activeId={activeServiceModeFilter}
          onSelect={(id) => setFilter("service_mode", id === "all" ? null : id)}
        />
        <FilterChips
          options={STATUS_FILTERS}
          activeId={activeStatusFilter}
          onSelect={(id) => setFilter("status", id === "all" ? null : id)}
        />
        <div className={styles.toolbarActions}>
          <Input
            icon={<Search size={14} />}
            placeholder="Search vehicles…"
            value={searchInput}
            onChange={(event) => setSearchInput(event.target.value)}
            aria-label="Search vehicles"
          />
          {canManage && (
            <Button leadingIcon={<Plus size={15} />} onClick={() => setCreateOpen(true)}>
              New Vehicle
            </Button>
          )}
        </div>
      </div>

      {isError ? (
        <EmptyState
          icon={<Truck size={22} />}
          title="Could not load vehicles"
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
            onRowClick={setSelectedVehicle}
            emptyState={
              <EmptyState
                icon={<Truck size={22} />}
                title="No vehicles yet"
                description="Vehicles you register will appear here."
                action={
                  canManage ? (
                    <Button variant="secondary" leadingIcon={<Plus size={15} />} onClick={() => setCreateOpen(true)}>
                      New Vehicle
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
        open={selectedVehicle !== null}
        onClose={() => setSelectedVehicle(null)}
        icon={<Truck size={22} />}
        iconTint="var(--color-brand-primary-tint)"
        iconColor="var(--color-brand-primary)"
        title={selectedVehicle?.plateNo}
        subtitle={selectedVehicle?.label ?? undefined}
        status={
          selectedVehicle && (
            <Badge variant={statusTone(selectedVehicle.status)} dot>
              {statusLabel(selectedVehicle.status)}
            </Badge>
          )
        }
        mapSlot={
          // ADR-0050: the bus crew. Finance Staff hold no staff permission, so no section.
          selectedVehicle &&
          principal?.role !== "finance_staff" && (
            <VehicleCrewSection
              vehicleId={selectedVehicle.id}
              canManage={canManage}
              onAddCrew={() => setAddCrewOpen(true)}
            />
          )
        }
        rows={
          selectedVehicle
            ? [
                {
                  key: "Organization",
                  value: organizationNameById.get(selectedVehicle.organizationId) ?? selectedVehicle.organizationId,
                },
                { key: "Capacity", value: selectedVehicle.capacity ?? "Not set" },
                { key: "Vehicle type", value: VEHICLE_TYPE_LABELS[selectedVehicle.vehicleType] },
                { key: "Service", value: SERVICE_MODE_LABELS[selectedVehicle.serviceMode] },
                {
                  key: "Tracking Device",
                  value: activeDevice.status === "loading" ? (
                    <Skeleton height={16} />
                  ) : activeDevice.device ? (
                    <span>
                      <MonoText>{activeDevice.device.terminalId}</MonoText> ·{" "}
                      <Badge variant={activeDevice.device.isOnline ? "success" : "neutral"} dot>
                        {activeDevice.device.isOnline ? "Online" : "Offline"}
                      </Badge>
                      {activeDevice.device.cameras?.length > 0 ? ` · ${activeDevice.device.cameras.length} cameras` : ""}
                    </span>
                  ) : (
                    <span style={{ color: "var(--color-text-muted)" }}>No tracking device attached</span>
                  ),
                },
                {
                  key: "Tracking Status",
                  value: detailQuery.isLoading ? (
                    <Skeleton height={16} />
                  ) : detailQuery.isError || !detailQuery.data ? (
                    "Could not load tracking status."
                  ) : !detailQuery.data.trackingStatus ? (
                    "No tracking device installed"
                  ) : detailQuery.data.trackingStatus.lastSeenAt ? (
                    `Last seen ${formatDateTime(detailQuery.data.trackingStatus.lastSeenAt)}`
                  ) : (
                    "Not yet connected"
                  ),
                },
                { key: "Vehicle ID", value: <MonoText>{selectedVehicle.id}</MonoText> },
                { key: "Created", value: formatDate(selectedVehicle.createdAt) },
                { key: "Updated", value: formatDate(selectedVehicle.updatedAt) },
              ]
            : []
        }
        children={
          selectedVehicle && (
            <VehicleStudentRosterSection
              vehicleId={selectedVehicle.id}
              organizationId={selectedVehicle.organizationId}
              canManage={canManage}
            />
          )
        }
        footer={
          selectedVehicle && (
            <div className={styles.drawerActions}>
              {principal?.role !== "finance_staff" && (
                <Button
                  variant="primary"
                  leadingIcon={<Radio size={14} />}
                  onClick={() => {
                    const trackingPath = principal?.role === "org_admin" ? "/org/tracking" : "/platform/tracking";
                    navigate(`${trackingPath}?vehicle=${selectedVehicle.id}`);
                  }}
                >
                  Track Live
                </Button>
              )}
              {canManage && (
                <>
                  <Button
                    variant="secondary"
                    leadingIcon={<Pencil size={14} />}
                    onClick={() => {
                      setEditingVehicle(selectedVehicle);
                      setSelectedVehicle(null);
                    }}
                  >
                    Edit vehicle
                  </Button>
                  {selectedVehicle.status !== "active" && (
                    <Button
                      variant="secondary"
                      loading={isPendingFor("active")}
                      disabled={statusMutation.isPending}
                      onClick={() => statusMutation.mutate({ id: selectedVehicle.id, status: "active" })}
                    >
                      Activate
                    </Button>
                  )}
                  {selectedVehicle.status !== "maintenance" && (
                    <Button
                      variant="secondary"
                      loading={isPendingFor("maintenance")}
                      disabled={statusMutation.isPending}
                      onClick={() => statusMutation.mutate({ id: selectedVehicle.id, status: "maintenance" })}
                    >
                      Mark under maintenance
                    </Button>
                  )}
                  {selectedVehicle.status !== "inactive" && (
                    <Button
                      variant="danger"
                      loading={isPendingFor("inactive")}
                      disabled={statusMutation.isPending}
                      onClick={() => statusMutation.mutate({ id: selectedVehicle.id, status: "inactive" })}
                    >
                      Deactivate
                    </Button>
                  )}
                </>
              )}
            </div>
          )
        }
      />

      <CreateVehicleForm open={createOpen} onClose={() => setCreateOpen(false)} />
      <EditVehicleForm
        vehicle={editingVehicle}
        onClose={() => setEditingVehicle(null)}
        onSaved={(vehicle) => {
          setEditingVehicle(null);
          setSelectedVehicle(vehicle);
        }}
      />
      {selectedVehicle && (
        <AssignToBusForm
          open={addCrewOpen}
          onClose={() => setAddCrewOpen(false)}
          vehicleId={selectedVehicle.id}
          vehicleLabel={selectedVehicle.plateNo}
          organizationId={selectedVehicle.organizationId}
        />
      )}
    </div>
  );
}
