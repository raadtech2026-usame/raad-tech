import { apiRequest } from "../../shared/api/client";

export interface MyVehicle {
  id: string;
  plateNo: string;
  label: string | null;
}

export interface MyTripStudent {
  studentId: string;
  fullName: string;
}

export interface MyTrip {
  id: string;
  tripType: string;
  status: string;
  scheduledDate: string;
  plannedDeparture: string | null;
  startedAt: string | null;
  endedAt: string | null;
  cancelledReason: string | null;
  routeId: string;
  routeName: string | null;
  vehicle: MyVehicle | null;
  isCover: boolean;
  students: MyTripStudent[];
}

export interface MyStop {
  id: string;
  name: string;
  latitude: number;
  longitude: number;
  sequenceNo: number;
}

export interface MyCrewMember {
  fullName: string;
  roleName: string | null;
  isMe: boolean;
  isSubstitute: boolean;
}

export interface MyPassenger {
  studentId: string;
  fullName: string;
  pickupStopName: string | null;
  dropoffStopName: string | null;
}

export interface MyTripDetail {
  trip: MyTrip;
  stops: MyStop[];
  crew: MyCrewMember[];
  passengers: MyPassenger[];
}

export interface MyAttendanceRecord {
  id: string;
  tripId: string;
  studentId: string;
  vehicleId: string | null;
  routeId: string | null;
  attendanceDate: string;
  status: string;
  markedAt: string;
  notes: string | null;
}

export interface DriverRouteOption {
  id: string;
  name: string;
  stopCount: number;
  stops: MyStop[];
}

export interface DriverStudentOption {
  id: string;
  fullName: string;
  currentRouteName: string | null;
  currentStopName: string | null;
  vehicleId: string | null;
  vehicleLabel: string | null;
  parentId: string | null;
  parentName: string | null;
  parentPhone: string | null;
}

export interface DriverFinanceStudent {
  studentId: string;
  fullName: string;
  vehicleId: string;
  vehicleLabel: string | null;
  parentName: string | null;
  period: string;
  currency: string;
  monthlyFee: string | null;
  billedAmount: string;
  paidAmount: string;
  balanceDue: string;
  invoiceId: string | null;
  isPaid: boolean;
  canUnmarkPaid: boolean;
}

export interface DriverFinanceRoster {
  period: string;
  students: DriverFinanceStudent[];
  totals: {
    studentCount: number;
    billableCount: number;
    paidCount: number;
    unpaidCount: number;
    amountsByCurrency: Record<string, { billedAmount: string; paidAmount: string; balanceDue: string }>;
  };
}

export interface DriverParentLookupChild {
  studentId: string;
  fullName: string;
  status: string;
  vehicleId: string | null;
  vehiclePlateNo: string | null;
  vehicleLabel: string | null;
}

export interface DriverParentLookupResult {
  found: boolean;
  parentId: string | null;
  fullName: string | null;
  phone: string | null;
  alternatePhone: string | null;
  address: string | null;
  emergencyContactName: string | null;
  emergencyContactPhone: string | null;
  existingVehicleIds: string[];
  existingVehicleLabels: string[];
  children: DriverParentLookupChild[];
}

export interface DriverRosterChangeItem {
  id: string;
  actionType: string;
  approvalStatus: "pending" | "approved" | "rejected" | "applied";
  vehicleId: string;
  vehiclePlateNo: string | null;
  vehicleLabel: string | null;
  previousVehicleId: string | null;
  studentId: string;
  studentName: string;
  parentId: string | null;
  parentName: string | null;
  parentPhone: string | null;
  createdNewStudent: boolean;
  createdNewParent: boolean;
  note: string | null;
  reviewNote: string | null;
  createdAt: string;
  reviewedAt: string | null;
}

export interface DriverTransferCandidate {
  studentId: string;
  fullName: string;
  status: string;
  currentVehicleId: string | null;
  currentVehicleLabel: string | null;
  currentRouteName: string | null;
  parentId: string | null;
  parentName: string | null;
  parentPhone: string | null;
  siblingCount: number;
}

export interface MyCrew {
  vehicle: MyVehicle;
  members: MyCrewMember[];
}

export interface MyDocument {
  id: string;
  typeName: string;
  number: string | null;
  issuedOn: string | null;
  expiresOn: string | null;
  status: string;
  daysLeft: number | null;
}

export interface MyComplianceGap {
  typeName: string;
  reason: string;
  expiredOn: string | null;
  blocks: boolean;
}

export interface MyComplianceExpiring {
  typeName: string;
  expiresOn: string;
}

export interface MyDocumentsResult {
  documents: MyDocument[];
  compliance: {
    status: string;
    isBlocked: boolean;
    gaps: MyComplianceGap[];
    expiring: MyComplianceExpiring[];
  } | null;
}

export interface MyUnavailability {
  id: string;
  startsOn: string;
  endsOn: string;
  reason: string;
  note: string | null;
  isWithdrawn: boolean;
  isCovered: boolean;
}

export interface MyIncident {
  id: string;
  category: string;
  severity: string;
  status: string;
  occurredAt: string;
  title: string;
  description: string | null;
  tripId: string | null;
  createdAt: string;
  closedAt: string | null;
}

interface VehicleWire {
  id: string;
  plate_no: string;
  label: string | null;
}

interface TripWire {
  id: string;
  trip_type: string;
  status: string;
  scheduled_date: string;
  planned_departure: string | null;
  started_at: string | null;
  ended_at: string | null;
  cancelled_reason: string | null;
  route_id: string;
  route_name: string | null;
  vehicle: VehicleWire | null;
  is_cover: boolean;
  students: Array<{ student_id: string; full_name: string }>;
}

interface StopWire {
  id: string;
  name: string;
  latitude: number;
  longitude: number;
  sequence_no: number;
}

function toVehicle(w: VehicleWire): MyVehicle {
  return { id: w.id, plateNo: w.plate_no, label: w.label };
}

function toStop(w: StopWire): MyStop {
  return {
    id: w.id,
    name: w.name,
    latitude: w.latitude,
    longitude: w.longitude,
    sequenceNo: w.sequence_no,
  };
}

function toTrip(w: TripWire): MyTrip {
  return {
    id: w.id,
    tripType: w.trip_type,
    status: w.status,
    scheduledDate: w.scheduled_date,
    plannedDeparture: w.planned_departure,
    startedAt: w.started_at,
    endedAt: w.ended_at,
    cancelledReason: w.cancelled_reason,
    routeId: w.route_id,
    routeName: w.route_name,
    vehicle: w.vehicle ? toVehicle(w.vehicle) : null,
    isCover: w.is_cover,
    students: (w.students ?? []).map((s) => ({
      studentId: s.student_id,
      fullName: s.full_name,
    })),
  };
}

function toRosterChange(w: {
  id: string;
  action_type: string;
  approval_status: "pending" | "approved" | "rejected" | "applied";
  vehicle_id: string;
  vehicle_plate_no: string | null;
  vehicle_label: string | null;
  previous_vehicle_id: string | null;
  student_id: string;
  student_name: string;
  parent_id: string | null;
  parent_name: string | null;
  parent_phone: string | null;
  created_new_student: boolean;
  created_new_parent: boolean;
  note: string | null;
  review_note: string | null;
  created_at: string;
  reviewed_at: string | null;
}): DriverRosterChangeItem {
  return {
    id: w.id,
    actionType: w.action_type,
    approvalStatus: w.approval_status,
    vehicleId: w.vehicle_id,
    vehiclePlateNo: w.vehicle_plate_no,
    vehicleLabel: w.vehicle_label,
    previousVehicleId: w.previous_vehicle_id,
    studentId: w.student_id,
    studentName: w.student_name,
    parentId: w.parent_id,
    parentName: w.parent_name,
    parentPhone: w.parent_phone,
    createdNewStudent: w.created_new_student,
    createdNewParent: w.created_new_parent,
    note: w.note,
    reviewNote: w.review_note,
    createdAt: w.created_at,
    reviewedAt: w.reviewed_at,
  };
}

export async function listMyTrips(from?: string, to?: string): Promise<MyTrip[]> {
  const qs = new URLSearchParams();
  if (from) qs.set("from", from);
  if (to) qs.set("to", to);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const data = await apiRequest<TripWire[]>(`/me/trips${suffix}`);
  return data.map(toTrip);
}

export async function getMyTripDetail(tripId: string): Promise<MyTripDetail> {
  const w = await apiRequest<{
    trip: TripWire;
    stops: StopWire[];
    crew: Array<{ full_name: string; role_name: string | null; is_me: boolean; is_substitute: boolean }>;
    passengers: Array<{
      student_id: string;
      full_name: string;
      pickup_stop_name: string | null;
      dropoff_stop_name: string | null;
    }>;
  }>(`/me/trips/${tripId}`);
  return {
    trip: toTrip(w.trip),
    stops: w.stops.map(toStop),
    crew: w.crew.map((c) => ({
      fullName: c.full_name,
      roleName: c.role_name,
      isMe: c.is_me,
      isSubstitute: c.is_substitute,
    })),
    passengers: w.passengers.map((p) => ({
      studentId: p.student_id,
      fullName: p.full_name,
      pickupStopName: p.pickup_stop_name,
      dropoffStopName: p.dropoff_stop_name,
    })),
  };
}

export async function createMyTrip(input: {
  routeId: string;
  tripType: "morning" | "afternoon";
  scheduledDate?: string;
  vehicleId?: string;
}): Promise<MyTrip> {
  const w = await apiRequest<TripWire>("/me/trips", {
    method: "POST",
    body: {
      route_id: input.routeId,
      trip_type: input.tripType,
      scheduled_date: input.scheduledDate ?? null,
      vehicle_id: input.vehicleId ?? null,
    },
  });
  return toTrip(w);
}

export async function startTrip(tripId: string): Promise<void> {
  await apiRequest(`/trips/${tripId}/start`, { method: "POST" });
}

export async function endTrip(tripId: string): Promise<void> {
  await apiRequest(`/trips/${tripId}/end`, { method: "POST" });
}

export async function getTripAttendance(tripId: string): Promise<MyAttendanceRecord[]> {
  const rows = await apiRequest<
    Array<{
      id: string;
      trip_id: string;
      student_id: string;
      vehicle_id: string | null;
      route_id: string | null;
      attendance_date: string;
      status: string;
      marked_at: string;
      notes: string | null;
    }>
  >(`/me/trips/${tripId}/attendance`);
  return rows.map((r) => ({
    id: r.id,
    tripId: r.trip_id,
    studentId: r.student_id,
    vehicleId: r.vehicle_id,
    routeId: r.route_id,
    attendanceDate: r.attendance_date,
    status: r.status,
    markedAt: r.marked_at,
    notes: r.notes,
  }));
}

export async function recordTripAttendance(
  tripId: string,
  input: { studentId: string; status: "present" | "absent" | "boarded"; notes?: string | null },
): Promise<MyAttendanceRecord> {
  const r = await apiRequest<{
    id: string;
    trip_id: string;
    student_id: string;
    vehicle_id: string | null;
    route_id: string | null;
    attendance_date: string;
    status: string;
    marked_at: string;
    notes: string | null;
  }>(`/me/trips/${tripId}/attendance`, {
    method: "POST",
    body: {
      student_id: input.studentId,
      status: input.status,
      notes: input.notes ?? null,
    },
  });
  return {
    id: r.id,
    tripId: r.trip_id,
    studentId: r.student_id,
    vehicleId: r.vehicle_id,
    routeId: r.route_id,
    attendanceDate: r.attendance_date,
    status: r.status,
    markedAt: r.marked_at,
    notes: r.notes,
  };
}

export async function listDriverVehicles(): Promise<MyVehicle[]> {
  const rows = await apiRequest<VehicleWire[]>("/me/driver-vehicles");
  return rows.map(toVehicle);
}

export async function listDriverTransferTargetVehicles(): Promise<MyVehicle[]> {
  const rows = await apiRequest<VehicleWire[]>("/me/driver-transfer-target-vehicles");
  return rows.map(toVehicle);
}

export async function listDriverRoutes(filters: {
  vehicleId?: string;
} = {}): Promise<DriverRouteOption[]> {
  const params = new URLSearchParams();
  if (filters.vehicleId) params.set("vehicle_id", filters.vehicleId);
  const search = params.toString();
  const query = search ? `?${search}` : "";
  const rows = await apiRequest<
    Array<{ id: string; name: string; stop_count: number; stops?: StopWire[] }>
  >(`/me/routes${query}`);
  return rows.map((r) => ({
    id: r.id,
    name: r.name,
    stopCount: r.stop_count,
    stops: (r.stops ?? []).map(toStop),
  }));
}

export async function listDriverStudents(vehicleId?: string): Promise<DriverStudentOption[]> {
  const qs = vehicleId ? `?vehicle_id=${encodeURIComponent(vehicleId)}` : "";
  const rows = await apiRequest<
    Array<{
      id: string;
      full_name: string;
      current_route_name: string | null;
      current_stop_name: string | null;
      vehicle_id?: string | null;
      vehicle_label?: string | null;
      parent_id?: string | null;
      parent_name?: string | null;
      parent_phone?: string | null;
    }>
  >(`/me/driver-students${qs}`);
  return rows.map((r) => ({
    id: r.id,
    fullName: r.full_name,
    currentRouteName: r.current_route_name,
    currentStopName: r.current_stop_name,
    vehicleId: r.vehicle_id ?? null,
    vehicleLabel: r.vehicle_label ?? null,
    parentId: r.parent_id ?? null,
    parentName: r.parent_name ?? null,
    parentPhone: r.parent_phone ?? null,
  }));
}

function toDriverFinanceRoster(w: {
  period: string;
  students: Array<{
    student_id: string; full_name: string; vehicle_id: string; vehicle_label: string | null;
    parent_name: string | null; period: string; currency: string; monthly_fee: string | null;
    billed_amount: string; paid_amount: string; balance_due: string; invoice_id: string | null;
    is_paid: boolean; can_unmark_paid: boolean;
  }>;
  totals: {
    student_count: number; billable_count: number; paid_count: number; unpaid_count: number;
    amounts_by_currency: Record<string, { billed_amount: string; paid_amount: string; balance_due: string }>;
  };
}): DriverFinanceRoster {
  return {
    period: w.period,
    students: w.students.map((s) => ({
      studentId: s.student_id, fullName: s.full_name, vehicleId: s.vehicle_id,
      vehicleLabel: s.vehicle_label, parentName: s.parent_name, period: s.period,
      currency: s.currency, monthlyFee: s.monthly_fee, billedAmount: s.billed_amount,
      paidAmount: s.paid_amount, balanceDue: s.balance_due, invoiceId: s.invoice_id,
      isPaid: s.is_paid, canUnmarkPaid: s.can_unmark_paid,
    })),
    totals: {
      studentCount: w.totals.student_count, billableCount: w.totals.billable_count,
      paidCount: w.totals.paid_count, unpaidCount: w.totals.unpaid_count,
      amountsByCurrency: Object.fromEntries(Object.entries(w.totals.amounts_by_currency).map(([currency, x]) => [currency, {
        billedAmount: x.billed_amount, paidAmount: x.paid_amount, balanceDue: x.balance_due,
      }])),
    },
  };
}

export async function getDriverFinanceRoster(vehicleId?: string): Promise<DriverFinanceRoster> {
  const suffix = vehicleId ? `?vehicle_id=${encodeURIComponent(vehicleId)}` : "";
  const wire = await apiRequest<Parameters<typeof toDriverFinanceRoster>[0]>(
    `/school-finance/driver-roster${suffix}`,
  );
  return toDriverFinanceRoster(wire);
}

export async function setDriverStudentPaid(input: {
  studentId: string; vehicleId: string; paid: boolean;
}): Promise<DriverFinanceStudent> {
  const wire = await apiRequest<Parameters<typeof toDriverFinanceRoster>[0]["students"][number]>(
    `/school-finance/driver-roster/${input.studentId}/paid`,
    { method: "PUT", body: { vehicle_id: input.vehicleId, paid: input.paid } },
  );
  return toDriverFinanceRoster({
    period: wire.period,
    students: [wire],
    totals: { student_count: 1, billable_count: wire.billed_amount === "0.00" ? 0 : 1,
      paid_count: wire.is_paid ? 1 : 0, unpaid_count: !wire.is_paid && wire.billed_amount !== "0.00" ? 1 : 0,
      amounts_by_currency: {} },
  }).students[0];
}

export async function assignStudentStop(input: {
  studentId: string;
  routeId: string;
  latitude: number;
  longitude: number;
  stopName?: string;
  geofenceRadiusM?: number;
}): Promise<void> {
  await apiRequest("/me/assign-student-stop", {
    method: "POST",
    body: {
      student_id: input.studentId,
      route_id: input.routeId,
      latitude: input.latitude,
      longitude: input.longitude,
      stop_name: input.stopName || null,
      geofence_radius_m: input.geofenceRadiusM ?? 500,
    },
  });
}

export async function lookupDriverParentByPhone(phone: string): Promise<DriverParentLookupResult> {
  const w = await apiRequest<{
    found: boolean;
    parent_id: string | null;
    full_name: string | null;
    phone: string | null;
    alternate_phone: string | null;
    address: string | null;
    emergency_contact_name: string | null;
    emergency_contact_phone: string | null;
    existing_vehicle_ids: string[];
    existing_vehicle_labels: string[];
    children: Array<{
      student_id: string;
      full_name: string;
      status: string;
      vehicle_id: string | null;
      vehicle_plate_no: string | null;
      vehicle_label: string | null;
    }>;
  }>(`/me/driver-parents/lookup?phone=${encodeURIComponent(phone)}`);
  return {
    found: w.found,
    parentId: w.parent_id,
    fullName: w.full_name,
    phone: w.phone,
    alternatePhone: w.alternate_phone,
    address: w.address,
    emergencyContactName: w.emergency_contact_name,
    emergencyContactPhone: w.emergency_contact_phone,
    existingVehicleIds: w.existing_vehicle_ids ?? [],
    existingVehicleLabels: w.existing_vehicle_labels ?? [],
    children: (w.children ?? []).map((c) => ({
      studentId: c.student_id,
      fullName: c.full_name,
      status: c.status,
      vehicleId: c.vehicle_id,
      vehiclePlateNo: c.vehicle_plate_no,
      vehicleLabel: c.vehicle_label,
    })),
  };
}

export async function enrollDriverStudents(input: {
  vehicleId?: string | null;
  routeId?: string | null;
  pickupStopId?: string | null;
  dropoffStopId?: string | null;
  existingParentId?: string | null;
  parentFullName?: string | null;
  parentEmail?: string | null;
  parentPhone?: string | null;
  parentAlternatePhone?: string | null;
  parentAddress?: string | null;
  parentEmergencyContactName?: string | null;
  parentEmergencyContactPhone?: string | null;
  parentNotes?: string | null;
  children: Array<{
    fullName: string;
    externalRef?: string | null;
    dateOfBirth?: string | null;
    gender?: "male" | "female" | "other" | "" | null;
    notes?: string | null;
    relationship?: string | null;
    isPrimary?: boolean;
  }>;
  note?: string | null;
}): Promise<{
  parentId: string;
  parentName: string;
  createdNewParent: boolean;
  vehicleId: string;
}> {
  const res = await apiRequest<{
    parent_id: string;
    parent_name: string;
    created_new_parent: boolean;
    vehicle_id: string;
  }>("/me/driver-students", {
    method: "POST",
    body: {
      vehicle_id: input.vehicleId || null,
      route_id: input.routeId || null,
      pickup_stop_id: input.pickupStopId || null,
      dropoff_stop_id: input.dropoffStopId || null,
      existing_parent_id: input.existingParentId || null,
      parent_full_name: input.parentFullName || null,
      parent_email: input.parentEmail || null,
      parent_phone: input.parentPhone || null,
      parent_alternate_phone: input.parentAlternatePhone || null,
      parent_address: input.parentAddress || null,
      parent_emergency_contact_name: input.parentEmergencyContactName || null,
      parent_emergency_contact_phone: input.parentEmergencyContactPhone || null,
      parent_notes: input.parentNotes || null,
      children: input.children.map((c) => ({
        full_name: c.fullName,
        external_ref: c.externalRef || null,
        date_of_birth: c.dateOfBirth || null,
        gender: c.gender || null,
        notes: c.notes || null,
        relationship: c.relationship || null,
        is_primary: Boolean(c.isPrimary),
      })),
      note: input.note || null,
    },
  });
  return {
    parentId: res.parent_id,
    parentName: res.parent_name,
    createdNewParent: res.created_new_parent,
    vehicleId: res.vehicle_id,
  };
}

export async function searchDriverTransferCandidates(
  search: string,
  vehicleId?: string,
): Promise<DriverTransferCandidate[]> {
  const qs = new URLSearchParams({ search });
  if (vehicleId) qs.set("vehicle_id", vehicleId);
  const rows = await apiRequest<
    Array<{
      student_id: string;
      full_name: string;
      status: string;
      current_vehicle_id: string | null;
      current_vehicle_label: string | null;
      current_route_name: string | null;
      parent_id: string | null;
      parent_name: string | null;
      parent_phone: string | null;
      sibling_count: number;
    }>
  >(`/me/driver-students/transfer-candidates?${qs.toString()}`);
  return rows.map((r) => ({
    studentId: r.student_id,
    fullName: r.full_name,
    status: r.status,
    currentVehicleId: r.current_vehicle_id,
    currentVehicleLabel: r.current_vehicle_label,
    currentRouteName: r.current_route_name,
    parentId: r.parent_id,
    parentName: r.parent_name,
    parentPhone: r.parent_phone,
    siblingCount: r.sibling_count,
  }));
}

export async function transferDriverStudent(input: {
  studentId: string;
  vehicleId?: string | null;
  routeId?: string | null;
  pickupStopId?: string | null;
  dropoffStopId?: string | null;
  note?: string | null;
}): Promise<DriverRosterChangeItem[]> {
  const rows = await apiRequest<Parameters<typeof toRosterChange>[0][]>(
    "/me/driver-students/transfer",
    {
      method: "POST",
      body: {
        student_id: input.studentId,
        vehicle_id: input.vehicleId || null,
        route_id: input.routeId || null,
        pickup_stop_id: input.pickupStopId || null,
        dropoff_stop_id: input.dropoffStopId || null,
        note: input.note || null,
      },
    },
  );
  return rows.map(toRosterChange);
}

export async function removeDriverStudent(
  studentId: string,
  note?: string | null,
): Promise<DriverRosterChangeItem> {
  const row = await apiRequest<Parameters<typeof toRosterChange>[0]>(
    `/me/driver-students/${studentId}/remove`,
    {
      method: "POST",
      body: { note: note || null },
    },
  );
  return toRosterChange(row);
}

export async function listMyDriverRosterChanges(): Promise<DriverRosterChangeItem[]> {
  const rows = await apiRequest<Parameters<typeof toRosterChange>[0][]>(
    "/me/driver-roster-changes",
  );
  return rows.map(toRosterChange);
}

export async function listMyCrew(): Promise<MyCrew[]> {
  const rows = await apiRequest<
    Array<{
      vehicle: VehicleWire;
      members: Array<{ full_name: string; role_name: string | null; is_me: boolean; is_substitute: boolean }>;
    }>
  >("/me/crew");
  return rows.map((c) => ({
    vehicle: toVehicle(c.vehicle),
    members: c.members.map((m) => ({
      fullName: m.full_name,
      roleName: m.role_name,
      isMe: m.is_me,
      isSubstitute: m.is_substitute,
    })),
  }));
}

export async function getMyDocuments(): Promise<MyDocumentsResult> {
  const w = await apiRequest<{
    documents: Array<{
      id: string;
      type_name: string;
      number: string | null;
      issued_on: string | null;
      expires_on: string | null;
      status: string;
      days_left: number | null;
    }>;
    compliance: {
      status: string;
      is_blocked: boolean;
      gaps: Array<{ type_name: string; reason: string; expired_on: string | null; blocks: boolean }>;
      expiring: Array<{ type_name: string; expires_on: string }>;
    } | null;
  }>("/me/documents");
  return {
    documents: w.documents.map((d) => ({
      id: d.id,
      typeName: d.type_name,
      number: d.number,
      issuedOn: d.issued_on,
      expiresOn: d.expires_on,
      status: d.status,
      daysLeft: d.days_left,
    })),
    compliance: w.compliance
      ? {
          status: w.compliance.status,
          isBlocked: w.compliance.is_blocked,
          gaps: w.compliance.gaps.map((g) => ({
            typeName: g.type_name,
            reason: g.reason,
            expiredOn: g.expired_on,
            blocks: g.blocks,
          })),
          expiring: w.compliance.expiring.map((e) => ({
            typeName: e.type_name,
            expiresOn: e.expires_on,
          })),
        }
      : null,
  };
}

export async function listMyUnavailability(): Promise<MyUnavailability[]> {
  const rows = await apiRequest<
    Array<{
      id: string;
      starts_on: string;
      ends_on: string;
      reason: string;
      note: string | null;
      is_withdrawn: boolean;
      is_covered: boolean;
    }>
  >("/me/unavailability");
  return rows.map((u) => ({
    id: u.id,
    startsOn: u.starts_on,
    endsOn: u.ends_on,
    reason: u.reason,
    note: u.note,
    isWithdrawn: u.is_withdrawn,
    isCovered: u.is_covered,
  }));
}

export async function reportMyUnavailability(input: {
  startsOn: string;
  endsOn: string;
  reason: "sick" | "personal" | "training" | "other";
  note?: string;
}): Promise<MyUnavailability> {
  const u = await apiRequest<{
    id: string;
    starts_on: string;
    ends_on: string;
    reason: string;
    note: string | null;
    is_withdrawn: boolean;
    is_covered: boolean;
  }>("/me/unavailability", {
    method: "POST",
    body: {
      starts_on: input.startsOn,
      ends_on: input.endsOn,
      reason: input.reason,
      note: input.note || null,
    },
  });
  return {
    id: u.id,
    startsOn: u.starts_on,
    endsOn: u.ends_on,
    reason: u.reason,
    note: u.note,
    isWithdrawn: u.is_withdrawn,
    isCovered: u.is_covered,
  };
}

export async function withdrawMyUnavailability(id: string): Promise<void> {
  await apiRequest(`/me/unavailability/${id}`, { method: "DELETE" });
}

export async function listMyIncidents(): Promise<MyIncident[]> {
  const rows = await apiRequest<
    Array<{
      id: string;
      category: string;
      severity: string;
      status: string;
      occurred_at: string;
      title: string;
      description: string | null;
      trip_id: string | null;
      created_at: string;
      closed_at: string | null;
    }>
  >("/me/incidents");
  return rows.map((i) => ({
    id: i.id,
    category: i.category,
    severity: i.severity,
    status: i.status,
    occurredAt: i.occurred_at,
    title: i.title,
    description: i.description,
    tripId: i.trip_id,
    createdAt: i.created_at,
    closedAt: i.closed_at,
  }));
}

export async function reportMyIncident(input: {
  category: string;
  severity: string;
  occurredAt: string;
  title: string;
  description?: string;
  tripId?: string;
}): Promise<MyIncident> {
  const i = await apiRequest<{
    id: string;
    category: string;
    severity: string;
    status: string;
    occurred_at: string;
    title: string;
    description: string | null;
    trip_id: string | null;
    created_at: string;
    closed_at: string | null;
  }>("/me/incidents", {
    method: "POST",
    body: {
      category: input.category,
      severity: input.severity,
      occurred_at: input.occurredAt,
      title: input.title,
      description: input.description || null,
      trip_id: input.tripId || null,
    },
  });
  return {
    id: i.id,
    category: i.category,
    severity: i.severity,
    status: i.status,
    occurredAt: i.occurred_at,
    title: i.title,
    description: i.description,
    tripId: i.trip_id,
    createdAt: i.created_at,
    closedAt: i.closed_at,
  };
}
