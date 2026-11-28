import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { CalendarClock, CheckCircle2, Play, Square, UserCheck, UserX } from "lucide-react";
import { usePageHeader } from "../../app/layout/PageHeaderContext";
import { Badge } from "../../shared/components/Badge/Badge";
import { Button } from "../../shared/components/Button/Button";
import { DataTable } from "../../shared/components/Table/DataTable";
import { DetailDrawer } from "../../shared/components/Drawer/DetailDrawer";
import { EmptyState } from "../../shared/components/EmptyState/EmptyState";
import { Skeleton } from "../../shared/components/Skeleton/Skeleton";
import { useToast } from "../../shared/components/Toast/toastStore";
import { ApiError } from "../../shared/api/types";
import {
  endTrip,
  getMyTripDetail,
  getTripAttendance,
  listMyTrips,
  recordTripAttendance,
  startTrip,
  type MyTrip,
} from "./api";
import { tripStatusTone } from "./DriverTodayPage";
import styles from "./driverPortal.module.css";

export function DriverTripsPage() {
  usePageHeader("Trips", "View your trips, stops, crew, and record student attendance");
  const toast = useToast();
  const queryClient = useQueryClient();
  const [selectedTrip, setSelectedTrip] = useState<MyTrip | null>(null);

  const tripsQuery = useQuery({
    queryKey: ["driver", "trips", "all"],
    queryFn: () => listMyTrips(),
  });

  const detailQuery = useQuery({
    queryKey: ["driver", "trip-detail", selectedTrip?.id],
    queryFn: () => getMyTripDetail(selectedTrip!.id),
    enabled: selectedTrip !== null,
  });

  const attendanceQuery = useQuery({
    queryKey: ["driver", "trip-attendance", selectedTrip?.id],
    queryFn: () => getTripAttendance(selectedTrip!.id),
    enabled: selectedTrip !== null,
  });

  const startMutation = useMutation({
    mutationFn: (tripId: string) => startTrip(tripId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["driver", "trips"] });
      queryClient.invalidateQueries({ queryKey: ["driver", "trip-detail", selectedTrip?.id] });
      toast.success("Trip started", "The trip is now in progress.");
    },
    onError: (err) => toast.error("Failed", err instanceof ApiError ? err.message : "Could not start trip."),
  });

  const endMutation = useMutation({
    mutationFn: (tripId: string) => endTrip(tripId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["driver", "trips"] });
      queryClient.invalidateQueries({ queryKey: ["driver", "trip-detail", selectedTrip?.id] });
      toast.success("Trip ended", "The trip has been completed.");
    },
    onError: (err) => toast.error("Failed", err instanceof ApiError ? err.message : "Could not end trip."),
  });

  const attendanceMutation = useMutation({
    mutationFn: (input: { studentId: string; status: "present" | "absent" | "boarded" }) =>
      recordTripAttendance(selectedTrip!.id, input),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["driver", "trip-attendance", selectedTrip?.id] });
      toast.success("Attendance saved", "Student attendance updated.");
    },
    onError: (err) => toast.error("Failed", err instanceof ApiError ? err.message : "Could not save attendance."),
  });

  const columns = useMemo<ColumnDef<MyTrip, unknown>[]>(
    () => [
      {
        id: "route",
        header: "Route",
        cell: ({ row }) => (
          <div>
            <strong>{row.original.routeName ?? "Route"}</strong>
            <div className={styles.muted}>
              {row.original.scheduledDate} · {row.original.tripType}
            </div>
          </div>
        ),
      },
      {
        id: "vehicle",
        header: "Bus",
        cell: ({ row }) =>
          row.original.vehicle
            ? `${row.original.vehicle.label ?? row.original.vehicle.plateNo} (${row.original.vehicle.plateNo})`
            : "—",
      },
      {
        id: "status",
        header: "Status",
        cell: ({ row }) => (
          <Badge variant={tripStatusTone(row.original.status)} dot>
            {row.original.status.replace("_", " ")}
          </Badge>
        ),
      },
    ],
    [],
  );

  const attendanceByStudent = useMemo(() => {
    const map = new Map<string, string>();
    for (const rec of attendanceQuery.data ?? []) {
      map.set(rec.studentId, rec.status);
    }
    return map;
  }, [attendanceQuery.data]);

  const detail = detailQuery.data;
  const activeTrip = detail?.trip ?? selectedTrip;

  return (
    <div className={styles.page}>
      <DataTable
        columns={columns}
        data={tripsQuery.data ?? []}
        getRowId={(row) => row.id}
        isLoading={tripsQuery.isLoading}
        onRowClick={setSelectedTrip}
        emptyState={
          <EmptyState
            icon={<CalendarClock size={22} />}
            title="No trips found"
            description="Your scheduled and recent trips appear here."
          />
        }
      />

      <DetailDrawer
        open={selectedTrip !== null}
        onClose={() => setSelectedTrip(null)}
        icon={<CalendarClock size={22} />}
        iconTint="var(--color-brand-primary-tint)"
        iconColor="var(--color-brand-primary)"
        title={activeTrip?.routeName ?? "Trip details"}
        status={
          activeTrip && (
            <Badge variant={tripStatusTone(activeTrip.status)} dot>
              {activeTrip.status.replace("_", " ")}
            </Badge>
          )
        }
        mapSlot={
          selectedTrip && (
            <div className={styles.stack}>
              {detailQuery.isLoading ? (
                <Skeleton height={80} />
              ) : detail ? (
                <>
                  <div>
                    <strong>Student Attendance ({detail.passengers.length})</strong>
                  </div>
                  {detail.passengers.length === 0 ? (
                    <span className={styles.muted}>No active students assigned to this bus/route yet.</span>
                  ) : (
                    detail.passengers.map((p) => {
                      const current = attendanceByStudent.get(p.studentId);
                      return (
                        <div key={p.studentId} className={styles.passengerRow}>
                          <div>
                            <strong>{p.fullName}</strong>
                            <div className={styles.muted}>
                              {p.pickupStopName ? `Pickup: ${p.pickupStopName}` : "No pickup stop"}
                              {current ? ` · Marked: ${current}` : ""}
                            </div>
                          </div>
                          <div className={styles.toolbarGroup}>
                            <Button
                              size="sm"
                              variant={current === "boarded" ? "primary" : "secondary"}
                              leadingIcon={<CheckCircle2 size={13} />}
                              disabled={attendanceMutation.isPending}
                              onClick={() =>
                                attendanceMutation.mutate({ studentId: p.studentId, status: "boarded" })
                              }
                            >
                              Boarded
                            </Button>
                            <Button
                              size="sm"
                              variant={current === "present" ? "primary" : "secondary"}
                              leadingIcon={<UserCheck size={13} />}
                              disabled={attendanceMutation.isPending}
                              onClick={() =>
                                attendanceMutation.mutate({ studentId: p.studentId, status: "present" })
                              }
                            >
                              Present
                            </Button>
                            <Button
                              size="sm"
                              variant={current === "absent" ? "danger" : "secondary"}
                              leadingIcon={<UserX size={13} />}
                              disabled={attendanceMutation.isPending}
                              onClick={() =>
                                attendanceMutation.mutate({ studentId: p.studentId, status: "absent" })
                              }
                            >
                              Absent
                            </Button>
                          </div>
                        </div>
                      );
                    })
                  )}
                </>
              ) : null}
            </div>
          )
        }
        rows={
          detail
            ? [
                { key: "Date", value: detail.trip.scheduledDate },
                { key: "Type", value: detail.trip.tripType },
                {
                  key: "Bus",
                  value: detail.trip.vehicle
                    ? `${detail.trip.vehicle.label ?? detail.trip.vehicle.plateNo} (${detail.trip.vehicle.plateNo})`
                    : "Not set",
                },
                {
                  key: "Crew",
                  value:
                    detail.crew.length > 0
                      ? detail.crew.map((c) => `${c.fullName}${c.roleName ? ` (${c.roleName})` : ""}`).join(", ")
                      : "Driver only",
                },
                {
                  key: "Stops",
                  value: detail.stops.length > 0 ? detail.stops.map((s) => s.name).join(" → ") : "No stops",
                },
              ]
            : []
        }
        footer={
          activeTrip && (
            <div className={styles.drawerFooterActions}>
              {activeTrip.status === "scheduled" && (
                <Button
                  leadingIcon={<Play size={14} />}
                  loading={startMutation.isPending}
                  onClick={() => startMutation.mutate(activeTrip.id)}
                >
                  Start Trip
                </Button>
              )}
              {(activeTrip.status === "in_progress" || activeTrip.status === "interrupted") && (
                <Button
                  variant="danger"
                  leadingIcon={<Square size={14} />}
                  loading={endMutation.isPending}
                  onClick={() => endMutation.mutate(activeTrip.id)}
                >
                  End Trip
                </Button>
              )}
            </div>
          )
        }
      />
    </div>
  );
}
