import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:raad_mobile/core/auth/auth_repository.dart';
import 'package:raad_mobile/core/auth/auth_state.dart';
import 'package:raad_mobile/core/auth/me_identity.dart';
import 'package:raad_mobile/core/auth/principal.dart';
import 'package:raad_mobile/core/data/models.dart';
import 'package:raad_mobile/core/data/repository.dart';
import 'package:raad_mobile/core/l10n/strings.dart';
import 'package:raad_mobile/core/network/api_client.dart';
import 'package:raad_mobile/core/network/api_exception.dart';
import 'package:raad_mobile/core/theme/theme_mode.dart';
import 'package:raad_mobile/features/admin/admin_data.dart';
import 'package:raad_mobile/shared/widgets.dart';
import 'package:raad_mobile/core/push/push_service.dart';
import 'package:raad_mobile/features/video/video_providers.dart';

/// A repository that answers from memory and records what the screens asked it to do.
class FakeRepository extends RaadRepository {
  FakeRepository() : super(ApiClient());

  List<ChildTransport> children = [];
  List<Trip> trips = [];
  List<AppNotification> notificationList = [];
  List<Unavailability> unavailability = [];
  List<IncidentReport> incidents = [];
  Object? failWith;
  final started = <String>[];
  final ended = <String>[];
  final markedRead = <String>[];
  final reportedIncidents = <Map<String, Object?>>[];

  Future<T> _answer<T>(T value) async {
    if (failWith != null) throw failWith!;
    return value;
  }

  @override
  Future<List<ChildTransport>> myTransport() => _answer(children);

  @override
  Future<List<Trip>> myTrips({required DateTime from, required DateTime to}) =>
      _answer(trips);

  @override
  Future<Trip> createDriverTrip({
    required String routeId,
    String tripType = 'morning',
    DateTime? scheduledDate,
    String? vehicleId,
  }) async {
    return trips.isNotEmpty ? trips.first : Trip.fromJson(const {
      'id': 'trip-new-1',
      'scheduled_date': '2026-11-16',
      'trip_type': 'morning',
      'status': 'scheduled',
    });
  }

  @override
  Future<List<AppNotification>> notifications() => _answer(notificationList);

  @override
  Future<void> markRead(String id) async => markedRead.add(id);

  @override
  Future<void> startTrip(String tripId) async {
    if (failWith != null) throw failWith!;
    started.add(tripId);
  }

  @override
  Future<void> endTrip(String tripId) async {
    if (failWith != null) throw failWith!;
    ended.add(tripId);
  }

  @override
  Future<List<Unavailability>> myUnavailability() => _answer(unavailability);

  @override
  Future<List<IncidentReport>> myIncidents() => _answer(incidents);

  @override
  Future<void> reportIncident({
    required String category,
    required String severity,
    required String title,
    String? description,
    String? tripId,
  }) async {
    if (failWith != null) throw failWith!;
    reportedIncidents.add({
      'category': category,
      'severity': severity,
      'title': title,
    });
  }

  List<AttendanceRecord> attendanceRecords = [];
  List<DriverRouteOption> driverRoutes = [];
  List<DriverStudentOption> driverStudents = [];

  @override
  Future<List<AttendanceRecord>> getTripAttendance(String tripId) =>
      _answer(attendanceRecords);

  @override
  Future<AttendanceRecord> recordAttendance({
    required String tripId,
    required String studentId,
    required String status,
    String? notes,
  }) async {
    final record = AttendanceRecord(
      id: 'att-1',
      tripId: tripId,
      studentId: studentId,
      attendanceDate: '2026-11-15',
      status: status,
      markedAt: '2026-11-15T08:00:00Z',
      notes: notes,
    );
    return _answer(record);
  }

  @override
  Future<void> assignStudentStop({
    required String studentId,
    required String routeId,
    required double latitude,
    required double longitude,
    String? stopName,
    int radiusM = 500,
  }) async {}

  @override
  Future<List<DriverRouteOption>> getDriverRoutes() => _answer(driverRoutes);

  @override
  Future<List<DriverStudentOption>> getDriverStudents([String? vehicleId]) =>
      _answer(driverStudents);

  List<Vehicle> driverVehicleList = [];
  DriverParentLookupResult driverParentLookup = const DriverParentLookupResult(found: false);
  List<DriverTransferCandidate> driverTransferCandidates = [];
  List<DriverRosterChangeItem> driverRosterChanges = [];

  @override
  Future<List<Vehicle>> driverVehicles() => _answer(driverVehicleList);

  @override
  Future<DriverParentLookupResult> lookupDriverParentByPhone(String phone) =>
      _answer(driverParentLookup);

  @override
  Future<void> driverEnrollStudents({
    String? vehicleId,
    String? routeId,
    String? pickupStopId,
    String? dropoffStopId,
    String? existingParentId,
    String? parentFullName,
    String? parentEmail,
    String? parentPhone,
    String? parentAlternatePhone,
    String? parentAddress,
    String? parentEmergencyContactName,
    String? parentEmergencyContactPhone,
    String? parentNotes,
    required List<Map<String, dynamic>> children,
    String? note,
  }) async {
    if (failWith != null) throw failWith!;
  }

  @override
  Future<List<DriverTransferCandidate>> searchDriverTransferCandidates(
    String search, {
    String? vehicleId,
  }) => _answer(driverTransferCandidates);

  @override
  Future<void> driverTransferStudent({
    required String studentId,
    String? vehicleId,
    String? routeId,
    String? pickupStopId,
    String? dropoffStopId,
    String? note,
  }) async {
    if (failWith != null) throw failWith!;
  }

  @override
  Future<void> driverRemoveStudent(String studentId, {String? note}) async {
    if (failWith != null) throw failWith!;
  }

  @override
  Future<List<DriverRosterChangeItem>> myDriverRosterChanges() =>
      _answer(driverRosterChanges);
}

class _FakeAuthRepository extends AuthRepository {
  _FakeAuthRepository() : super(ApiClient());

  @override
  Future<UserProfile> profile() async {
    return const UserProfile(
      fullName: 'Test Person',
      email: null,
      phone: '+252610000000',
      role: 'parent',
    );
  }

  @override
  Future<List<ActiveSession>> listSessions() async => [];

  @override
  Future<void> revokeSession(String sessionId) async {}
}

/// The organization admin's reads, answered from memory.
class FakeAdminRepository extends AdminRepository {
  FakeAdminRepository() : super(ApiClient());

  AdminOverview overviewData = const AdminOverview(
    vehicles: 0,
    onlineNow: 0,
    tripsInProgress: 0,
    students: 0,
    drivers: 0,
    routes: 0,
  );
  DailyBoard board = const DailyBoard(
    closures: [],
    vehicles: [],
    uncoveredTrips: 0,
  );
  List<SafetyAlert> alerts = [];
  List<AdminVehicle> vehicleList = [];
  FleetOnline online = const FleetOnline(vehicles: [], totalOnline: 0);
  Object? failWith;

  Future<T> _answer<T>(T value) async {
    if (failWith != null) throw failWith!;
    return value;
  }

  @override
  Future<AdminOverview> overview() => _answer(overviewData);

  @override
  Future<DailyBoard> dailyBoard(DateTime day) => _answer(board);

  @override
  Future<List<SafetyAlert>> activeAlerts() => _answer(alerts);

  @override
  Future<List<AdminVehicle>> vehicles() => _answer(vehicleList);

  @override
  Future<FleetOnline> fleetOnline() => _answer(online);

  List<AdminDriver> driverList = [];
  List<AdminParent> parentList = [];
  List<AdminStudent> studentList = [];
  List<AdminDevice> deviceList = [];
  List<AdminRoute> routeList = [];
  List<BoardTrip> tripList = [];

  @override
  Future<List<AdminDriver>> drivers() => _answer(driverList);

  @override
  Future<List<AdminParent>> parents() => _answer(parentList);

  @override
  Future<List<AdminStudent>> students() => _answer(studentList);

  @override
  Future<List<AdminDevice>> devices() => _answer(deviceList);

  @override
  Future<List<AdminRoute>> routes() => _answer(routeList);

  @override
  Future<List<BoardTrip>> trips() => _answer(tripList);

  AdminFinanceSummary financeSummaryData = const AdminFinanceSummary(
    billedAmount: '0.00',
    collectedAmount: '0.00',
    outstandingAmount: '0.00',
    invoiceCount: 0,
    paidInvoiceCount: 0,
    overdueInvoiceCount: 0,
    currency: 'USD',
  );
  List<AdminInvoice> invoiceList = [];
  List<AdminParentInvoice> parentInvoiceList = [];
  List<AdminTripItem> tripItemsList = [];
  List<AdminStaff> staffMembersList = [];

  @override
  Future<AdminFinanceSummary> financeSummary() => _answer(financeSummaryData);

  @override
  Future<List<AdminInvoice>> invoices({String? status}) => _answer(invoiceList);

  @override
  Future<List<AdminParentInvoice>> parentInvoices({
    String? period,
    String? status,
    String? vehicleId,
  }) =>
      _answer(parentInvoiceList);

  @override
  Future<List<AdminParentInvoice>> generateMonthlyParentInvoices(String period) =>
      _answer(parentInvoiceList);

  @override
  Future<void> recordParentPayment({
    required String invoiceId,
    required double amount,
    required String method,
    String? reference,
    String? notes,
    String? idempotencyKey,
  }) async {}

  @override
  Future<OnlineVehiclePosition?> getLatestVehiclePosition(String vehicleId) async => null;

  @override
  Future<Map<String, dynamic>> requestLiveVideo({
    required String deviceId,
    required String cameraId,
    String streamType = 'sub',
  }) async =>
      {'id': 'session-1', 'stream_url': 'ws://fake/stream'};

  @override
  Future<Map<String, dynamic>> requestIntercom({
    required String deviceId,
    required String cameraId,
  }) async =>
      {
        'id': 'session-intercom-1',
        'stream_url': 'ws://fake/intercom-downlink',
        'uplink_url': 'ws://fake/intercom-uplink',
      };

  @override
  Future<AdminDevice?> getVehicleActiveDevice(String vehicleId) async => null;

  @override
  Future<void> scheduleTrip({
    required String vehicleId,
    required String driverId,
    required String routeId,
    required String tripType,
    required String scheduledDate,
  }) async {}

  @override
  Future<List<AdminTripItem>> listTrips({String? status, String? search}) =>
      _answer(tripItemsList);

  @override
  Future<List<AdminStaff>> staffList() => _answer(staffMembersList);

  AdminAttendanceReport attendanceReportData = const AdminAttendanceReport(
    records: [],
    summary: AdminAttendanceSummary(total: 0, present: 0, absent: 0, rate: 0.0),
  );

  @override
  Future<AdminAttendanceReport> attendanceReport({
    String? vehicleId,
    String? studentId,
    String? routeId,
    String? date,
    String? status,
  }) =>
      _answer(attendanceReportData);

  List<AdminStop> routeStopsList = [];
  final resolvedAlertIds = <String>[];
  final falseAlarmAlertIds = <String>[];
  final acknowledgedAlertIds = <String>[];
  final bulkBusPaymentRequests = <Map<String, dynamic>>[];

  @override
  Future<List<AdminStop>> routeStops(String routeId) =>
      _answer(routeStopsList);

  @override
  Future<void> acknowledgeSafetyAlert(String alertId) async {
    if (failWith != null) throw failWith!;
    acknowledgedAlertIds.add(alertId);
  }

  @override
  Future<void> resolveSafetyAlert(String alertId, {String? notes}) async {
    if (failWith != null) throw failWith!;
    resolvedAlertIds.add(alertId);
  }

  @override
  Future<void> markSafetyAlertFalseAlarm(String alertId, {String? notes}) async {
    if (failWith != null) throw failWith!;
    falseAlarmAlertIds.add(alertId);
  }

  @override
  Future<Map<String, dynamic>> bulkRecordBusPayments({
    required String vehicleId,
    required String method,
    String? period,
    String? reference,
    String? notes,
    String? idempotencyKey,
  }) async {
    if (failWith != null) throw failWith!;
    bulkBusPaymentRequests.add({
      'vehicle_id': vehicleId,
      'method': method,
      'period': period,
      'reference': reference,
      'notes': notes,
    });
    return {
      'vehicle_id': vehicleId,
      'period': period ?? '2026-11',
      'paid_count': 2,
      'total_amount': '80.00',
      'currency': 'USD',
    };
  }
}

class _FixedThemeMode extends ThemeModeController {
  _FixedThemeMode(ThemeMode mode) {
    state = mode;
  }

  @override
  Future<void> set(ThemeMode mode) async => state = mode;
}

const offline = ApiException.network();

/// Pumps [home] signed in as [role], in English unless [somali], on top of [repository].
Widget testApp(
  Widget home, {
  required FakeRepository repository,
  String role = 'parent',
  bool somali = false,
  bool videoAccess = false,
  FakeAdminRepository? admin,
  bool dark = false,
}) {
  return ProviderScope(
    overrides: [
      repositoryProvider.overrideWithValue(repository),
      if (admin != null) adminRepositoryProvider.overrideWithValue(admin),
      themeModeProvider.overrideWith(
        (ref) => _FixedThemeMode(dark ? ThemeMode.dark : ThemeMode.light),
      ),
      authRepositoryProvider.overrideWithValue(_FakeAuthRepository()),
      languageProvider.overrideWith((ref) => somali ? 'so' : 'en'),
      pushServiceProvider.overrideWithValue(const NoPushService()),
      principalProvider.overrideWithValue(
        Principal(userId: 'user-1', role: role, organizationId: 'org-1'),
      ),
      myIdentityProvider.overrideWith(
        (ref) async => MeIdentity(
          userId: 'user-1',
          role: role,
          organizationId: 'org-1',
          parentId: null,
          driverId: null,
          hasVideoLiveAccess: videoAccess,
          hasVideoPlaybackAccess: false,
        ),
      ),
    ],
    child: Consumer(
      builder: (context, ref, _) => MaterialApp(
        theme: raadTheme(Brightness.light),
        darkTheme: raadTheme(Brightness.dark),
        themeMode: ref.watch(themeModeProvider),
        home: home,
      ),
    ),
  );
}

DateTime get today {
  final now = DateTime.now();
  return DateTime(now.year, now.month, now.day);
}

Trip trip({
  String id = 'trip-1',
  String status = 'scheduled',
  String type = 'morning',
  DateTime? day,
  String? cancelledReason,
  bool isCover = false,
  List<String> students = const ['s1'],
}) {
  return Trip(
    id: id,
    tripType: type,
    status: status,
    scheduledDate: day ?? today,
    plannedDeparture: '06:30:00',
    cancelledReason: cancelledReason,
    routeId: 'route-1',
    routeName: 'North',
    vehicle: const Vehicle(id: 'veh-1', plateNo: 'AB-1234', label: 'Bus 1'),
    isCover: isCover,
    studentIds: students,
  );
}

ChildTransport child({
  String id = 's1',
  String name = 'Amina',
  bool assigned = true,
  bool onTrip = false,
}) {
  return ChildTransport(
    studentId: id,
    fullName: name,
    status: 'active',
    hasAssignment: assigned,
    routeName: assigned ? 'North' : null,
    pickupStop: assigned
        ? const Stop(
            id: 'stop-1',
            name: 'Bakaaraha',
            latitude: 2.04,
            longitude: 45.31,
          )
        : null,
    dropoffStop: assigned
        ? const Stop(
            id: 'stop-9',
            name: 'School gate',
            latitude: 2.05,
            longitude: 45.33,
          )
        : null,
    vehicle: assigned
        ? const Vehicle(id: 'veh-1', plateNo: 'AB-1234', label: 'Bus 1')
        : null,
    currentTripId: onTrip ? 'trip-1' : null,
    currentTripType: onTrip ? 'morning' : null,
  );
}
