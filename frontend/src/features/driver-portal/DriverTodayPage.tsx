import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Bus, CalendarClock, Play, Plus, Square, Users } from "lucide-react";
import { usePageHeader } from "../../app/layout/PageHeaderContext";
import { Badge } from "../../shared/components/Badge/Badge";
import { Button } from "../../shared/components/Button/Button";
import { Card, CardBody, CardFooter, CardHeader } from "../../shared/components/Card/Card";
import { EmptyState } from "../../shared/components/EmptyState/EmptyState";
import { FormDrawer } from "../../shared/components/Drawer/FormDrawer";
import { FormField } from "../../shared/components/FormField/FormField";
import { PageSection } from "../../shared/components/PageSection/PageSection";
import { Select } from "../../shared/components/Select/Select";
import { Skeleton } from "../../shared/components/Skeleton/Skeleton";
import { StatCard } from "../../shared/components/StatCard/StatCard";
import { useToast } from "../../shared/components/Toast/toastStore";
import { ApiError } from "../../shared/api/types";
import {
  createMyTrip,
  endTrip,
  listDriverRoutes,
  listDriverStudents,
  listDriverVehicles,
  listMyDriverRosterChanges,
  listMyTrips,
  startTrip,
  type MyTrip,
} from "./api";
import styles from "./driverPortal.module.css";

function todayIso(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function tripStatusTone(status: string): "neutral" | "success" | "warning" | "info" | "danger" {
  switch (status) {
    case "in_progress":
      return "success";
    case "completed":
      return "info";
    case "interrupted":
      return "warning";
    case "cancelled":
      return "danger";
    default:
      return "neutral";
  }
}

export function DriverTodayPage() {
  usePageHeader("Today", "Your assigned bus, today's trips, and active riders");
  const toast = useToast();
  const queryClient = useQueryClient();
  const today = useMemo(() => todayIso(), []);

  const [createOpen, setCreateOpen] = useState(false);
  const [routeId, setRouteId] = useState("");
  const [tripType, setTripType] = useState<"morning" | "afternoon">("morning");
  const [vehicleId, setVehicleId] = useState("");

  const tripsQuery = useQuery({
    queryKey: ["driver", "trips", today],
    queryFn: () => listMyTrips(today, today),
  });
  const vehiclesQuery = useQuery({
    queryKey: ["driver", "vehicles"],
    queryFn: listDriverVehicles,
  });
  const vehicles = vehiclesQuery.data ?? [];
  const effectiveVehicleId = vehicleId || (vehicles.length === 1 ? vehicles[0].id : undefined);
  const studentsQuery = useQuery({
    queryKey: ["driver", "students"],
    queryFn: () => listDriverStudents(),
  });
  const changesQuery = useQuery({
    queryKey: ["driver", "roster-changes"],
    queryFn: listMyDriverRosterChanges,
  });
  const routesQuery = useQuery({
    queryKey: ["driver", "routes", effectiveVehicleId],
    queryFn: () => listDriverRoutes({ vehicleId: effectiveVehicleId }),
    enabled: createOpen,
  });

  const startMutation = useMutation({
    mutationFn: (tripId: string) => startTrip(tripId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["driver", "trips"] });
      toast.success("Trip started", "Parents and school admin have been notified.");
    },
    onError: (err) => {
      toast.error("Could not start trip", err instanceof ApiError ? err.message : "Failed.");
    },
  });

  const endMutation = useMutation({
    mutationFn: (tripId: string) => endTrip(tripId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["driver", "trips"] });
      toast.success("Trip completed", "The trip has been marked completed.");
    },
    onError: (err) => {
      toast.error("Could not end trip", err instanceof ApiError ? err.message : "Failed.");
    },
  });

  const createTripMutation = useMutation({
    mutationFn: () =>
      createMyTrip({
        routeId,
        tripType,
        scheduledDate: today,
        vehicleId: vehicleId || undefined,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["driver", "trips"] });
      toast.success("Trip created", "Your trip is ready to start.");
      setCreateOpen(false);
    },
    onError: (err) => {
      toast.error("Could not create trip", err instanceof ApiError ? err.message : "Failed.");
    },
  });

  const trips = tripsQuery.data ?? [];
  const students = studentsQuery.data ?? [];
  const driverRoutes = routesQuery.data ?? [];
  const recordedChanges = (changesQuery.data ?? []).length;
  const portalError =
    (tripsQuery.isError ? tripsQuery.error : null) ??
    (vehiclesQuery.isError ? vehiclesQuery.error : null) ??
    (studentsQuery.isError ? studentsQuery.error : null);

  function renderTripCard(trip: MyTrip) {
    const canStart = trip.status === "scheduled";
    const canEnd = trip.status === "in_progress" || trip.status === "interrupted";
    return (
      <Card key={trip.id}>
        <CardHeader
          title={trip.routeName ?? "Assigned Route"}
          subtitle={`${trip.tripType === "morning" ? "Morning" : "Afternoon"} · ${
            trip.vehicle ? `${trip.vehicle.label ?? trip.vehicle.plateNo} (${trip.vehicle.plateNo})` : "Bus"
          }`}
          action={
            <Badge variant={tripStatusTone(trip.status)} dot>
              {trip.status.replace("_", " ")}
            </Badge>
          }
        />
        <CardBody>
          <div className={styles.tripMeta}>
            <span>Date: {trip.scheduledDate}</span>
            {trip.plannedDeparture && <span>Planned departure: {trip.plannedDeparture}</span>}
            {trip.isCover && <Badge variant="warning">Cover trip</Badge>}
          </div>
        </CardBody>
        <CardFooter>
          <div className={styles.rowBetween} style={{ width: "100%" }}>
            <Link to="/driver/trips">
              <Button size="sm" variant="secondary">
                Attendance & Details
              </Button>
            </Link>
            <div className={styles.toolbarGroup}>
              {canStart && (
                <Button
                  size="sm"
                  leadingIcon={<Play size={14} />}
                  loading={startMutation.isPending && startMutation.variables === trip.id}
                  onClick={() => startMutation.mutate(trip.id)}
                >
                  Start Trip
                </Button>
              )}
              {canEnd && (
                <Button
                  size="sm"
                  variant="danger"
                  leadingIcon={<Square size={14} />}
                  loading={endMutation.isPending && endMutation.variables === trip.id}
                  onClick={() => endMutation.mutate(trip.id)}
                >
                  End Trip
                </Button>
              )}
            </div>
          </div>
        </CardFooter>
      </Card>
    );
  }

  return (
    <div className={styles.page}>
      <div className={styles.statsGrid}>
        <StatCard
          label="My Assigned Bus(es)"
          value={vehicles.length > 0 ? vehicles.map((v) => v.label ?? v.plateNo).join(", ") : "None"}
          icon={<Bus size={18} />}
        />
        <StatCard label="Today's Trips" value={String(trips.length)} icon={<CalendarClock size={18} />} />
        <StatCard label="Active Bus Students" value={String(students.length)} icon={<Users size={18} />} />
        <StatCard label="Roster Changes Recorded" value={String(recordedChanges)} icon={<Users size={18} />} />
      </div>

      <div className={styles.toolbar}>
        <div className={styles.toolbarGroup}>
          <Link to="/driver/students">
            <Button variant="secondary" leadingIcon={<Users size={15} />}>
              Manage Bus Students
            </Button>
          </Link>
        </div>
        <Button leadingIcon={<Plus size={15} />} onClick={() => setCreateOpen(true)}>
          Start / New Trip
        </Button>
      </div>

      <PageSection title="Today's Trips">
        {portalError ? (
          <EmptyState
            icon={<CalendarClock size={22} />}
            title="Could not load driver data"
            description={
              portalError instanceof ApiError
                ? portalError.message
                : "Please check your connection or contact your school administrator."
            }
          />
        ) : tripsQuery.isLoading ? (
          <Skeleton height={120} />
        ) : trips.length === 0 ? (
          <EmptyState
            icon={<CalendarClock size={22} />}
            title="No trips scheduled today"
            description="Create a morning or afternoon trip for your bus to track stops and student attendance."
            action={
              <Button variant="secondary" leadingIcon={<Plus size={15} />} onClick={() => setCreateOpen(true)}>
                Create Trip
              </Button>
            }
          />
        ) : (
          <div className={styles.cardGrid}>{trips.map(renderTripCard)}</div>
        )}
      </PageSection>

      <FormDrawer
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        icon={<CalendarClock size={20} />}
        iconTint="var(--color-brand-primary-tint)"
        iconColor="var(--color-brand-primary)"
        title="Create Trip"
        subtitle="Start a trip on your assigned bus"
        footer={
          <div className={styles.drawerFooterActions}>
            <Button variant="secondary" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              loading={createTripMutation.isPending}
              disabled={!routeId}
              onClick={() => createTripMutation.mutate()}
            >
              Create Trip
            </Button>
          </div>
        }
      >
        <div className={styles.stack}>
          <FormField label="Route *">
            <Select value={routeId} onChange={(e) => setRouteId(e.target.value)}>
              <option value="">Select route...</option>
              {routesQuery.isLoading && <option value="" disabled>Loading assigned routes...</option>}
              {!routesQuery.isLoading && driverRoutes.length === 0 && (
                <option value="" disabled>No routes assigned to this bus for this trip.</option>
              )}
              {driverRoutes.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name} ({r.stopCount} stops)
                </option>
              ))}
            </Select>
          </FormField>
          <FormField label="Trip Type *">
            <Select
              value={tripType}
              onChange={(e) => {
                setTripType(e.target.value as "morning" | "afternoon");
              }}
            >
              <option value="morning">Morning</option>
              <option value="afternoon">Afternoon</option>
            </Select>
          </FormField>
          {vehicles.length > 1 && (
            <FormField label="Bus *">
              <Select
                value={vehicleId}
                onChange={(e) => {
                  setVehicleId(e.target.value);
                  setRouteId("");
                }}
              >
                <option value="">Select bus...</option>
                {vehicles.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.label ? `${v.label} (${v.plateNo})` : v.plateNo}
                  </option>
                ))}
              </Select>
            </FormField>
          )}
        </div>
      </FormDrawer>
    </div>
  );
}
