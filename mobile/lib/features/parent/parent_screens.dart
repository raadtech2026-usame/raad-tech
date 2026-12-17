import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/data/models.dart';
import '../../core/data/repository.dart';
import '../../core/l10n/strings.dart';
import '../../core/util/format.dart';
import '../../shared/widgets.dart';
import '../common/notifications_screen.dart';
import '../common/profile_screen.dart';
import '../video/video_providers.dart';
import '../video/video_watch_screen.dart';
import 'choose_stop_sheet.dart';
import 'live_tracking_screen.dart';
import 'parent_finance_screen.dart';

/// The Parent experience: Home (All Children & Buses), Finance, History, Notifications, Profile.
class ParentShell extends ConsumerStatefulWidget {
  const ParentShell({super.key});

  @override
  ConsumerState<ParentShell> createState() => _ParentShellState();
}

class _ParentShellState extends ConsumerState<ParentShell> {
  int _index = 0;

  /// A bus notification opens the tracking screen of the child who rides that bus.
  void _openFromNotification(AppNotification notification) {
    final children =
        ref.read(myTransportProvider).valueOrNull ?? const <ChildTransport>[];
    final onTrip = children
        .where((c) => c.vehicle != null && c.isOnTrip)
        .toList();
    if (onTrip.isEmpty) return;
    final match = onTrip.firstWhere(
      (c) =>
          c.currentTripId == notification.tripId ||
          c.vehicle!.id == notification.vehicleId,
      orElse: () => onTrip.first,
    );
    Navigator.of(context).push(
      MaterialPageRoute<void>(builder: (_) => LiveTrackingScreen(child: match)),
    );
  }

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(stringsProvider);
    ref.watch(notificationsLiveProvider);
    final unread = ref.watch(unreadCountProvider);

    final pages = [
      ParentHomeScreen(
        onOpenFinance: () => setState(() => _index = 1),
      ),
      const ParentFinanceScreen(),
      const ParentHistoryScreen(),
      NotificationsScreen(
        splitByKind: true,
        onOpenTransport: _openFromNotification,
      ),
      ProfileScreen(title: s.profile),
    ];

    return Scaffold(
      body: IndexedStack(index: _index, children: pages),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _index,
        onDestinationSelected: (index) => setState(() => _index = index),
        destinations: [
          NavigationDestination(
            icon: const Icon(Icons.home_rounded),
            label: s.navHome,
          ),
          NavigationDestination(
            icon: const Icon(Icons.account_balance_wallet_rounded),
            label: s.navFinance,
          ),
          NavigationDestination(
            icon: const Icon(Icons.history_rounded),
            label: s.navHistory,
          ),
          NavigationDestination(
            icon: Badge(
              isLabelVisible: unread > 0,
              label: Text('$unread'),
              child: const Icon(Icons.notifications_rounded),
            ),
            label: s.navNotifications,
          ),
          NavigationDestination(
            icon: const Icon(Icons.person_rounded),
            label: s.navProfile,
          ),
        ],
      ),
    );
  }
}

ChildTransport? _selected(List<ChildTransport> children, String? selectedId) {
  if (children.isEmpty) return null;
  return children.firstWhere(
    (c) => c.studentId == selectedId,
    orElse: () => children.first,
  );
}

/// Home: who, which bus, where it is now, which stop, what happened last.
class ParentHomeScreen extends ConsumerWidget {
  final VoidCallback? onOpenFinance;

  const ParentHomeScreen({super.key, this.onOpenFinance});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = ref.watch(stringsProvider);
    final transport = ref.watch(myTransportProvider);

    void refresh() {
      ref.invalidate(myTransportProvider);
      ref.invalidate(parentTripsProvider);
      ref.invalidate(parentInvoicesProvider);
      ref.invalidate(notificationsProvider);
    }

    return Scaffold(
      appBar: AppBar(title: Text(s.myChildren)),
      body: AsyncBody<List<ChildTransport>>(
        value: transport,
        onRetry: refresh,
        builder: (children) {
          if (children.isEmpty) {
            return EmptyView(
              icon: Icons.child_care_rounded,
              message: s.noChildren,
            );
          }
          // Children on the same bus share one card: they ride together, so there is nothing to
          // choose between. Each child keeps their own stop and their own actions below it.
          final groups = <String, List<ChildTransport>>{};
          for (final c in children) {
            groups.putIfAbsent(c.vehicle?.id ?? '', () => []).add(c);
          }
          return RefreshIndicator(
            onRefresh: () async => refresh(),
            child: ListView(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
              children: [
                for (final group in groups.values) ...[
                  _BusGroupCard(children: group),
                  SectionTitle(s.myChildren),
                  for (final c in group) _ChildCard(child: c),
                  if (group.any((c) => c.hasAssignment)) ...[
                    SectionTitle(s.todaysTrips),
                    _TodayTrips(children: group),
                  ],
                ],
                const SizedBox(height: 8),
                _ParentFinanceQuickCard(onTap: onOpenFinance),
                SectionTitle(s.latestNotification),
                const _LatestNotification(),
                const _VideoEntry(),
              ],
            ),
          );
        },
      ),
    );
  }
}

/// The bus the children ride: which one, which route, whether it is on a trip, and the way to
/// follow it. Never offers a choice between children.
class _BusGroupCard extends ConsumerWidget {
  final List<ChildTransport> children;
  const _BusGroupCard({required this.children});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = ref.watch(stringsProvider);
    final first = children.firstWhere(
      (c) => c.hasAssignment,
      orElse: () => children.first,
    );
    final onTrip = children.where((c) => c.isOnTrip && c.vehicle != null).toList();
    final vehicle = first.vehicle;
    return Container(
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(24),
        gradient: const LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [Color(0xFF2F74FF), Color(0xFF123C9E)],
        ),
        boxShadow: [
          BoxShadow(
            color: const Color(0xFF1E63FF).withValues(alpha: 0.28),
            blurRadius: 22,
            offset: const Offset(0, 10),
          ),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: 46,
                height: 46,
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.18),
                  borderRadius: BorderRadius.circular(14),
                ),
                child: const Icon(Icons.directions_bus_rounded, color: Colors.white),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      vehicle?.displayName ?? s.noBusYet,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        color: Colors.white,
                        fontSize: 19,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                    if (first.routeName != null)
                      Text(
                        first.routeName!,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(color: Color(0xFFD6E2FF), fontSize: 13),
                      ),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                decoration: BoxDecoration(
                  color: onTrip.isNotEmpty
                      ? RaadColors.green
                      : Colors.white.withValues(alpha: 0.2),
                  borderRadius: BorderRadius.circular(20),
                ),
                child: Text(
                  onTrip.isNotEmpty ? s.tripStatus('in_progress') : s.noTripNow,
                  style: const TextStyle(
                    color: Colors.white,
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 16),
          if (onTrip.isNotEmpty)
            SizedBox(
              width: double.infinity,
              child: FilledButton.icon(
                style: FilledButton.styleFrom(
                  backgroundColor: Colors.white,
                  foregroundColor: const Color(0xFF123C9E),
                ),
                onPressed: () => Navigator.of(context).push(
                  MaterialPageRoute<void>(
                    builder: (_) => LiveTrackingScreen(child: onTrip.first),
                  ),
                ),
                icon: const Icon(Icons.map_rounded),
                label: Text(s.trackBus),
              ),
            )
          else
            Text(
              s.trackingOnlyOnTrip,
              style: const TextStyle(color: Color(0xFFD6E2FF), fontSize: 13),
            ),
        ],
      ),
    );
  }
}

class _ChildCard extends ConsumerWidget {
  final ChildTransport child;
  const _ChildCard({required this.child});

  void _openAbsenceDialog(BuildContext context, WidgetRef ref) {
    final s = ref.read(stringsProvider);
    final reasonController = TextEditingController();
    bool isSubmitting = false;

    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (ctx) {
        return StatefulBuilder(
          builder: (context, setModalState) {
            return Padding(
              padding: EdgeInsets.only(
                left: 20,
                right: 20,
                top: 20,
                bottom: MediaQuery.of(context).viewInsets.bottom + 24,
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Container(
                        padding: const EdgeInsets.all(8),
                        decoration: BoxDecoration(
                          color: RaadColors.amber.withValues(alpha: 0.15),
                          borderRadius: BorderRadius.circular(10),
                        ),
                        child: const Icon(
                          Icons.do_not_disturb_on_rounded,
                          color: RaadColors.amber,
                          size: 24,
                        ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Text(
                          '${s.reportAbsence}: ${child.fullName}',
                          style: const TextStyle(
                            fontSize: 16.5,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  Text(
                    s.absenceExplain,
                    style: TextStyle(fontSize: 13, color: context.muted),
                  ),
                  const SizedBox(height: 16),
                  TextField(
                    controller: reasonController,
                    decoration: InputDecoration(
                      labelText: s.absenceReasonHint,
                      hintText: s.absenceReasonExample,
                      border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(12),
                      ),
                      prefixIcon: const Icon(Icons.edit_note_rounded),
                    ),
                  ),
                  const SizedBox(height: 20),
                  Row(
                    children: [
                      Expanded(
                        child: OutlinedButton(
                          onPressed: isSubmitting
                              ? null
                              : () => Navigator.of(context).pop(),
                          child: Text(s.cancel),
                        ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: FilledButton(
                          style: FilledButton.styleFrom(
                            backgroundColor: RaadColors.red,
                          ),
                          onPressed: isSubmitting
                              ? null
                              : () async {
                                  setModalState(() => isSubmitting = true);
                                  try {
                                    final note = reasonController.text.trim();
                                    await ref
                                        .read(repositoryProvider)
                                        .reportStudentAbsence(
                                          child.studentId,
                                          notes: note.isEmpty
                                              ? s.absenceDefaultNote
                                              : note,
                                        );
                                    if (context.mounted) {
                                      Navigator.of(context).pop();
                                      showNotice(
                                        context,
                                        s.absenceSuccess,
                                      );
                                      ref.invalidate(myTransportProvider);
                                      ref.invalidate(parentTripsProvider);
                                    }
                                  } catch (e) {
                                    setModalState(() => isSubmitting = false);
                                    if (context.mounted) {
                                      showNotice(
                                        context,
                                        errorMessage(e, s),
                                        isError: true,
                                      );
                                    }
                                  }
                                },
                          child: isSubmitting
                              ? const SizedBox(
                                  width: 18,
                                  height: 18,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2,
                                    color: Colors.white,
                                  ),
                                )
                              : Text(s.absenceConfirm),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            );
          },
        );
      },
    );
  }

  Future<void> _changeStop(BuildContext context, WidgetRef ref) async {
    final saved = await showChooseStopSheet(
      context,
      studentId: child.studentId,
      childName: child.fullName,
    );
    if (saved) ref.invalidate(myTransportProvider);
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = ref.watch(stringsProvider);
    final stop = child.pickupStop;
    final initial = child.fullName.trim().isEmpty ? '?' : child.fullName.trim()[0].toUpperCase();
    return SectionCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              CircleAvatar(
                radius: 22,
                backgroundColor: RaadColors.blue.withValues(alpha: 0.12),
                child: Text(
                  initial,
                  style: const TextStyle(
                    color: RaadColors.blue,
                    fontWeight: FontWeight.w800,
                    fontSize: 18,
                  ),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      child.fullName,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w800),
                    ),
                    if (!child.hasAssignment)
                      Text(
                        s.noAssignment,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontSize: 13, color: RaadColors.amber),
                      ),
                  ],
                ),
              ),
            ],
          ),
          if (child.hasAssignment) ...[
            const SizedBox(height: 6),
            if (stop != null)
              InfoRow(
                icon: Icons.location_on_rounded,
                label: s.pickupStop,
                value: stop.name,
              ),
            if (child.dropoffStop != null)
              InfoRow(
                icon: Icons.flag_rounded,
                label: s.dropoffStop,
                value: child.dropoffStop!.name,
              ),
          ],
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: () => _changeStop(context, ref),
                  icon: const Icon(Icons.edit_location_alt_rounded, size: 18),
                  label: Text(
                    child.hasAssignment ? s.changeStop : s.chooseStopTitle,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              ),
              if (child.hasAssignment) ...[
                const SizedBox(width: 10),
                Expanded(
                  child: OutlinedButton.icon(
                    style: OutlinedButton.styleFrom(
                      foregroundColor: RaadColors.red,
                      side: BorderSide(color: RaadColors.red.withValues(alpha: 0.4)),
                    ),
                    onPressed: () => _openAbsenceDialog(context, ref),
                    icon: const Icon(Icons.do_not_disturb_on_rounded, size: 18),
                    label: Text(
                      s.reportAbsence,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                ),
              ],
            ],
          ),
        ],
      ),
    );
  }
}

class _ParentFinanceQuickCard extends ConsumerWidget {
  final VoidCallback? onTap;

  const _ParentFinanceQuickCard({this.onTap});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final finance = ref.watch(parentInvoicesProvider).valueOrNull;
    final s = ref.watch(stringsProvider);
    final hasBalance = finance?.hasOutstanding == true;
    final balance = finance?.balanceDue ?? '0.00';
    // "All paid" is only true when there was something to pay.
    final hasBills = finance != null && finance.invoices.isNotEmpty;

    return SectionCard(
      onTap: onTap,
      child: Row(
        children: [
          CircleAvatar(
            radius: 18,
            backgroundColor: hasBalance
                ? RaadColors.amber.withValues(alpha: 0.15)
                : RaadColors.green.withValues(alpha: 0.15),
            child: Icon(
              hasBalance
                  ? Icons.account_balance_wallet_rounded
                  : hasBills
                      ? Icons.check_circle_rounded
                      : Icons.receipt_long_outlined,
              color: hasBalance
                  ? RaadColors.amber
                  : hasBills
                      ? RaadColors.green
                      : context.muted,
              size: 20,
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  s.financeCardTitle,
                  style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 14),
                ),
                Text(
                  hasBalance
                      ? s.financeBalanceDue(balance)
                      : hasBills
                          ? s.financeAllPaid
                          : s.financeNoBillsYet,
                  style: TextStyle(
                    fontSize: 12,
                    color: hasBalance
                        ? RaadColors.red
                        : hasBills
                            ? RaadColors.green
                            : context.muted,
                  ),
                ),
              ],
            ),
          ),
          Icon(Icons.chevron_right_rounded, color: context.muted),
        ],
      ),
    );
  }
}

class _TodayTrips extends ConsumerWidget {
  final List<ChildTransport> children;
  const _TodayTrips({required this.children});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = ref.watch(stringsProvider);
    final trips = ref.watch(parentTripsProvider);
    return trips.when(
      loading: () =>
          const SectionCard(child: SizedBox(height: 40, child: LoadingView())),
      error: (error, _) => SectionCard(child: Text(errorMessage(error, s))),
      data: (all) {
        final today = dateOnly(DateTime.now());
        final mine = all
            .where(
              (t) =>
                  t.scheduledDate == today &&
                  children.any((c) => t.studentIds.contains(c.studentId)),
            )
            .toList();
        if (mine.isEmpty) return SectionCard(child: Text(s.noTripsToday));
        return Column(
          children: [
            for (final trip in mine)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: TripTile(trip: trip),
              ),
          ],
        );
      },
    );
  }
}

/// One trip as a row: period, time, status, and the reason when it was cancelled.
class TripTile extends ConsumerWidget {
  final Trip trip;
  final bool showDate;
  final VoidCallback? onTap;
  const TripTile({
    super.key,
    required this.trip,
    this.showDate = false,
    this.onTap,
  });

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = ref.watch(stringsProvider);
    final time = shortTime(trip.plannedDeparture);
    final title = [
      if (showDate) friendlyDay(trip.scheduledDate, s),
      s.tripType(trip.tripType),
      if (time != null) time,
    ].join(' · ');
    return SectionCard(
      onTap: onTap,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                trip.tripType == 'morning'
                    ? Icons.wb_sunny_rounded
                    : Icons.wb_twilight_rounded,
                color: RaadColors.amber,
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  title,
                  style: const TextStyle(
                    fontSize: 15.5,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
              if (trip.isCover) ...[
                StatusChip(label: s.coverBadge, color: RaadColors.amber),
                const SizedBox(width: 6),
              ],
              StatusChip(
                label: s.tripStatus(trip.status),
                color: tripStatusColor(trip.status),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            [
              if (trip.routeName != null) trip.routeName!,
              if (trip.vehicle != null) trip.vehicle!.displayName,
            ].join(' · '),
            style: TextStyle(color: context.muted),
          ),
          if (trip.isCancelled && trip.cancelledReason != null) ...[
            const SizedBox(height: 6),
            Text(
              '${s.cancelledReason}: ${trip.cancelledReason}',
              style: const TextStyle(
                color: RaadColors.red,
                fontWeight: FontWeight.w600,
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _LatestNotification extends ConsumerWidget {
  const _LatestNotification();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = ref.watch(stringsProvider);
    final list = ref.watch(notificationsProvider).valueOrNull;
    if (list == null) {
      return const SectionCard(
        child: SizedBox(height: 40, child: LoadingView()),
      );
    }
    final transport = list.where((n) => n.isTransport).toList();
    if (transport.isEmpty) return SectionCard(child: Text(s.noNotifications));
    final n = transport.first;
    return SectionCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            s.notificationTitle(n.type, n.kind, n.title),
            style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15.5),
          ),
          const SizedBox(height: 4),
          Text(s.notificationBody(n.type, n.kind) ?? n.body),
          const SizedBox(height: 6),
          Text(
            friendlyMoment(n.createdAt, s),
            style: TextStyle(fontSize: 12, color: context.muted),
          ),
        ],
      ),
    );
  }
}

/// Shown only to a parent the school has granted camera access (ADR-0026).
class _VideoEntry extends ConsumerWidget {
  const _VideoEntry();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = ref.watch(stringsProvider);
    final identity = ref.watch(myIdentityProvider).valueOrNull;
    if (identity == null || !identity.hasVideoLiveAccess) {
      return const SizedBox.shrink();
    }
    return Padding(
      padding: const EdgeInsets.only(top: 16),
      child: OutlinedButton.icon(
        style: OutlinedButton.styleFrom(minimumSize: const Size.fromHeight(48)),
        onPressed: () => Navigator.of(context).push(
          MaterialPageRoute<void>(builder: (_) => const VideoWatchScreen()),
        ),
        icon: const Icon(Icons.videocam_rounded),
        label: Text(s.watchVideo),
      ),
    );
  }
}

/// Trips of the children's bus, newest first.
class ParentHistoryScreen extends ConsumerWidget {
  const ParentHistoryScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = ref.watch(stringsProvider);
    final children =
        ref.watch(myTransportProvider).valueOrNull ?? const <ChildTransport>[];
    final child = _selected(children, ref.watch(selectedChildProvider));
    final trips = ref.watch(parentTripsProvider);
    void refresh() => ref.invalidate(parentTripsProvider);
    return Scaffold(
      appBar: AppBar(title: Text(s.historyTitle)),
      body: AsyncBody<List<Trip>>(
        value: trips,
        onRetry: refresh,
        builder: (all) {
          final today = dateOnly(DateTime.now());
          final past = all
              .where(
                (t) =>
                    !t.scheduledDate.isAfter(today) &&
                    (child == null || t.studentIds.contains(child.studentId)),
              )
              .toList()
              .reversed
              .toList();
          return RefreshIndicator(
            onRefresh: () async => refresh(),
            child: ListView(
              padding: const EdgeInsets.all(16),
              children: [
                if (children.length > 1 && child != null) ...[
                  _ChildSelector(children: children, selected: child),
                  const SizedBox(height: 12),
                ],
                Text(s.historyNote, style: TextStyle(color: context.muted)),
                const SizedBox(height: 12),
                if (past.isEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 48),
                    child: EmptyView(
                      icon: Icons.history_rounded,
                      message: s.noHistory,
                    ),
                  ),
                for (final trip in past)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: TripTile(trip: trip, showDate: true),
                  ),
              ],
            ),
          );
        },
      ),
    );
  }
}

/// Chooses whose trip history is listed (History is per child; the home screen is not).
class _ChildSelector extends ConsumerWidget {
  final List<ChildTransport> children;
  final ChildTransport selected;
  const _ChildSelector({required this.children, required this.selected});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return SizedBox(
      height: 48,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        itemCount: children.length,
        separatorBuilder: (_, __) => const SizedBox(width: 8),
        itemBuilder: (context, index) {
          final child = children[index];
          return ChoiceChip(
            label: Text(child.fullName),
            selected: child.studentId == selected.studentId,
            onSelected: (_) =>
                ref.read(selectedChildProvider.notifier).state = child.studentId,
          );
        },
      ),
    );
  }
}
