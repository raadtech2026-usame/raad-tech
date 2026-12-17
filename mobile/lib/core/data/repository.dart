import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../auth/auth_state.dart';
import '../l10n/strings.dart';
import '../network/api_client.dart';
import '../network/api_exception.dart';
import '../network/realtime_clients.dart';
import '../push/push_service.dart';
import '../util/format.dart';
import 'models.dart';

/// Every call the Parent and Driver screens make. All of them are self-scoped on the server:
/// none sends an id that says who the caller is.
class RaadRepository {
  final ApiClient _client;
  const RaadRepository(this._client);

  // ---- parent
  Future<List<ChildTransport>> myTransport() async {
    return (await _client.getList('/me/transport'))
        .map(ChildTransport.fromJson)
        .toList();
  }

  /// Latest known position of a bus the caller may see. The server answers 403/404 unless the
  /// caller's child rides it and it is on a trip; `null` means "no position yet".
  Future<TrackingPosition?> latestPosition(String vehicleId) async {
    final json = await _client.get('/tracking/vehicles/$vehicleId/latest');
    return json.isEmpty ? null : TrackingPosition.fromJson(json);
  }

  // ---- trips (both roles)
  Future<List<Trip>> myTrips({
    required DateTime from,
    required DateTime to,
  }) async {
    final path = '/me/trips?from=${isoDate(from)}&to=${isoDate(to)}';
    return (await _client.getList(path)).map(Trip.fromJson).toList();
  }

  Future<Trip> createDriverTrip({
    required String routeId,
    String tripType = 'morning',
    DateTime? scheduledDate,
    String? vehicleId,
  }) async {
    final body = <String, dynamic>{
      'route_id': routeId,
      'trip_type': tripType,
      if (scheduledDate != null) 'scheduled_date': isoDate(scheduledDate),
      if (vehicleId != null && vehicleId.isNotEmpty) 'vehicle_id': vehicleId,
    };
    final json = await _client.post('/me/trips', body: body);
    return Trip.fromJson(json);
  }

  // ---- driver
  Future<TripDetail> myTrip(String tripId) async {
    return TripDetail.fromJson(await _client.get('/me/trips/$tripId'));
  }

  Future<List<AttendanceRecord>> getTripAttendance(String tripId) async {
    return (await _client.getList('/me/trips/$tripId/attendance'))
        .map(AttendanceRecord.fromJson)
        .toList();
  }

  Future<AttendanceRecord> recordAttendance({
    required String tripId,
    required String studentId,
    required String status,
    String? notes,
  }) async {
    final json = await _client.post(
      '/me/trips/$tripId/attendance',
      body: {
        'student_id': studentId,
        'status': status,
        if (notes != null && notes.isNotEmpty) 'notes': notes,
      },
    );
    return AttendanceRecord.fromJson(json);
  }

  Future<void> assignStudentStop({
    required String studentId,
    required String routeId,
    required double latitude,
    required double longitude,
    String? stopName,
    int radiusM = 500,
  }) async {
    await _client.post(
      '/me/assign-student-stop',
      body: {
        'student_id': studentId,
        'route_id': routeId,
        'latitude': latitude,
        'longitude': longitude,
        if (stopName != null && stopName.isNotEmpty) 'stop_name': stopName,
        'geofence_radius_m': radiusM,
      },
    );
  }

  Future<List<DriverRouteOption>> getDriverRoutes() async {
    try {
      return (await _client.getList('/me/routes'))
          .map(DriverRouteOption.fromJson)
          .toList();
    } on ApiException catch (e) {
      if (e.statusCode == 404) {
        return const [];
      }
      rethrow;
    }
  }

  Future<List<DriverStudentOption>> getDriverStudents([String? vehicleId]) async {
    try {
      final query = (vehicleId != null && vehicleId.isNotEmpty)
          ? '?vehicle_id=${Uri.encodeComponent(vehicleId)}'
          : '';
      return (await _client.getList('/me/driver-students$query'))
          .map(DriverStudentOption.fromJson)
          .toList();
    } on ApiException catch (e) {
      if (e.statusCode == 404) {
        try {
          final query = (vehicleId != null && vehicleId.isNotEmpty)
              ? '?vehicle_id=${Uri.encodeComponent(vehicleId)}'
              : '';
          return (await _client.getList('/me/students$query'))
              .map(DriverStudentOption.fromJson)
              .toList();
        } catch (_) {
          return const [];
        }
      }
      rethrow;
    }
  }

  Future<DriverFinanceRoster> getDriverFinanceRoster([String? vehicleId]) async {
    final query = (vehicleId != null && vehicleId.isNotEmpty)
        ? '?vehicle_id=${Uri.encodeComponent(vehicleId)}'
        : '';
    final json = await _client.get('/school-finance/driver-roster$query');
    return DriverFinanceRoster.fromJson(json);
  }

  Future<DriverFinanceStudent> setDriverStudentPaid({
    required String studentId,
    required String vehicleId,
    required bool paid,
  }) async {
    final json = await _client.put(
      '/school-finance/driver-roster/$studentId/paid',
      body: {'vehicle_id': vehicleId, 'paid': paid},
    );
    return DriverFinanceStudent.fromJson(json);
  }

  Future<void> startTrip(String tripId) => _client.post('/trips/$tripId/start');

  Future<void> endTrip(String tripId) => _client.post('/trips/$tripId/end');

  Future<List<BusCrew>> myCrew() async {
    return (await _client.getList('/me/crew')).map(BusCrew.fromJson).toList();
  }

  Future<MyDocuments> myDocuments() async {
    return MyDocuments.fromJson(await _client.get('/me/documents'));
  }

  Future<List<Unavailability>> myUnavailability() async {
    return (await _client.getList('/me/unavailability'))
        .map(Unavailability.fromJson)
        .toList();
  }

  Future<void> reportUnavailability({
    required DateTime startsOn,
    required DateTime endsOn,
    required String reason,
    String? note,
  }) {
    return _client.post(
      '/me/unavailability',
      body: {
        'starts_on': isoDate(startsOn),
        'ends_on': isoDate(endsOn),
        'reason': reason,
        if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
      },
    );
  }

  Future<void> withdrawUnavailability(String id) =>
      _client.delete('/me/unavailability/$id');

  Future<List<IncidentReport>> myIncidents() async {
    return (await _client.getList('/me/incidents'))
        .map(IncidentReport.fromJson)
        .toList();
  }

  Future<void> reportIncident({
    required String category,
    required String severity,
    required String title,
    String? description,
    String? tripId,
  }) {
    return _client.post(
      '/me/incidents',
      body: {
        'category': category,
        'severity': severity,
        'title': title.trim(),
        if (description != null && description.trim().isNotEmpty)
          'description': description.trim(),
        if (tripId != null) 'trip_id': tripId,
      },
    );
  }

  // ---- notifications (both roles; the server returns only the caller's own)
  Future<List<AppNotification>> notifications() async {
    final json = await _client.get('/notifications?limit=50');
    return [
      for (final item in (json['data'] as List? ?? const []))
        if (item is Map<String, dynamic>) AppNotification.fromJson(item),
    ];
  }

  Future<void> markRead(String id) => _client.post('/notifications/$id/read');

  // ---- parent: where the child is picked up (ADR-0067)
  Future<Map<String, dynamic>> studentStopOptions(String studentId) =>
      _client.get('/me/students/$studentId/stop-options');

  Future<void> chooseStudentStop(
    String studentId, {
    String? stopId,
    String? routeId,
    double? latitude,
    double? longitude,
  }) async {
    await _client.put(
      '/me/students/$studentId/stop',
      body: {
        if (stopId != null) 'stop_id': stopId,
        if (routeId != null) 'route_id': routeId,
        if (latitude != null) 'latitude': latitude,
        if (longitude != null) 'longitude': longitude,
      },
    );
  }

  Future<List<Map<String, dynamic>>> studentRouteStops(String studentId) async {
    return (await _client.getList('/me/students/$studentId/route-stops'))
        .cast<Map<String, dynamic>>();
  }

  // ---- driver: plan several days at once (ADR-0067)
  /// `{created: [...], skipped: [{date, trip_type, reason}]}`
  Future<Map<String, dynamic>> planDriverWeek({
    required String routeId,
    required List<DateTime> days,
    required List<String> tripTypes,
  }) =>
      _client.post(
        '/me/trips/plan',
        body: {
          'route_id': routeId,
          'days': [for (final d in days) isoDate(d)],
          'trip_types': tripTypes,
        },
      );

  // ---- parent self-service absence & finance
  Future<void> reportStudentAbsence(
    String studentId, {
    String? tripId,
    DateTime? date,
    String? notes,
  }) {
    return _client.post(
      '/me/students/$studentId/absence',
      body: {
        if (tripId != null) 'trip_id': tripId,
        if (date != null) 'attendance_date': isoDate(date),
        if (notes != null && notes.trim().isNotEmpty) 'notes': notes.trim(),
      },
    );
  }

  Future<ParentFinanceSummary> myInvoices() async {
    final json = await _client.get('/me/invoices');
    return ParentFinanceSummary.fromJson(json);
  }

  // ---- driver bus student management
  Future<List<Vehicle>> driverVehicles() async {
    return (await _client.getList('/me/driver-vehicles'))
        .map((j) => Vehicle.fromJson(j))
        .whereType<Vehicle>()
        .toList();
  }

  Future<List<Vehicle>> driverTransferTargetVehicles() async {
    return (await _client.getList('/me/driver-transfer-target-vehicles'))
        .map((j) => Vehicle.fromJson(j))
        .whereType<Vehicle>()
        .toList();
  }

  Future<DriverParentLookupResult> lookupDriverParentByPhone(String phone) async {
    final json = await _client.get(
      '/me/driver-parents/lookup?phone=${Uri.encodeComponent(phone)}',
    );
    return DriverParentLookupResult.fromJson(json);
  }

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
    await _client.post(
      '/me/driver-students',
      body: {
        if (vehicleId != null && vehicleId.isNotEmpty) 'vehicle_id': vehicleId,
        if (routeId != null && routeId.isNotEmpty) 'route_id': routeId,
        if (pickupStopId != null && pickupStopId.isNotEmpty) 'pickup_stop_id': pickupStopId,
        if (dropoffStopId != null && dropoffStopId.isNotEmpty) 'dropoff_stop_id': dropoffStopId,
        if (existingParentId != null && existingParentId.isNotEmpty)
          'existing_parent_id': existingParentId,
        if (parentFullName != null && parentFullName.trim().isNotEmpty)
          'parent_full_name': parentFullName.trim(),
        if (parentEmail != null && parentEmail.trim().isNotEmpty)
          'parent_email': parentEmail.trim(),
        if (parentPhone != null && parentPhone.trim().isNotEmpty)
          'parent_phone': parentPhone.trim(),
        if (parentAlternatePhone != null && parentAlternatePhone.trim().isNotEmpty)
          'parent_alternate_phone': parentAlternatePhone.trim(),
        if (parentAddress != null && parentAddress.trim().isNotEmpty)
          'parent_address': parentAddress.trim(),
        if (parentEmergencyContactName != null && parentEmergencyContactName.trim().isNotEmpty)
          'parent_emergency_contact_name': parentEmergencyContactName.trim(),
        if (parentEmergencyContactPhone != null && parentEmergencyContactPhone.trim().isNotEmpty)
          'parent_emergency_contact_phone': parentEmergencyContactPhone.trim(),
        if (parentNotes != null && parentNotes.trim().isNotEmpty)
          'parent_notes': parentNotes.trim(),
        'children': children,
        if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
      },
    );
  }

  Future<List<DriverTransferCandidate>> searchDriverTransferCandidates(
    String search, {
    String? vehicleId,
  }) async {
    final query = StringBuffer('search=${Uri.encodeComponent(search)}');
    if (vehicleId != null && vehicleId.isNotEmpty) {
      query.write('&vehicle_id=${Uri.encodeComponent(vehicleId)}');
    }
    return (await _client.getList('/me/driver-students/transfer-candidates?$query'))
        .map(DriverTransferCandidate.fromJson)
        .toList();
  }

  Future<void> driverTransferStudent({
    required String studentId,
    String? vehicleId,
    String? routeId,
    String? pickupStopId,
    String? dropoffStopId,
    String? note,
  }) async {
    await _client.post(
      '/me/driver-students/transfer',
      body: {
        'student_id': studentId,
        if (vehicleId != null && vehicleId.isNotEmpty) 'vehicle_id': vehicleId,
        if (routeId != null && routeId.isNotEmpty) 'route_id': routeId,
        if (pickupStopId != null && pickupStopId.isNotEmpty) 'pickup_stop_id': pickupStopId,
        if (dropoffStopId != null && dropoffStopId.isNotEmpty) 'dropoff_stop_id': dropoffStopId,
        if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
      },
    );
  }

  Future<void> driverRemoveStudent(String studentId, {String? note}) async {
    await _client.post(
      '/me/driver-students/$studentId/remove',
      body: {
        if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
      },
    );
  }

  Future<List<DriverRosterChangeItem>> myDriverRosterChanges() async {
    return (await _client.getList('/me/driver-roster-changes'))
        .map(DriverRosterChangeItem.fromJson)
        .toList();
  }
}

final repositoryProvider = Provider<RaadRepository>((ref) {
  return RaadRepository(ref.watch(apiClientProvider));
});

// ---- parent state

/// Where a child's bus passes: shared stops in order, plus the child's own pickup.
final childRouteStopsProvider = FutureProvider.autoDispose
    .family<List<Map<String, dynamic>>, String>(
  (ref, studentId) => ref.watch(repositoryProvider).studentRouteStops(studentId),
);

final myTransportProvider = FutureProvider.autoDispose<List<ChildTransport>>((
  ref,
) {
  ref.watch(principalProvider);
  return ref.watch(repositoryProvider).myTransport();
});

final parentInvoicesProvider =
    FutureProvider.autoDispose<ParentFinanceSummary>((ref) {
  ref.watch(principalProvider);
  return ref.watch(repositoryProvider).myInvoices();
});

/// The child whose transport the Parent home shows. Null means "the first one".
final selectedChildProvider = StateProvider<String?>((ref) => null);

/// Trips of the parent's children: 30 days back to 7 days ahead.
final parentTripsProvider = FutureProvider.autoDispose<List<Trip>>((ref) {
  ref.watch(principalProvider);
  final today = dateOnly(DateTime.now());
  return ref
      .watch(repositoryProvider)
      .myTrips(
        from: today.subtract(const Duration(days: 30)),
        to: today.add(const Duration(days: 7)),
      );
});

// ---- driver state

/// The driver's trips: 30 days back to 14 days ahead.
final driverTripsProvider = FutureProvider.autoDispose<List<Trip>>((ref) {
  ref.watch(principalProvider);
  final today = dateOnly(DateTime.now());
  return ref
      .watch(repositoryProvider)
      .myTrips(
        from: today.subtract(const Duration(days: 30)),
        to: today.add(const Duration(days: 14)),
      );
});

final tripDetailProvider = FutureProvider.autoDispose
    .family<TripDetail, String>((ref, id) {
      return ref.watch(repositoryProvider).myTrip(id);
    });

final myCrewProvider = FutureProvider.autoDispose<List<BusCrew>>((ref) {
  return ref.watch(repositoryProvider).myCrew();
});

final myDocumentsProvider = FutureProvider.autoDispose<MyDocuments>((ref) {
  return ref.watch(repositoryProvider).myDocuments();
});

final myUnavailabilityProvider =
    FutureProvider.autoDispose<List<Unavailability>>((ref) {
      return ref.watch(repositoryProvider).myUnavailability();
    });

final myIncidentsProvider = FutureProvider.autoDispose<List<IncidentReport>>((
  ref,
) {
  return ref.watch(repositoryProvider).myIncidents();
});

// ---- notifications

final notificationsProvider = FutureProvider<List<AppNotification>>((ref) {
  ref.watch(principalProvider);
  return ref.watch(repositoryProvider).notifications();
});

final unreadCountProvider = Provider<int>((ref) {
  final list =
      ref.watch(notificationsProvider).valueOrNull ?? const <AppNotification>[];
  return list.where((n) => !n.isRead).length;
});

/// Keeps `/ws/notifications` open while someone is signed in and re-reads the list when the
/// server signals a new notification. Watch it from the signed-in shell.
final notificationsLiveProvider = Provider.autoDispose<void>((ref) {
  final token = ref.watch(apiClientProvider).accessToken;
  if (ref.watch(principalProvider) == null || token == null) return;
  final socket = NotificationsSocket()..connect(token);
  final subscription = socket.arrivals.listen((_) async {
    ref.invalidate(notificationsProvider);
    try {
      final list = await ref.read(repositoryProvider).notifications();
      if (list.isNotEmpty) {
        final latest = list.first;
        if (!latest.isRead) {
          final s = ref.read(stringsProvider);
          final title = s.notificationTitle(latest.type, latest.kind, latest.title);
          final body = s.notificationBody(latest.type, latest.kind) ?? latest.body;
          ref.read(pushServiceProvider).showLocalAlert(
            title: title,
            body: body,
            data: {
              if (latest.tripId != null) 'trip_id': latest.tripId!,
              if (latest.vehicleId != null) 'vehicle_id': latest.vehicleId!,
              'type': latest.type,
              if (latest.kind != null) 'kind': latest.kind!,
            },
          );
        }
      }
    } catch (_) {}
  });
  ref.onDispose(() {
    subscription.cancel();
    socket.dispose();
  });
});

final tripAttendanceProvider =
    FutureProvider.autoDispose.family<List<AttendanceRecord>, String>(
  (ref, tripId) => ref.watch(repositoryProvider).getTripAttendance(tripId),
);

final driverRoutesProvider = FutureProvider.autoDispose<List<DriverRouteOption>>(
  (ref) => ref.watch(repositoryProvider).getDriverRoutes(),
);

final driverStudentsProvider = FutureProvider.autoDispose<List<DriverStudentOption>>(
  (ref) => ref.watch(repositoryProvider).getDriverStudents(),
);

final driverFinanceProvider =
    FutureProvider.autoDispose.family<DriverFinanceRoster, String?>(
  (ref, vehicleId) =>
      ref.watch(repositoryProvider).getDriverFinanceRoster(vehicleId),
);

final driverVehiclesProvider = FutureProvider.autoDispose<List<Vehicle>>(
  (ref) => ref.watch(repositoryProvider).driverVehicles(),
);

final driverRosterChangesProvider =
    FutureProvider.autoDispose<List<DriverRosterChangeItem>>(
  (ref) => ref.watch(repositoryProvider).myDriverRosterChanges(),
);
