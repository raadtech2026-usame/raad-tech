import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarOff, FileText, Plus, ShieldAlert, Trash2, UsersRound } from "lucide-react";
import { Link } from "react-router-dom";
import { usePageHeader } from "../../app/layout/PageHeaderContext";
import { Badge } from "../../shared/components/Badge/Badge";
import { Button } from "../../shared/components/Button/Button";
import { Card, CardBody, CardHeader } from "../../shared/components/Card/Card";
import { EmptyState } from "../../shared/components/EmptyState/EmptyState";
import { FormDrawer } from "../../shared/components/Drawer/FormDrawer";
import { FormField } from "../../shared/components/FormField/FormField";
import { Input } from "../../shared/components/Input/Input";
import { Select } from "../../shared/components/Select/Select";
import { Skeleton } from "../../shared/components/Skeleton/Skeleton";
import { useAuthStore } from "../../shared/stores/authStore";
import { useToast } from "../../shared/components/Toast/toastStore";
import { ApiError } from "../../shared/api/types";
import {
  getMyDocuments,
  listMyCrew,
  listMyIncidents,
  listMyUnavailability,
  reportMyIncident,
  reportMyUnavailability,
  withdrawMyUnavailability,
} from "./api";
import styles from "./driverPortal.module.css";

export function DriverCrewPage() {
  usePageHeader("Bus Crew", "Staff members assigned alongside you");
  const query = useQuery({ queryKey: ["driver", "crew"], queryFn: listMyCrew });

  if (query.isLoading) return <Skeleton height={140} />;
  const items = query.data ?? [];
  if (items.length === 0) {
    return (
      <EmptyState
        icon={<UsersRound size={22} />}
        title="No crew assigned"
        description="You do not have an active bus crew assignment today."
      />
    );
  }
  return (
    <div className={styles.cardGrid}>
      {items.map((bus) => (
        <Card key={bus.vehicle.id}>
          <CardHeader title={bus.vehicle.label ?? bus.vehicle.plateNo} subtitle={bus.vehicle.plateNo} />
          <CardBody>
            <div className={styles.stack}>
              {bus.members.map((m, idx) => (
                <div key={idx} className={styles.rowBetween}>
                  <span>{m.fullName}</span>
                  <Badge variant={m.isMe ? "success" : "neutral"}>
                    {m.roleName ?? (m.isMe ? "You" : "Crew")}
                  </Badge>
                </div>
              ))}
            </div>
          </CardBody>
        </Card>
      ))}
    </div>
  );
}

export function DriverDocumentsPage() {
  usePageHeader("My Documents", "Licenses, permits, and compliance status");
  const query = useQuery({ queryKey: ["driver", "documents"], queryFn: getMyDocuments });

  if (query.isLoading) return <Skeleton height={140} />;
  const docs = query.data?.documents ?? [];
  const compliance = query.data?.compliance;
  return (
    <div className={styles.page}>
      {compliance && (
        <div className={`${styles.noticeBanner} ${compliance.isBlocked ? styles.noticeWarning : styles.noticeSuccess}`}>
          <strong>Compliance: {compliance.status}</strong>
          {compliance.gaps.length > 0 && (
            <div>Missing / expired: {compliance.gaps.map((g) => g.typeName).join(", ")}</div>
          )}
        </div>
      )}
      {docs.length === 0 ? (
        <EmptyState
          icon={<FileText size={22} />}
          title="No documents recorded"
          description="Your organization admin uploads and verifies driver documents."
        />
      ) : (
        <div className={styles.cardGrid}>
          {docs.map((d) => (
            <Card key={d.id}>
              <CardHeader
                title={d.typeName}
                subtitle={d.number ?? "No document number"}
                action={<Badge variant={d.status === "valid" ? "success" : "warning"}>{d.status}</Badge>}
              />
              <CardBody>
                <div className={styles.tripMeta}>
                  <span>Issued: {d.issuedOn ?? "—"}</span>
                  <span>Expires: {d.expiresOn ?? "—"}</span>
                  {d.daysLeft !== null && <span>Days left: {d.daysLeft}</span>}
                </div>
              </CardBody>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

export function DriverUnavailabilityPage() {
  usePageHeader("Unavailability", "Report days off so management can arrange cover");
  const toast = useToast();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [startsOn, setStartsOn] = useState("");
  const [endsOn, setEndsOn] = useState("");
  const [reason, setReason] = useState<"sick" | "personal" | "training" | "other">("sick");
  const [note, setNote] = useState("");

  const query = useQuery({ queryKey: ["driver", "unavailability"], queryFn: listMyUnavailability });

  const createMutation = useMutation({
    mutationFn: () => reportMyUnavailability({ startsOn, endsOn: endsOn || startsOn, reason, note }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["driver", "unavailability"] });
      toast.success("Reported", "Your unavailability has been sent to management.");
      setOpen(false);
    },
    onError: (err) => toast.error("Failed", err instanceof ApiError ? err.message : "Could not submit."),
  });

  const withdrawMutation = useMutation({
    mutationFn: (id: string) => withdrawMyUnavailability(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["driver", "unavailability"] });
      toast.success("Withdrawn", "Unavailability request withdrawn.");
    },
    onError: (err) => toast.error("Failed", err instanceof ApiError ? err.message : "Could not withdraw."),
  });

  return (
    <div className={styles.page}>
      <div className={styles.toolbar}>
        <div />
        <Button leadingIcon={<Plus size={15} />} onClick={() => setOpen(true)}>
          Report Days Off
        </Button>
      </div>
      {query.isLoading ? (
        <Skeleton height={120} />
      ) : (query.data ?? []).length === 0 ? (
        <EmptyState
          icon={<CalendarOff size={22} />}
          title="No unavailability reported"
          description="Use the button above if you need to report sick leave or time off."
        />
      ) : (
        <div className={styles.cardGrid}>
          {(query.data ?? []).map((u) => (
            <Card key={u.id}>
              <CardHeader
                title={`${u.startsOn} → ${u.endsOn}`}
                subtitle={u.reason}
                action={
                  <Badge variant={u.isWithdrawn ? "neutral" : u.isCovered ? "success" : "warning"}>
                    {u.isWithdrawn ? "Withdrawn" : u.isCovered ? "Covered" : "Pending"}
                  </Badge>
                }
              />
              <CardBody>
                <div className={styles.rowBetween}>
                  <span className={styles.muted}>{u.note ?? "No note"}</span>
                  {!u.isWithdrawn && !u.isCovered && (
                    <Button
                      size="sm"
                      variant="ghost"
                      leadingIcon={<Trash2 size={13} />}
                      onClick={() => withdrawMutation.mutate(u.id)}
                    >
                      Withdraw
                    </Button>
                  )}
                </div>
              </CardBody>
            </Card>
          ))}
        </div>
      )}

      <FormDrawer
        open={open}
        onClose={() => setOpen(false)}
        icon={<CalendarOff size={20} />}
        iconTint="var(--color-brand-primary-tint)"
        iconColor="var(--color-brand-primary)"
        title="Report Unavailability"
        footer={
          <div className={styles.drawerFooterActions}>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button
              loading={createMutation.isPending}
              disabled={!startsOn}
              onClick={() => createMutation.mutate()}
            >
              Submit
            </Button>
          </div>
        }
      >
        <div className={styles.stack}>
          <FormField label="Start Date *">
            <Input type="date" value={startsOn} onChange={(e) => setStartsOn(e.target.value)} />
          </FormField>
          <FormField label="End Date">
            <Input type="date" value={endsOn} onChange={(e) => setEndsOn(e.target.value)} />
          </FormField>
          <FormField label="Reason *">
            <Select value={reason} onChange={(e) => setReason(e.target.value as typeof reason)}>
              <option value="sick">Sick</option>
              <option value="personal">Personal</option>
              <option value="training">Training</option>
              <option value="other">Other</option>
            </Select>
          </FormField>
          <FormField label="Note">
            <Input value={note} onChange={(e) => setNote(e.target.value)} />
          </FormField>
        </div>
      </FormDrawer>
    </div>
  );
}

export function DriverIncidentsPage() {
  usePageHeader("Incidents", "Report safety or operational incidents from your trips");
  const toast = useToast();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("delay");
  const [severity, setSeverity] = useState("medium");
  const [description, setDescription] = useState("");

  const query = useQuery({ queryKey: ["driver", "incidents"], queryFn: listMyIncidents });

  const reportMutation = useMutation({
    mutationFn: () =>
      reportMyIncident({
        title,
        category,
        severity,
        occurredAt: new Date().toISOString(),
        description,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["driver", "incidents"] });
      toast.success("Incident reported", "School management has been notified.");
      setOpen(false);
      setTitle("");
      setDescription("");
    },
    onError: (err) => toast.error("Failed", err instanceof ApiError ? err.message : "Could not report incident."),
  });

  return (
    <div className={styles.page}>
      <div className={styles.toolbar}>
        <div />
        <Button leadingIcon={<Plus size={15} />} onClick={() => setOpen(true)}>
          Report Incident
        </Button>
      </div>
      {query.isLoading ? (
        <Skeleton height={120} />
      ) : (query.data ?? []).length === 0 ? (
        <EmptyState
          icon={<ShieldAlert size={22} />}
          title="No incidents reported"
          description="Incidents you report appear here with live resolution status."
        />
      ) : (
        <div className={styles.cardGrid}>
          {(query.data ?? []).map((inc) => (
            <Card key={inc.id}>
              <CardHeader
                title={inc.title}
                subtitle={`${inc.category} · ${inc.severity}`}
                action={<Badge variant={inc.status === "closed" ? "success" : "warning"}>{inc.status}</Badge>}
              />
              <CardBody>
                <span className={styles.muted}>{inc.description ?? "No details"}</span>
              </CardBody>
            </Card>
          ))}
        </div>
      )}

      <FormDrawer
        open={open}
        onClose={() => setOpen(false)}
        icon={<ShieldAlert size={20} />}
        iconTint="var(--color-brand-primary-tint)"
        iconColor="var(--color-brand-primary)"
        title="Report Incident"
        footer={
          <div className={styles.drawerFooterActions}>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button
              loading={reportMutation.isPending}
              disabled={!title.trim()}
              onClick={() => reportMutation.mutate()}
            >
              Submit Report
            </Button>
          </div>
        }
      >
        <div className={styles.stack}>
          <FormField label="Title *">
            <Input value={title} onChange={(e) => setTitle(e.target.value)} />
          </FormField>
          <FormField label="Category *">
            <Select value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="delay">Delay</option>
              <option value="breakdown">Breakdown</option>
              <option value="accident">Accident</option>
              <option value="medical">Medical</option>
              <option value="behaviour">Behaviour</option>
              <option value="near_miss">Near miss</option>
              <option value="student_left_behind">Student left behind</option>
              <option value="other">Other</option>
            </Select>
          </FormField>
          <FormField label="Severity *">
            <Select value={severity} onChange={(e) => setSeverity(e.target.value)}>
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="high">High</option>
              <option value="critical">Critical</option>
            </Select>
          </FormField>
          <FormField label="Description">
            <Input value={description} onChange={(e) => setDescription(e.target.value)} />
          </FormField>
        </div>
      </FormDrawer>
    </div>
  );
}

export function DriverAccountPage() {
  usePageHeader("Account", "Your driver profile and security");
  const principal = useAuthStore((s) => s.principal);
  return (
    <Card>
      <CardHeader title="Driver Account" subtitle={principal?.userId ?? ""} />
      <CardBody>
        <div className={styles.stack}>
          <span>Role: Driver</span>
          <Link to="/change-password">
            <Button variant="secondary">Change Password</Button>
          </Link>
        </div>
      </CardBody>
    </Card>
  );
}
