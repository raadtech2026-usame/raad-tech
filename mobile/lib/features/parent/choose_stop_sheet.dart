import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:geolocator/geolocator.dart';

import '../../core/data/repository.dart';
import '../../core/l10n/strings.dart';
import '../../shared/widgets.dart';

/// Where a parent's child is picked up (ADR-0067 §4): one of the route's shared stops, or the
/// phone's position as a private stop. The position is read once, here, to place a stop; the app
/// never tracks it.
Future<bool> showChooseStopSheet(
  BuildContext context, {
  required String studentId,
  required String childName,
}) async {
  final saved = await showModalBottomSheet<bool>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    builder: (_) => _ChooseStopSheet(studentId: studentId, childName: childName),
  );
  return saved == true;
}

class _ChooseStopSheet extends ConsumerStatefulWidget {
  final String studentId;
  final String childName;
  const _ChooseStopSheet({required this.studentId, required this.childName});

  @override
  ConsumerState<_ChooseStopSheet> createState() => _ChooseStopSheetState();
}

class _ChooseStopSheetState extends ConsumerState<_ChooseStopSheet> {
  Map<String, dynamic>? _options;
  Object? _loadError;
  String? _stopId;
  String? _routeId;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final options =
          await ref.read(repositoryProvider).studentStopOptions(widget.studentId);
      if (!mounted) return;
      setState(() {
        _options = options;
        _stopId = options['current_stop_id'] as String?;
      });
    } catch (e) {
      if (mounted) setState(() => _loadError = e);
    }
  }

  Future<void> _save({double? lat, double? lng}) async {
    final s = ref.read(stringsProvider);
    setState(() => _saving = true);
    try {
      await ref.read(repositoryProvider).chooseStudentStop(
            widget.studentId,
            stopId: lat == null ? _stopId : null,
            routeId: _routeId,
            latitude: lat,
            longitude: lng,
          );
      if (!mounted) return;
      showNotice(context, s.stopSaved);
      Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) showNotice(context, errorMessage(e, s), isError: true);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _useMyLocation() async {
    final s = ref.read(stringsProvider);
    try {
      if (!await Geolocator.isLocationServiceEnabled()) {
        if (mounted) showNotice(context, s.enableGpsPrompt, isError: true);
        return;
      }
      var permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.denied) {
        permission = await Geolocator.requestPermission();
      }
      if (permission == LocationPermission.denied ||
          permission == LocationPermission.deniedForever) {
        if (mounted) showNotice(context, s.enableGpsPrompt, isError: true);
        return;
      }
      final here = await Geolocator.getCurrentPosition(
        desiredAccuracy: LocationAccuracy.high,
        timeLimit: const Duration(seconds: 12),
      );
      if (!mounted) return;
      final ok = await confirm(context, title: s.useMyLocationConfirm, s: s);
      if (ok && mounted) await _save(lat: here.latitude, lng: here.longitude);
    } catch (e) {
      if (mounted) showNotice(context, errorMessage(e, s), isError: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(stringsProvider);
    final options = _options;
    final stops = (options?['stops'] as List?)?.cast<Map<String, dynamic>>() ?? const [];
    final routes = (options?['routes'] as List?)?.cast<Map<String, dynamic>>() ?? const [];
    final needsRoute = options != null && options['route_id'] == null;
    return Padding(
      padding: EdgeInsets.fromLTRB(
        20,
        4,
        20,
        MediaQuery.of(context).viewInsets.bottom + 20,
      ),
      child: SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              '${s.chooseStopTitle}: ${widget.childName}',
              style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 4),
            Text(s.chooseStopHint, style: TextStyle(color: context.muted, fontSize: 13)),
            const SizedBox(height: 16),
            if (_loadError != null)
              Text(errorMessage(_loadError!, s))
            else if (options == null)
              const Center(child: CircularProgressIndicator())
            else ...[
              if (needsRoute) ...[
                DropdownButtonFormField<String>(
                  initialValue: _routeId,
                  decoration: InputDecoration(labelText: s.route),
                  items: [
                    for (final r in routes)
                      DropdownMenuItem(value: r['id'] as String, child: Text('${r['name']}')),
                  ],
                  onChanged: (v) => setState(() => _routeId = v),
                ),
                const SizedBox(height: 12),
              ] else
                for (final stop in stops)
                  RadioListTile<String>(
                    value: stop['id'] as String,
                    groupValue: _stopId,
                    onChanged: _saving ? null : (v) => setState(() => _stopId = v),
                    title: Text('${stop['name']}'),
                    secondary: Text('${stop['sequence_no']}', style: TextStyle(color: context.muted)),
                    contentPadding: EdgeInsets.zero,
                  ),
              if (!needsRoute)
                FilledButton(
                  onPressed: _saving || _stopId == null || _stopId == options['current_stop_id']
                      ? null
                      : () => _save(),
                  child: Text(s.save),
                ),
              const SizedBox(height: 10),
              OutlinedButton.icon(
                onPressed: _saving || (needsRoute && _routeId == null) ? null : _useMyLocation,
                icon: const Icon(Icons.my_location_rounded),
                label: Text(s.useMyLocation),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
