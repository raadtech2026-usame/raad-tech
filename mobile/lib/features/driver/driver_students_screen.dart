import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/data/models.dart';
import '../../core/data/repository.dart';
import '../../core/l10n/strings.dart';
import '../../shared/widgets.dart';

class DriverStudentsScreen extends ConsumerStatefulWidget {
  const DriverStudentsScreen({super.key});

  @override
  ConsumerState<DriverStudentsScreen> createState() =>
      _DriverStudentsScreenState();
}

class _DriverStudentsScreenState extends ConsumerState<DriverStudentsScreen>
    with SingleTickerProviderStateMixin {
  late final TabController _tabs = TabController(length: 2, vsync: this);
  String? _selectedVehicleId;

  @override
  void dispose() {
    _tabs.dispose();
    super.dispose();
  }

  void _refresh() {
    ref.invalidate(driverVehiclesProvider);
    ref.invalidate(driverStudentsProvider);
    ref.invalidate(driverRosterChangesProvider);
    ref.invalidate(driverTripsProvider);
    ref.invalidate(driverFinanceProvider);
  }

  Future<void> _toggleStudentPaid(DriverFinanceStudent finance) async {
    final s = ref.read(stringsProvider);
    final paid = !finance.isPaid;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(paid ? 'Lacagta ${finance.fullName} ma la bixiyay?' : 'Ka noqo calaamadda Paid?'),
        content: Text(paid
            ? 'Lacagtan waxaa lagu dari doonaa ERP Finance iyo warbixinnada baska.'
            : 'Payment-ka aad adigu diiwaangelisay waa la void-garaynayaa; taariikhdiisu ledger-ka way ku haraysaa.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Ka noqo')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Haa')),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    try {
      await ref.read(repositoryProvider).setDriverStudentPaid(
            studentId: finance.studentId,
            vehicleId: finance.vehicleId,
            paid: paid,
          );
      _refresh();
      if (mounted) showNotice(context, paid ? 'Payment-ka waa la diiwaangeliyay' : 'Payment-ka waa laga noqday');
    } catch (err) {
      if (mounted) showError(context, err, s);
    }
  }

  Future<void> _confirmRemove(DriverStudentOption student) async {
    final noteController = TextEditingController();
    final s = ref.read(stringsProvider);
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Ka saar ${student.fullName} baska?'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text(
              'Ardaygan wuxuu isla markiiba ka baxayaa liiska baskaaga, maamulka ayaana loo dirayaa ogeysiis dib-u-eegis ah.',
            ),
            const SizedBox(height: 12),
            TextField(
              controller: noteController,
              decoration: const InputDecoration(
                labelText: 'Sababta (ikhtiyaari)',
                border: OutlineInputBorder(),
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Ka noqo'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: RaadColors.red),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Ka saar'),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    try {
      await ref.read(repositoryProvider).driverRemoveStudent(
            student.id,
            note: noteController.text.trim(),
          );
      if (mounted) {
        showNotice(context, 'Ardayga waa laga saaray baska');
        _refresh();
      }
    } catch (err) {
      if (mounted) showError(context, err, s);
    }
  }

  void _openAddStudentSheet(List<Vehicle> vehicles) {
    final targetVid = _selectedVehicleId ?? (vehicles.length == 1 ? vehicles.first.id : null);
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (_) => _DriverEnrollStudentSheet(
        vehicles: vehicles,
        initialVehicleId: targetVid,
        onSaved: _refresh,
      ),
    );
  }

  void _openTransferSheet(List<Vehicle> vehicles) {
    final targetVid = _selectedVehicleId ?? (vehicles.length == 1 ? vehicles.first.id : null);
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (_) => _DriverTransferStudentSheet(
        vehicles: vehicles,
        initialVehicleId: targetVid,
        onSaved: _refresh,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(stringsProvider);
    final vehiclesAsync = ref.watch(driverVehiclesProvider);
    final studentsAsync = ref.watch(driverStudentsProvider);
    final financeAsync = ref.watch(driverFinanceProvider(_selectedVehicleId));
    final changesAsync = ref.watch(driverRosterChangesProvider);
    final vehicles = vehiclesAsync.valueOrNull ?? const <Vehicle>[];
    final financeRoster = financeAsync.valueOrNull;
    final financeByStudent = {
      for (final item in financeRoster?.students ?? const <DriverFinanceStudent>[])
        item.studentId: item,
    };

    return Scaffold(
      appBar: AppBar(
        title: Text(s.busStudents),
        actions: [
          IconButton(
            icon: const Icon(Icons.swap_horiz_rounded),
            tooltip: 'Wareeji Arday',
            onPressed: () => _openTransferSheet(vehicles),
          ),
          IconButton(
            icon: const Icon(Icons.person_add_alt_1_rounded),
            tooltip: 'Ku Dar Arday',
            onPressed: () => _openAddStudentSheet(vehicles),
          ),
        ],
        bottom: TabBar(
          controller: _tabs,
          tabs: [
            Tab(text: s.busStudents),
            const Tab(text: 'Codsiyadayda'),
          ],
        ),
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _openAddStudentSheet(vehicles),
        icon: const Icon(Icons.person_add_rounded),
        label: const Text('Ku Dar Arday'),
      ),
      body: Column(
        children: [
          if (vehicles.length > 1)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
              child: DropdownButtonFormField<String?>(
                initialValue: _selectedVehicleId,
                decoration: const InputDecoration(
                  labelText: 'Baskaaga',
                  border: OutlineInputBorder(),
                ),
                items: [
                  const DropdownMenuItem<String?>(
                    value: null,
                    child: Text('Dhammaan basaskayga'),
                  ),
                  for (final v in vehicles)
                    DropdownMenuItem<String?>(
                      value: v.id,
                      child: Text(v.displayName),
                    ),
                ],
                onChanged: (val) => setState(() => _selectedVehicleId = val),
              ),
            ),
          if (financeRoster != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 10, 16, 0),
              child: SectionCard(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('${financeRoster.period} · ${financeRoster.paidCount} bixiyay / ${financeRoster.unpaidCount} dhiman'),
                    for (final entry in financeRoster.amountsByCurrency.entries)
                      Text('${entry.key} · La bixiyay ${entry.value['paid_amount']} · Dhiman ${entry.value['balance_due']}'),
                  ],
                ),
              ),
            ),
          if (financeAsync.hasError)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 10, 16, 0),
              child: Text(
                'Xogta finance-ka lama soo rari karin. Hoos u jiid si aad u cusboonaysiiso.',
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ),
          Expanded(
            child: TabBarView(
              controller: _tabs,
              children: [
                AsyncBody<List<DriverStudentOption>>(
                  value: studentsAsync,
                  onRetry: _refresh,
                  builder: (allStudents) {
                    final filtered = _selectedVehicleId == null
                        ? allStudents
                        : allStudents
                            .where((st) => st.vehicleId == _selectedVehicleId)
                            .toList();
                    if (filtered.isEmpty) {
                      return Center(
                        child: EmptyView(
                          icon: Icons.school_rounded,
                          message: 'Weli arday kuma jiraan baskaaga.',
                        ),
                      );
                    }
                    return RefreshIndicator(
                      onRefresh: () async => _refresh(),
                      child: ListView.separated(
                        padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
                        itemCount: filtered.length,
                        separatorBuilder: (_, __) => const SizedBox(height: 10),
                        itemBuilder: (_, idx) {
                          final st = filtered[idx];
                          final finance = financeByStudent[st.id];
                          return SectionCard(
                            child: Row(
                              children: [
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    children: [
                                      Text(
                                        st.fullName,
                                        style: const TextStyle(
                                          fontWeight: FontWeight.w700,
                                          fontSize: 15,
                                        ),
                                      ),
                                      const SizedBox(height: 4),
                                      if (st.parentName != null)
                                        Text(
                                          'Waalid: ${st.parentName}${st.parentPhone != null ? " · ${st.parentPhone}" : ""}',
                                          style: TextStyle(
                                            fontSize: 13,
                                            color: context.muted,
                                          ),
                                        ),
                                      Text(
                                        '${st.currentRouteName ?? "Waddo lama xirin"}${st.currentStopName != null ? " · ${st.currentStopName}" : ""}',
                                        style: TextStyle(
                                          fontSize: 12.5,
                                          color: context.muted,
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                                const SizedBox(width: 8),
                                Column(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    if (finance != null)
                                      FilledButton.tonal(
                                        style: finance.isPaid
                                            ? FilledButton.styleFrom(
                                                backgroundColor: RaadColors.green,
                                                foregroundColor: Colors.white,
                                              )
                                            : null,
                                        onPressed: finance.isPaid
                                            ? (finance.canUnmarkPaid ? () => _toggleStudentPaid(finance) : null)
                                            : (finance.invoiceId != null && double.tryParse(finance.balanceDue) != null && double.parse(finance.balanceDue) > 0
                                                ? () => _toggleStudentPaid(finance)
                                                : null),
                                        child: Text(finance.isPaid ? 'Paid ✓' : 'Paid'),
                                      )
                                    else if (financeAsync.isLoading)
                                      const SizedBox(
                                        width: 18,
                                        height: 18,
                                        child: CircularProgressIndicator(strokeWidth: 2),
                                      )
                                    else if (!financeAsync.hasError)
                                      const Text('Invoice lama hayo', style: TextStyle(fontSize: 11)),
                                    if (finance != null)
                                      Text('${finance.currency} ${finance.balanceDue} dhiman', style: const TextStyle(fontSize: 11)),
                                    IconButton(
                                      icon: const Icon(
                                        Icons.delete_outline_rounded,
                                        color: RaadColors.red,
                                      ),
                                      tooltip: 'Ka saar baska',
                                      onPressed: () => _confirmRemove(st),
                                    ),
                                  ],
                                ),
                              ],
                            ),
                          );
                        },
                      ),
                    );
                  },
                ),
                AsyncBody<List<DriverRosterChangeItem>>(
                  value: changesAsync,
                  onRetry: _refresh,
                  builder: (items) {
                    if (items.isEmpty) {
                      return const Center(
                        child: EmptyView(
                          icon: Icons.history_rounded,
                          message: 'Weli wax isbeddel ah ma aadan dirin.',
                        ),
                      );
                    }
                    return RefreshIndicator(
                      onRefresh: () async => _refresh(),
                      child: ListView.separated(
                        padding: const EdgeInsets.all(16),
                        itemCount: items.length,
                        separatorBuilder: (_, __) => const SizedBox(height: 10),
                        itemBuilder: (_, idx) {
                          final item = items[idx];
                          final color = item.approvalStatus == 'approved' || item.approvalStatus == 'applied'
                              ? RaadColors.green
                              : item.approvalStatus == 'rejected'
                                  ? RaadColors.red
                                  : RaadColors.amber;
                          return SectionCard(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  children: [
                                    Expanded(
                                      child: Text(
                                        item.studentName,
                                        style: const TextStyle(
                                          fontWeight: FontWeight.w700,
                                        ),
                                      ),
                                    ),
                                    StatusChip(
                                      label: item.approvalStatus.toUpperCase(),
                                      color: color,
                                    ),
                                  ],
                                ),
                                const SizedBox(height: 4),
                                Text(
                                  '${item.actionType.replaceAll("_", " ")}${item.parentName != null ? " · Waalid: ${item.parentName}" : ""}',
                                  style: TextStyle(
                                    fontSize: 13,
                                    color: context.muted,
                                  ),
                                ),
                                if (item.reviewNote != null &&
                                    item.reviewNote!.isNotEmpty) ...[
                                  const SizedBox(height: 4),
                                  Text(
                                    'Maamulka: ${item.reviewNote}',
                                    style: const TextStyle(fontSize: 12.5),
                                  ),
                                ],
                              ],
                            ),
                          );
                        },
                      ),
                    );
                  },
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _ChildDraft {
  final TextEditingController name = TextEditingController();
  final TextEditingController dob = TextEditingController();
  final TextEditingController externalRef = TextEditingController();
  final TextEditingController relationship = TextEditingController();
  final TextEditingController notes = TextEditingController();
  String? gender;
  bool isPrimary = true;

  void dispose() {
    name.dispose();
    dob.dispose();
    externalRef.dispose();
    relationship.dispose();
    notes.dispose();
  }
}

class _DriverEnrollStudentSheet extends ConsumerStatefulWidget {
  final List<Vehicle> vehicles;
  final String? initialVehicleId;
  final VoidCallback onSaved;

  const _DriverEnrollStudentSheet({
    required this.vehicles,
    this.initialVehicleId,
    required this.onSaved,
  });

  @override
  ConsumerState<_DriverEnrollStudentSheet> createState() =>
      _DriverEnrollStudentSheetState();
}

class _DriverEnrollStudentSheetState
    extends ConsumerState<_DriverEnrollStudentSheet> {
  String? _vehicleId;
  String? _routeId;
  String? _pickupStopId;
  String? _dropoffStopId;
  final _phoneCtrl = TextEditingController();
  final _parentNameCtrl = TextEditingController();
  final _parentEmailCtrl = TextEditingController();
  final _altPhoneCtrl = TextEditingController();
  final _addressCtrl = TextEditingController();
  final _emergencyNameCtrl = TextEditingController();
  final _emergencyPhoneCtrl = TextEditingController();
  final _parentNotesCtrl = TextEditingController();
  final _noteCtrl = TextEditingController();
  final List<_ChildDraft> _children = [_ChildDraft()];

  DriverParentLookupResult? _lookup;
  bool _lookingUp = false;
  bool _submitting = false;

  @override
  void initState() {
    super.initState();
    _vehicleId = widget.initialVehicleId;
  }

  @override
  void dispose() {
    _phoneCtrl.dispose();
    _parentNameCtrl.dispose();
    _parentEmailCtrl.dispose();
    _altPhoneCtrl.dispose();
    _addressCtrl.dispose();
    _emergencyNameCtrl.dispose();
    _emergencyPhoneCtrl.dispose();
    _parentNotesCtrl.dispose();
    _noteCtrl.dispose();
    for (final c in _children) {
      c.dispose();
    }
    super.dispose();
  }

  String _normalizeSomaliPhone(String raw) {
    final s = raw.trim().replaceAll(' ', '');
    if (s.isEmpty) return '';
    if (s.startsWith('+')) return s;
    if (s.startsWith('252')) return '+$s';
    if (s.startsWith('0')) return '+252${s.substring(1)}';
    return '+252$s';
  }

  Future<void> _checkPhone() async {
    final normalized = _normalizeSomaliPhone(_phoneCtrl.text);
    if (normalized.length < 8) {
      showNotice(context, 'Fadlan geli lambar sax ah (+252...)', isError: true);
      return;
    }
    setState(() => _lookingUp = true);
    try {
      final res =
          await ref.read(repositoryProvider).lookupDriverParentByPhone(normalized);
      if (mounted) setState(() => _lookup = res);
    } catch (err) {
      if (mounted) showError(context, err, ref.read(stringsProvider));
    } finally {
      if (mounted) setState(() => _lookingUp = false);
    }
  }

  Future<void> _submit() async {
    final s = ref.read(stringsProvider);
    final phone = _normalizeSomaliPhone(_phoneCtrl.text);
    final foundParent = _lookup?.found == true ? _lookup : null;
    if (foundParent == null && _parentNameCtrl.text.trim().isEmpty) {
      showNotice(context, 'Fadlan geli magaca waalidka', isError: true);
      return;
    }
    if (_children.any((c) => c.name.text.trim().isEmpty)) {
      showNotice(context, 'Fadlan geli magaca arday kasta', isError: true);
      return;
    }
    setState(() => _submitting = true);
    try {
      await ref.read(repositoryProvider).driverEnrollStudents(
            vehicleId: _vehicleId,
            routeId: _routeId,
            pickupStopId: _pickupStopId,
            dropoffStopId: _dropoffStopId,
            existingParentId: foundParent?.parentId,
            parentFullName: foundParent == null ? _parentNameCtrl.text : null,
            parentEmail: foundParent == null ? _parentEmailCtrl.text : null,
            parentPhone: phone,
            parentAlternatePhone: foundParent == null && _altPhoneCtrl.text.trim().isNotEmpty
                ? _normalizeSomaliPhone(_altPhoneCtrl.text)
                : null,
            parentAddress: foundParent == null ? _addressCtrl.text : null,
            parentEmergencyContactName:
                foundParent == null ? _emergencyNameCtrl.text : null,
            parentEmergencyContactPhone:
                foundParent == null && _emergencyPhoneCtrl.text.trim().isNotEmpty
                    ? _normalizeSomaliPhone(_emergencyPhoneCtrl.text)
                    : null,
            parentNotes: foundParent == null ? _parentNotesCtrl.text : null,
            children: [
              for (final c in _children)
                {
                  'full_name': c.name.text.trim(),
                  if (c.externalRef.text.trim().isNotEmpty)
                    'external_ref': c.externalRef.text.trim(),
                  if (c.dob.text.trim().isNotEmpty)
                    'date_of_birth': c.dob.text.trim(),
                  if (c.gender != null && c.gender!.isNotEmpty) 'gender': c.gender,
                  if (c.relationship.text.trim().isNotEmpty)
                    'relationship': c.relationship.text.trim(),
                  'is_primary': c.isPrimary,
                  if (c.notes.text.trim().isNotEmpty) 'notes': c.notes.text.trim(),
                },
            ],
            note: _noteCtrl.text,
          );
      if (mounted) {
        showNotice(context, 'Ardayga si toos ah ayaa loogu daray baska; maamulka waa la ogeysiiyay');
        Navigator.pop(context);
        widget.onSaved();
      }
    } catch (err) {
      if (mounted) showError(context, err, s);
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final routes = ref.watch(driverRoutesProvider).valueOrNull ?? const <DriverRouteOption>[];
    final selectedRoute =
        routes.where((r) => r.id == _routeId).firstOrNull;
    final foundParent = _lookup?.found == true ? _lookup : null;
    final hasOtherBus = foundParent != null &&
        _vehicleId != null &&
        foundParent.existingVehicleIds.any((v) => v != _vehicleId);

    return Container(
      decoration: BoxDecoration(
        color: Theme.of(context).scaffoldBackgroundColor,
        borderRadius: const BorderRadius.vertical(top: Radius.circular(20)),
      ),
      padding: EdgeInsets.fromLTRB(
        16,
        16,
        16,
        MediaQuery.of(context).viewInsets.bottom + 20,
      ),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text(
              'Ku Dar Arday Cusub (Lacag La\'aan)',
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 4),
            Text(
              'Buuxi xogta waalidka & ardayga. Lacagta waxaa qoondeynaya maamulka.',
              style: TextStyle(fontSize: 13, color: context.muted),
            ),
            const SizedBox(height: 12),
            if (widget.vehicles.length > 1) ...[
              DropdownButtonFormField<String>(
                initialValue: _vehicleId,
                decoration: const InputDecoration(
                  labelText: 'Baskaaga *',
                  border: OutlineInputBorder(),
                ),
                items: [
                  for (final v in widget.vehicles)
                    DropdownMenuItem(value: v.id, child: Text(v.displayName)),
                ],
                onChanged: (v) => setState(() => _vehicleId = v),
              ),
              const SizedBox(height: 12),
            ],
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _phoneCtrl,
                    keyboardType: TextInputType.phone,
                    decoration: const InputDecoration(
                      labelText: 'Taleefanka Waalidka (+252...)',
                      border: OutlineInputBorder(),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                FilledButton(
                  onPressed: _lookingUp ? null : _checkPhone,
                  child: _lookingUp
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Text('Hubi'),
                ),
              ],
            ),
            if (foundParent != null) ...[
              const SizedBox(height: 10),
              SectionCard(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Lambarkan waxaa hore u leh waalidka: ${foundParent.fullName}',
                      style: const TextStyle(
                        fontWeight: FontWeight.w700,
                        color: RaadColors.green,
                      ),
                    ),
                    if (foundParent.children.isNotEmpty)
                      Text(
                        'Carruurta jira: ${foundParent.children.map((c) => c.fullName).join(", ")}',
                        style: const TextStyle(fontSize: 13),
                      ),
                    if (hasOtherBus)
                      const Padding(
                        padding: EdgeInsets.only(top: 4),
                        child: Text(
                          'Hal Qoys = Hal Bas: Carruurta waalidkan ee baska kale saaran si auto ah ayay ugu soo wareegayaan baskaaga.',
                          style: TextStyle(fontSize: 12.5, color: RaadColors.amber),
                        ),
                      ),
                  ],
                ),
              ),
            ] else if (_lookup != null) ...[
              const SizedBox(height: 8),
              const Text(
                'Waalid cusub — fadlan buuxi xogta hoose.',
                style: TextStyle(fontSize: 12.5, color: RaadColors.blue),
              ),
            ],
            if (foundParent == null) ...[
              const SizedBox(height: 10),
              TextField(
                controller: _parentNameCtrl,
                decoration: const InputDecoration(
                  labelText: 'Magaca Waalidka oo buuxa *',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: _parentEmailCtrl,
                keyboardType: TextInputType.emailAddress,
                decoration: const InputDecoration(
                  labelText: 'Email-ka Waalidka (ikhtiyaari)',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: _addressCtrl,
                decoration: const InputDecoration(
                  labelText: 'Cinwaanka / Xaafadda',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: _emergencyNameCtrl,
                decoration: const InputDecoration(
                  labelText: 'Qofka Xaaladda Degdegga ah',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: _emergencyPhoneCtrl,
                keyboardType: TextInputType.phone,
                decoration: const InputDecoration(
                  labelText: 'Taleefanka Degdegga ah',
                  border: OutlineInputBorder(),
                ),
              ),
            ],
            const SizedBox(height: 10),
            DropdownButtonFormField<String?>(
              initialValue: _routeId,
              decoration: const InputDecoration(
                labelText: 'Waddada / Route (ikhtiyaari)',
                border: OutlineInputBorder(),
              ),
              items: [
                const DropdownMenuItem<String?>(
                  value: null,
                  child: Text('Dooro waddada...'),
                ),
                for (final r in routes)
                  DropdownMenuItem<String?>(value: r.id, child: Text(r.name)),
              ],
              onChanged: (val) => setState(() {
                _routeId = val;
                _pickupStopId = null;
                _dropoffStopId = null;
              }),
            ),
            if (selectedRoute != null && selectedRoute.stops.isNotEmpty) ...[
              const SizedBox(height: 8),
              DropdownButtonFormField<String?>(
                initialValue: _pickupStopId,
                decoration: const InputDecoration(
                  labelText: 'Boosteejada Qaadista (Pickup Stop)',
                  border: OutlineInputBorder(),
                ),
                items: [
                  const DropdownMenuItem<String?>(value: null, child: Text('Ikhtiyaari')),
                  for (final st in selectedRoute.stops)
                    DropdownMenuItem<String?>(value: st.id, child: Text(st.name)),
                ],
                onChanged: (v) => setState(() => _pickupStopId = v),
              ),
              const SizedBox(height: 8),
              DropdownButtonFormField<String?>(
                initialValue: _dropoffStopId,
                decoration: const InputDecoration(
                  labelText: 'Boosteejada Dejinta (Dropoff Stop)',
                  border: OutlineInputBorder(),
                ),
                items: [
                  const DropdownMenuItem<String?>(value: null, child: Text('Ikhtiyaari')),
                  for (final st in selectedRoute.stops)
                    DropdownMenuItem<String?>(value: st.id, child: Text(st.name)),
                ],
                onChanged: (v) => setState(() => _dropoffStopId = v),
              ),
            ],
            const SizedBox(height: 12),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text(
                  'Ardayda (${_children.length})',
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
                TextButton.icon(
                  onPressed: () => setState(() => _children.add(_ChildDraft()..isPrimary = false)),
                  icon: const Icon(Icons.add_rounded, size: 18),
                  label: const Text('Arday Kale'),
                ),
              ],
            ),
            for (var i = 0; i < _children.length; i++) ...[
              SectionCard(
                child: Column(
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Text('Arday #${i + 1}', style: const TextStyle(fontWeight: FontWeight.w600)),
                        if (_children.length > 1)
                          IconButton(
                            icon: const Icon(Icons.close_rounded, size: 18),
                            onPressed: () => setState(() {
                              _children.removeAt(i).dispose();
                            }),
                          ),
                      ],
                    ),
                    TextField(
                      controller: _children[i].name,
                      decoration: const InputDecoration(
                        labelText: 'Magaca Ardayga oo buuxa *',
                        border: OutlineInputBorder(),
                      ),
                    ),
                    const SizedBox(height: 8),
                    DropdownButtonFormField<String?>(
                      initialValue: _children[i].gender,
                      decoration: const InputDecoration(
                        labelText: 'Jinsiga',
                        border: OutlineInputBorder(),
                      ),
                      items: const [
                        DropdownMenuItem<String?>(
                          value: null,
                          child: Text('Lama dooran'),
                        ),
                        DropdownMenuItem<String?>(
                          value: 'male',
                          child: Text('Lab (Male)'),
                        ),
                        DropdownMenuItem<String?>(
                          value: 'female',
                          child: Text('Dheddig (Female)'),
                        ),
                      ],
                      onChanged: (v) => setState(() => _children[i].gender = v),
                    ),
                    const SizedBox(height: 8),
                    TextField(
                      controller: _children[i].dob,
                      decoration: const InputDecoration(
                        labelText: 'Taariikhda Dhalashada (YYYY-MM-DD)',
                        border: OutlineInputBorder(),
                      ),
                    ),
                    const SizedBox(height: 8),
                    TextField(
                      controller: _children[i].relationship,
                      decoration: const InputDecoration(
                        labelText: 'Xiriirka Waalidka (Hooyo / Aabe)',
                        border: OutlineInputBorder(),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 8),
            ],
            TextField(
              controller: _noteCtrl,
              decoration: const InputDecoration(
                labelText: 'Fariin maamulka (ikhtiyaari)',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 14),
            FilledButton(
              onPressed: _submitting ? null : _submit,
              child: Text(_submitting ? 'Waa la kaydinayaa...' : 'Ku Dar Baska'),
            ),
          ],
        ),
      ),
    );
  }
}

class _DriverTransferStudentSheet extends ConsumerStatefulWidget {
  final List<Vehicle> vehicles;
  final String? initialVehicleId;
  final VoidCallback onSaved;

  const _DriverTransferStudentSheet({
    required this.vehicles,
    this.initialVehicleId,
    required this.onSaved,
  });

  @override
  ConsumerState<_DriverTransferStudentSheet> createState() =>
      _DriverTransferStudentSheetState();
}

class _DriverTransferStudentSheetState
    extends ConsumerState<_DriverTransferStudentSheet> {
  final _searchCtrl = TextEditingController();
  final _noteCtrl = TextEditingController();
  List<DriverTransferCandidate> _results = const [];
  DriverTransferCandidate? _selected;
  String? _sourceVehicleId;
  String? _destinationVehicleId;
  List<Vehicle> _destinationVehicles = const [];
  String? _routeId;
  bool _searching = false;
  bool _submitting = false;

  @override
  void initState() {
    super.initState();
    _sourceVehicleId = widget.initialVehicleId;
    _loadDestinationVehicles();
  }

  Future<void> _loadDestinationVehicles() async {
    try {
      final buses = await ref.read(repositoryProvider).driverTransferTargetVehicles();
      if (mounted) setState(() => _destinationVehicles = buses);
    } catch (err) {
      if (mounted) showError(context, err, ref.read(stringsProvider));
    }
  }

  @override
  void dispose() {
    _searchCtrl.dispose();
    _noteCtrl.dispose();
    super.dispose();
  }

  Future<void> _search() async {
    final q = _searchCtrl.text.trim();
    if (q.length < 2) return;
    setState(() => _searching = true);
    try {
      final list = await ref
          .read(repositoryProvider)
          .searchDriverTransferCandidates(q, vehicleId: _sourceVehicleId);
      if (mounted) setState(() => _results = list);
    } catch (err) {
      if (mounted) showError(context, err, ref.read(stringsProvider));
    } finally {
      if (mounted) setState(() => _searching = false);
    }
  }

  Future<void> _submit() async {
    if (_selected == null) return;
    setState(() => _submitting = true);
    try {
      await ref.read(repositoryProvider).driverTransferStudent(
            studentId: _selected!.studentId,
            vehicleId: _destinationVehicleId,
            routeId: _routeId,
            note: _noteCtrl.text,
          );
      if (mounted) {
        showNotice(context, 'Ardayga waxaa loo wareejiyay baska la doortay');
        Navigator.pop(context);
        widget.onSaved();
      }
    } catch (err) {
      if (mounted) showError(context, err, ref.read(stringsProvider));
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final routes = ref.watch(driverRoutesProvider).valueOrNull ?? const <DriverRouteOption>[];
    return Container(
      decoration: BoxDecoration(
        color: Theme.of(context).scaffoldBackgroundColor,
        borderRadius: const BorderRadius.vertical(top: Radius.circular(20)),
      ),
      padding: EdgeInsets.fromLTRB(
        16,
        16,
        16,
        MediaQuery.of(context).viewInsets.bottom + 20,
      ),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text(
              'Ardaygaaga u wareeji Bas Kale',
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 10),
            DropdownButtonFormField<String?>(
              value: _destinationVehicleId,
              decoration: const InputDecoration(
                labelText: 'Baska loo wareejinayo',
                border: OutlineInputBorder(),
              ),
              items: [
                const DropdownMenuItem<String?>(value: null, child: Text('Dooro bas...')),
                for (final v in _destinationVehicles)
                  if (v.id != _sourceVehicleId)
                    DropdownMenuItem<String?>(value: v.id, child: Text(v.displayName)),
              ],
              onChanged: (v) => setState(() => _destinationVehicleId = v),
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _searchCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Raadi magaca ardayga...',
                      border: OutlineInputBorder(),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                FilledButton(
                  onPressed: _searching ? null : _search,
                  child: const Text('Raadi'),
                ),
              ],
            ),
            const SizedBox(height: 10),
            for (final c in _results)
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: ListTile(
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(10),
                    side: BorderSide(
                      color: _selected?.studentId == c.studentId
                          ? RaadColors.blue
                          : Colors.grey.shade300,
                    ),
                  ),
                  title: Text(c.fullName),
                  subtitle: Text(
                    c.currentVehicleLabel ?? "Bas ma saarna",
                  ),
                  trailing: _selected?.studentId == c.studentId
                      ? const Icon(Icons.check_circle_rounded, color: RaadColors.blue)
                      : null,
                  onTap: () => setState(() => _selected = c),
                ),
              ),
            if (_selected != null) ...[
              const SizedBox(height: 8),
              DropdownButtonFormField<String?>(
                initialValue: _routeId,
                decoration: const InputDecoration(
                  labelText: 'Waddada cusub (ikhtiyaari)',
                  border: OutlineInputBorder(),
                ),
                items: [
                  const DropdownMenuItem<String?>(value: null, child: Text('Sidiisii u daa')),
                  for (final r in routes)
                    DropdownMenuItem<String?>(value: r.id, child: Text(r.name)),
                ],
                onChanged: (v) => setState(() => _routeId = v),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: _noteCtrl,
                decoration: const InputDecoration(
                  labelText: 'Sababta wareejinta',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 12),
              FilledButton(
                onPressed: _submitting || _destinationVehicleId == null ? null : _submit,
                child: Text(_submitting ? 'Waa la wareejinayaa...' : 'Xaqiiji Wareejinta'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
