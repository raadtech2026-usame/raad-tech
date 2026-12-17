import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/data/models.dart';
import '../../core/data/repository.dart';
import '../../core/l10n/strings.dart';
import '../../shared/widgets.dart';

/// Plan several days of trips in one go (ADR-0067 §3). The server judges every day and run under
/// the office's own rules and says which ones it left out and why.
Future<void> showPlanWeekSheet(BuildContext context) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    builder: (_) => const _PlanWeekSheet(),
  );
}

class _PlanWeekSheet extends ConsumerStatefulWidget {
  const _PlanWeekSheet();

  @override
  ConsumerState<_PlanWeekSheet> createState() => _PlanWeekSheetState();
}

class _PlanWeekSheetState extends ConsumerState<_PlanWeekSheet> {
  late final List<DateTime> _next7;
  final Set<DateTime> _days = {};
  final Set<String> _types = {'morning', 'afternoon'};
  String? _routeId;
  bool _saving = false;
  List<String> _skippedReasons = const [];

  @override
  void initState() {
    super.initState();
    final now = DateTime.now().toUtc().add(const Duration(hours: 3)); // Mogadishu
    final today = DateTime(now.year, now.month, now.day);
    _next7 = [for (var i = 0; i < 7; i++) today.add(Duration(days: i))];
    // Schooldays by default: the office's weekend is Friday and Saturday-free planning is left
    // to the person, so nothing is pre-ticked beyond Sunday to Thursday.
    for (final d in _next7) {
      if (d.weekday != DateTime.friday && d.weekday != DateTime.saturday) _days.add(d);
    }
  }

  Future<void> _submit() async {
    final s = ref.read(stringsProvider);
    if (_routeId == null) {
      showNotice(context, s.chooseRoute, isError: true);
      return;
    }
    setState(() => _saving = true);
    try {
      final result = await ref.read(repositoryProvider).planDriverWeek(
            routeId: _routeId!,
            days: (_days.toList()..sort()),
            tripTypes: _types.toList(),
          );
      ref.invalidate(driverTripsProvider);
      final skipped = (result['skipped'] as List? ?? const []).cast<Map<String, dynamic>>();
      final made = (result['created'] as List? ?? const []).length;
      if (!mounted) return;
      showNotice(context, s.planResult(made, skipped.length));
      if (skipped.isEmpty) {
        Navigator.of(context).pop();
      } else {
        setState(() => _skippedReasons = [
              for (final k in skipped) '${k['date']} · ${k['trip_type']}: ${k['reason']}',
            ]);
      }
    } catch (e) {
      if (mounted) showNotice(context, errorMessage(e, s), isError: true);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  static const _dayNames = {
    1: ['Isn', 'Mon'], 2: ['Sal', 'Tue'], 3: ['Arb', 'Wed'], 4: ['Kha', 'Thu'],
    5: ['Jim', 'Fri'], 6: ['Sab', 'Sat'], 7: ['Axa', 'Sun'],
  };

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(stringsProvider);
    final so = s.somali == 'Soomaali' && s.planWeek == 'Jadwal usbuuc';
    final routes = ref.watch(driverRoutesProvider).valueOrNull ?? const <DriverRouteOption>[];
    return Padding(
      padding: EdgeInsets.fromLTRB(20, 4, 20, MediaQuery.of(context).viewInsets.bottom + 20),
      child: SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(s.planWeek, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
            const SizedBox(height: 4),
            Text(s.planWeekHint, style: TextStyle(color: context.muted, fontSize: 13)),
            const SizedBox(height: 16),
            DropdownButtonFormField<String>(
              initialValue: _routeId,
              decoration: InputDecoration(labelText: s.route),
              items: [
                for (final r in routes) DropdownMenuItem(value: r.id, child: Text(r.name)),
              ],
              onChanged: (v) => setState(() => _routeId = v),
            ),
            const SizedBox(height: 16),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final d in _next7)
                  FilterChip(
                    label: Text('${_dayNames[d.weekday]![so ? 0 : 1]} ${d.day}'),
                    selected: _days.contains(d),
                    onSelected: (on) => setState(() => on ? _days.add(d) : _days.remove(d)),
                  ),
              ],
            ),
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              children: [
                FilterChip(
                  avatar: const Icon(Icons.wb_sunny_outlined, size: 18),
                  label: Text(so ? 'Subax' : 'Morning'),
                  selected: _types.contains('morning'),
                  onSelected: (on) => setState(() => on ? _types.add('morning') : _types.remove('morning')),
                ),
                FilterChip(
                  avatar: const Icon(Icons.wb_twilight_rounded, size: 18),
                  label: Text(so ? 'Galab' : 'Afternoon'),
                  selected: _types.contains('afternoon'),
                  onSelected: (on) => setState(() => on ? _types.add('afternoon') : _types.remove('afternoon')),
                ),
              ],
            ),
            if (_skippedReasons.isNotEmpty) ...[
              const SizedBox(height: 12),
              for (final r in _skippedReasons)
                Text(r, style: TextStyle(color: context.muted, fontSize: 12)),
            ],
            const SizedBox(height: 16),
            FilledButton.icon(
              onPressed: _saving || _days.isEmpty || _types.isEmpty ? null : _submit,
              icon: const Icon(Icons.event_available_rounded),
              label: Text(s.planCreate),
            ),
          ],
        ),
      ),
    );
  }
}
