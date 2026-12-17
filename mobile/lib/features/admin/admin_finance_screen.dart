import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/l10n/strings.dart';
import '../../shared/widgets.dart';
import 'admin_data.dart';
import 'admin_payment_notices_screen.dart';
import 'admin_screens.dart';

/// Pillar 1: School ERP Finance (Parent-Centric Billing & Payment Collection).
/// In accordance with ADR-0042 & ADR-0047, invoices are billed to Parents (bundling
/// all children enrolled per family). Supports batch monthly invoicing and inline payment recording.
class AdminFinanceScreen extends ConsumerStatefulWidget {
  const AdminFinanceScreen({super.key});

  @override
  ConsumerState<AdminFinanceScreen> createState() => _AdminFinanceScreenState();
}

class _AdminFinanceScreenState extends ConsumerState<AdminFinanceScreen> {
  String _statusFilter = 'all'; // all, unpaid, partial, paid, overdue
  String? _selectedVehicleId; // null or 'all' for all buses

  Future<void> _refresh() async {
    ref.invalidate(adminFinanceSummaryProvider);
    ref.invalidate(adminParentInvoicesProvider);
    ref.invalidate(adminParentInvoicesByBusProvider);
    ref.invalidate(adminVehiclesListProvider);
    await ref.read(adminFinanceSummaryProvider.future);
  }

  void _confirmGenerateMonthlyInvoices(Strings s) {
    final now = DateTime.now();
    final period =
        '${now.year}-${now.month.toString().padLeft(2, '0')}';

    showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(s.adminGenerateMonthlyInvoices),
        content: Text(
          'Ma hubtaa inaad doonayso inaad dalbato dhammaan biilasha waalidiinta ee bisha $period?',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: Text(s.cancel),
          ),
          FilledButton(
            onPressed: () async {
              Navigator.pop(ctx);
              try {
                final generated = await ref
                    .read(adminRepositoryProvider)
                    .generateMonthlyParentInvoices(period);
                if (!mounted) return;
                showNotice(
                  context,
                  '${generated.length} ${s.adminInvoicesGenerated}',
                );
                _refresh();
              } catch (e) {
                if (!mounted) return;
                showNotice(context, errorMessage(e, s), isError: true);
              }
            },
            child: Text(s.confirm),
          ),
        ],
      ),
    );
  }

  void _showRecordPaymentSheet([AdminParentInvoice? preselectedInvoice]) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) =>
          _RecordParentPaymentSheet(initialInvoice: preselectedInvoice),
    ).then((_) => _refresh());
  }

  void _showBulkBusPaymentSheet(
    AdminVehicle vehicle,
    List<AdminParentInvoice> payableInvoices,
  ) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => _BulkBusPaymentSheet(
        vehicle: vehicle,
        payableInvoices: payableInvoices,
      ),
    ).then((_) => _refresh());
  }

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(stringsProvider);
    final summaryAsync = ref.watch(adminFinanceSummaryProvider);
    final vehiclesAsync = ref.watch(adminVehiclesListProvider);
    final invoicesAsync = _selectedVehicleId != null && _selectedVehicleId != 'all'
        ? ref.watch(adminParentInvoicesByBusProvider(_selectedVehicleId))
        : ref.watch(adminParentInvoicesProvider);

    return Scaffold(
      appBar: AppBar(
        title: Text(s.adminFinanceOverviewTitle),
        actions: adminTopActions(context, ref, onRefresh: _refresh),
      ),
      floatingActionButton: FloatingActionButton.extended(
        icon: const Icon(Icons.add_card_rounded),
        label: Text(s.adminRecordPayment),
        onPressed: () => _showRecordPaymentSheet(),
      ),
      body: RefreshIndicator(
        onRefresh: _refresh,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 80),
          children: [
            // KPI Overview Cards
            summaryAsync.when(
              loading: () => const Center(
                child: Padding(
                  padding: EdgeInsets.symmetric(vertical: 24),
                  child: CircularProgressIndicator(),
                ),
              ),
              error: (err, _) => SectionCard(
                child: Row(
                  children: [
                    const Icon(Icons.error_outline_rounded,
                        color: RaadColors.red),
                    const SizedBox(width: 12),
                    Expanded(child: Text(errorMessage(err, s))),
                    OutlinedButton(onPressed: _refresh, child: Text(s.retry)),
                  ],
                ),
              ),
              data: (summary) => _FinanceKpis(summary: summary),
            ),
            const SizedBox(height: 16),

            // Quick Actions: Batch generate monthly invoices & Record payment
            Row(
              children: [
                Expanded(
                  child: ElevatedButton.icon(
                    icon: const Icon(Icons.receipt_long_rounded, size: 18),
                    label: Text(
                      s.adminGenerateMonthlyInvoices,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                    style: ElevatedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(vertical: 12),
                    ),
                    onPressed: () => _confirmGenerateMonthlyInvoices(s),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: OutlinedButton.icon(
                    icon: const Icon(Icons.payments_outlined, size: 18),
                    label: Text(
                      s.adminRecordPayment,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                    style: OutlinedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(vertical: 12),
                    ),
                    onPressed: () => _showRecordPaymentSheet(),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            SectionCard(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
              onTap: () => Navigator.of(context).push(
                MaterialPageRoute<void>(builder: (_) => const AdminPaymentNoticesScreen()),
              ),
              child: Row(
                children: [
                  Container(
                    width: 40,
                    height: 40,
                    decoration: BoxDecoration(
                      color: RaadColors.blue.withValues(alpha: 0.10),
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: const Icon(Icons.sms_outlined, color: RaadColors.blue, size: 20),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Text(
                      s.noticesTitle,
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                  Icon(Icons.chevron_right_rounded, color: context.muted),
                ],
              ),
            ),
            const SizedBox(height: 20),

            // Invoices Section Header
            Row(
              children: [
                Expanded(
                  child: Text(
                    s.adminParentInvoicesTitle,
                    style: const TextStyle(
                        fontSize: 17, fontWeight: FontWeight.bold),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),

            // Bus Filter Dropdown (Filter per bus)
            Container(
              margin: const EdgeInsets.only(bottom: 10),
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 2),
              decoration: BoxDecoration(
                color: Theme.of(context).colorScheme.surfaceContainerLow,
                borderRadius: BorderRadius.circular(18),
                boxShadow: [
                  BoxShadow(
                    color: const Color(0xFF1E63FF).withValues(alpha: 0.08),
                    blurRadius: 14,
                    offset: const Offset(0, 6),
                  ),
                ],
              ),
              child: DropdownButtonHideUnderline(
                child: DropdownButton<String>(
                  isExpanded: true,
                  value: _selectedVehicleId ?? 'all',
                  icon: const Icon(Icons.keyboard_arrow_down_rounded),
                  items: [
                    DropdownMenuItem(
                      value: 'all',
                      child: Row(
                        children: [
                          const Icon(Icons.directions_bus_rounded,
                              size: 20, color: RaadColors.brandPrimary),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Text(
                              s.adminFilterAllBuses,
                              style: const TextStyle(
                                  fontWeight: FontWeight.w600, fontSize: 13.5),
                            ),
                          ),
                        ],
                      ),
                    ),
                    for (final v in (vehiclesAsync.valueOrNull ?? <AdminVehicle>[]))
                      DropdownMenuItem(
                        value: v.id,
                        child: Row(
                          children: [
                            const Icon(Icons.directions_bus_outlined,
                                size: 20, color: Colors.blueGrey),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Text(
                                v.displayName,
                                style: const TextStyle(
                                    fontWeight: FontWeight.w600, fontSize: 13.5),
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                          ],
                        ),
                      ),
                  ],
                  onChanged: (val) {
                    setState(() => _selectedVehicleId = val);
                  },
                ),
              ),
            ),

            // Parent Invoice Items & Status Filters
            invoicesAsync.when(
              loading: () => const Center(
                child: Padding(
                  padding: EdgeInsets.symmetric(vertical: 32),
                  child: CircularProgressIndicator(),
                ),
              ),
              error: (err, _) => SectionCard(
                child: Text(errorMessage(err, s)),
              ),
              data: (invoices) {
                final totalInBus = invoices.length;
                final paidInBus = invoices.where((i) => i.isPaid).length;
                final partialInBus = invoices.where((i) => i.isPartiallyPaid).length;
                final unpaidInBus = invoices.where((i) => i.isUnpaid).length;
                AdminVehicle? selectedVehicle;
                if (_selectedVehicleId != null && _selectedVehicleId != 'all') {
                  for (final v
                      in (vehiclesAsync.valueOrNull ?? const <AdminVehicle>[])) {
                    if (v.id == _selectedVehicleId) {
                      selectedVehicle = v;
                      break;
                    }
                  }
                }
                final payableInBus = invoices
                    .where((inv) =>
                        !inv.isPaid &&
                        (double.tryParse(inv.balanceDue) ?? 0) > 0)
                    .toList();

                final filtered = invoices.where((inv) {
                  if (_statusFilter == 'all') return true;
                  if (_statusFilter == 'unpaid') return inv.isUnpaid;
                  if (_statusFilter == 'partial') return inv.isPartiallyPaid;
                  if (_statusFilter == 'paid') return inv.isPaid;
                  if (_statusFilter == 'overdue') return inv.isOverdue;
                  return inv.status.toLowerCase() == _statusFilter;
                }).toList();

                return Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    // Status breakdown summary strip for this bus
                    Container(
                      margin: const EdgeInsets.only(bottom: 10),
                      padding: const EdgeInsets.symmetric(
                          horizontal: 10, vertical: 8),
                      decoration: BoxDecoration(
                        color: Theme.of(context)
                            .colorScheme
                            .surfaceContainerLowest,
                        borderRadius: BorderRadius.circular(10),
                        border: Border.all(
                          color: Theme.of(context)
                              .colorScheme
                              .outlineVariant
                              .withValues(alpha: 0.35),
                        ),
                      ),
                      child: Row(
                        mainAxisAlignment: MainAxisAlignment.spaceAround,
                        children: [
                          _StatPill(
                            label: 'Waalidiin',
                            value: '$totalInBus',
                            color: RaadColors.brandPrimary,
                          ),
                          _StatPill(
                            label: 'Bixiyay',
                            value: '$paidInBus',
                            color: RaadColors.green,
                          ),
                          _StatPill(
                            label: 'Qayb',
                            value: '$partialInBus',
                            color: Colors.orange,
                          ),
                          _StatPill(
                            label: 'Aan Bixin',
                            value: '$unpaidInBus',
                            color: RaadColors.red,
                          ),
                        ],
                      ),
                    ),

                    if (selectedVehicle case final chosenVehicle?
                        when payableInBus.isNotEmpty)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 10),
                        child: FilledButton.icon(
                          icon: const Icon(Icons.done_all_rounded, size: 18),
                          label: Text(
                            '${s.adminBulkPayBus} (${payableInBus.length})',
                          ),
                          style: FilledButton.styleFrom(
                            backgroundColor: RaadColors.green,
                            foregroundColor: Colors.white,
                            padding: const EdgeInsets.symmetric(vertical: 12),
                          ),
                          onPressed: () => _showBulkBusPaymentSheet(
                            chosenVehicle,
                            payableInBus,
                          ),
                        ),
                      ),

                    // Filter Chips with dynamic counts
                    SingleChildScrollView(
                      scrollDirection: Axis.horizontal,
                      child: Row(
                        children: [
                          _filterChip('${s.adminFilterAll} ($totalInBus)', 'all'),
                          const SizedBox(width: 6),
                          _filterChip('Aan Bixin ($unpaidInBus)', 'unpaid'),
                          const SizedBox(width: 6),
                          _filterChip('${s.adminFilterPartial} ($partialInBus)', 'partial'),
                          const SizedBox(width: 6),
                          _filterChip('${s.adminInvoiceStatusPaid} ($paidInBus)', 'paid'),
                          const SizedBox(width: 6),
                          _filterChip(s.adminInvoiceStatusOverdue, 'overdue'),
                        ],
                      ),
                    ),
                    const SizedBox(height: 12),

                    if (filtered.isEmpty)
                      SectionCard(
                        padding: const EdgeInsets.symmetric(
                            vertical: 36, horizontal: 16),
                        child: Center(
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Icon(Icons.receipt_outlined,
                                  size: 40, color: context.muted),
                              const SizedBox(height: 12),
                              Text(
                                s.emptyState,
                                style: TextStyle(
                                    color: context.muted, fontSize: 14),
                              ),
                            ],
                          ),
                        ),
                      )
                    else
                      for (final inv in filtered)
                        _ParentInvoiceCard(
                          invoice: inv,
                          onRecordPayment: () => _showRecordPaymentSheet(inv),
                        ),
                  ],
                );
              },
            ),
          ],
        ),
      ),
    );
  }

  Widget _filterChip(String label, String value) {
    final selected = _statusFilter == value;
    return ChoiceChip(
      label: Text(
        label,
        style: TextStyle(
          fontSize: 12,
          fontWeight: selected ? FontWeight.bold : FontWeight.normal,
        ),
      ),
      selected: selected,
      onSelected: (val) {
        if (val) setState(() => _statusFilter = value);
      },
    );
  }
}

class _FinanceKpis extends ConsumerWidget {
  final AdminFinanceSummary summary;
  const _FinanceKpis({required this.summary});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = ref.watch(stringsProvider);
    final billed = double.tryParse('${summary.billedAmount}') ?? 0;
    final collected = double.tryParse('${summary.collectedAmount}') ?? 0;
    final share = billed <= 0 ? 0.0 : (collected / billed).clamp(0.0, 1.0);
    return Column(
      children: [
        // The one number a school looks at first: how much of what it billed has come in.
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(20),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(26),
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
              Text(
                s.adminTotalCollected,
                style: const TextStyle(color: Color(0xFFD6E2FF), fontSize: 13),
              ),
              const SizedBox(height: 4),
              Text(
                '\$${summary.collectedAmount}',
                style: const TextStyle(
                  color: Colors.white,
                  fontSize: 34,
                  fontWeight: FontWeight.w800,
                  letterSpacing: -1,
                ),
              ),
              const SizedBox(height: 12),
              ClipRRect(
                borderRadius: BorderRadius.circular(8),
                child: LinearProgressIndicator(
                  value: share,
                  minHeight: 8,
                  backgroundColor: Colors.white.withValues(alpha: 0.2),
                  valueColor: const AlwaysStoppedAnimation(RaadColors.green),
                ),
              ),
              const SizedBox(height: 8),
              Text(
                s.collectedOfBilled(summary.paidInvoiceCount, summary.invoiceCount),
                style: const TextStyle(color: Color(0xFFD6E2FF), fontSize: 12.5),
              ),
            ],
          ),
        ),
        const SizedBox(height: 12),
        Row(
          children: [
            Expanded(
              child: _KpiBox(
                title: s.adminTotalBilled,
                amount: '\$${summary.billedAmount}',
                icon: Icons.account_balance_wallet_outlined,
                color: RaadColors.blue,
                countLabel: s.invoicesCount(summary.invoiceCount),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: _KpiBox(
                title: s.adminTotalOutstanding,
                amount: '\$${summary.outstandingAmount}',
                icon: Icons.pending_actions_rounded,
                color: RaadColors.amber,
                countLabel: s.overdueCount(summary.overdueInvoiceCount),
              ),
            ),
          ],
        ),
      ],
    );
  }
}

class _KpiBox extends StatelessWidget {
  final String title;
  final String amount;
  final IconData icon;
  final Color color;
  final String countLabel;

  const _KpiBox({
    required this.title,
    required this.amount,
    required this.icon,
    required this.color,
    required this.countLabel,
  });

  @override
  Widget build(BuildContext context) {
    return SectionCard(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                title,
                style: TextStyle(
                  fontSize: 12.5,
                  fontWeight: FontWeight.w600,
                  color: context.muted,
                ),
              ),
              Icon(icon, size: 20, color: color),
            ],
          ),
          const SizedBox(height: 8),
          Text(
            amount,
            style: const TextStyle(
              fontSize: 22,
              fontWeight: FontWeight.w800,
              letterSpacing: -0.5,
            ),
          ),
          const SizedBox(height: 4),
          Text(
            countLabel,
            style: TextStyle(fontSize: 11.5, color: context.muted),
          ),
        ],
      ),
    );
  }
}

class _StatPill extends StatelessWidget {
  final String label;
  final String value;
  final Color color;

  const _StatPill({
    required this.label,
    required this.value,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          value,
          style: TextStyle(
            fontWeight: FontWeight.bold,
            fontSize: 15,
            color: color,
          ),
        ),
        const SizedBox(height: 2),
        Text(
          label,
          style: TextStyle(fontSize: 11, color: context.muted),
        ),
      ],
    );
  }
}

class _ParentInvoiceCard extends ConsumerWidget {
  final AdminParentInvoice invoice;
  final VoidCallback onRecordPayment;

  const _ParentInvoiceCard({
    required this.invoice,
    required this.onRecordPayment,
  });

  Color _statusColor(AdminParentInvoice inv) {
    if (inv.isPaid) return RaadColors.green;
    if (inv.isPartiallyPaid) return Colors.orange;
    if (inv.isOverdue) return RaadColors.red;
    return RaadColors.red;
  }

  String _statusLabel(AdminParentInvoice inv) {
    if (inv.isPaid) return 'BIXIYAY';
    if (inv.isPartiallyPaid) return 'QAYB BIXIYAY';
    if (inv.isOverdue) return 'DHAAFTAY';
    return 'AAN BIXIN';
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = ref.watch(stringsProvider);
    final color = _statusColor(invoice);
    final isSettled = invoice.isPaid || double.tryParse(invoice.balanceDue) == 0;

    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      elevation: 0.5,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        invoice.parentName,
                        style: const TextStyle(
                            fontWeight: FontWeight.bold, fontSize: 16),
                        overflow: TextOverflow.ellipsis,
                      ),
                      if (invoice.parentPhone != null &&
                          invoice.parentPhone!.isNotEmpty)
                        Text(
                          invoice.parentPhone!,
                          style: TextStyle(fontSize: 12, color: context.muted),
                        ),
                    ],
                  ),
                ),
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                  decoration: BoxDecoration(
                    color: color.withValues(alpha: 0.12),
                    borderRadius: BorderRadius.circular(6),
                  ),
                  child: Text(
                    _statusLabel(invoice),
                    style: TextStyle(
                      color: color,
                      fontWeight: FontWeight.bold,
                      fontSize: 11,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Row(
              children: [
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                  decoration: BoxDecoration(
                    color: Colors.blue.withValues(alpha: 0.08),
                    borderRadius: BorderRadius.circular(4),
                  ),
                  child: Text(
                    '${invoice.childrenCount} ${s.adminChildrenEnrolled}',
                    style: const TextStyle(
                        fontSize: 11.5,
                        fontWeight: FontWeight.w600,
                        color: Colors.blue),
                  ),
                ),
                const SizedBox(width: 8),
                Icon(Icons.calendar_month_outlined,
                    size: 14, color: context.muted),
                const SizedBox(width: 4),
                Text(
                  'Bisha: ${invoice.period}',
                  style: TextStyle(color: context.muted, fontSize: 12),
                ),
              ],
            ),
            if (invoice.lines.isNotEmpty) ...[
              const SizedBox(height: 8),
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: Theme.of(context)
                      .colorScheme
                      .surfaceContainerHighest
                      .withValues(alpha: 0.4),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Column(
                  children: [
                    for (final line in invoice.lines)
                      Padding(
                        padding: const EdgeInsets.symmetric(vertical: 2),
                        child: Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Text(
                              line.studentName,
                              style: const TextStyle(fontSize: 12.5),
                            ),
                            Text(
                              '\$${line.amount}',
                              style: const TextStyle(
                                  fontSize: 12.5, fontWeight: FontWeight.w600),
                            ),
                          ],
                        ),
                      ),
                  ],
                ),
              ),
            ],
            const Divider(height: 18),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      '${s.adminAmountDollars}: \$${invoice.totalAmount}',
                      style: const TextStyle(
                          fontWeight: FontWeight.w600, fontSize: 13),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      'Dhiman: \$${invoice.balanceDue}',
                      style: TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.bold,
                        color: isSettled ? RaadColors.green : RaadColors.red,
                      ),
                    ),
                  ],
                ),
                if (!isSettled)
                  ElevatedButton.icon(
                    icon: const Icon(Icons.payment_rounded, size: 15),
                    label: Text(s.adminRecordPayment,
                        style: const TextStyle(fontSize: 12)),
                    style: ElevatedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 10, vertical: 8),
                      minimumSize: Size.zero,
                    ),
                    onPressed: onRecordPayment,
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _RecordParentPaymentSheet extends ConsumerStatefulWidget {
  final AdminParentInvoice? initialInvoice;
  const _RecordParentPaymentSheet({this.initialInvoice});

  @override
  ConsumerState<_RecordParentPaymentSheet> createState() =>
      _RecordParentPaymentSheetState();
}

class _RecordParentPaymentSheetState
    extends ConsumerState<_RecordParentPaymentSheet> {
  final _amountController = TextEditingController();
  final _referenceController = TextEditingController();
  final _notesController = TextEditingController();
  String? _selectedInvoiceId;
  String _paymentMethod = 'EVC Plus';
  bool _submitting = false;

  final _methods = const [
    'EVC Plus',
    'Zaad',
    'Sahal',
    'Kaash (Cash)',
    'Bank',
  ];

  @override
  void initState() {
    super.initState();
    if (widget.initialInvoice != null) {
      _selectedInvoiceId = widget.initialInvoice!.id;
      _amountController.text = widget.initialInvoice!.balanceDue;
    }
  }

  @override
  void dispose() {
    _amountController.dispose();
    _referenceController.dispose();
    _notesController.dispose();
    super.dispose();
  }

  final String _idempotencyKey = AdminRepository.newIdempotencyKey();

  Future<void> _submit() async {
    final s = ref.read(stringsProvider);
    if (_selectedInvoiceId == null || _selectedInvoiceId!.isEmpty) {
      showNotice(context, 'Dooro qaansheegta', isError: true);
      return;
    }
    final amount = double.tryParse(_amountController.text.trim());
    if (amount == null || amount <= 0) {
      showNotice(context, 'Gali cadad sax ah', isError: true);
      return;
    }

    setState(() => _submitting = true);
    try {
      await ref.read(adminRepositoryProvider).recordParentPayment(
            invoiceId: _selectedInvoiceId!,
            amount: amount,
            method: _paymentMethod,
            reference: _referenceController.text.trim(),
            notes: _notesController.text.trim(),
            idempotencyKey: _idempotencyKey,
          );
      if (mounted) {
        showNotice(context,
            'Lacag-bixinta waalidka si guul leh ayaa loo diiwaangeliyay');
        Navigator.of(context).pop();
      }
    } catch (err) {
      if (mounted) {
        showNotice(context, errorMessage(err, s), isError: true);
      }
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(stringsProvider);
    final invoicesAsync = ref.watch(adminParentInvoicesProvider);

    return Container(
      decoration: BoxDecoration(
        color: Theme.of(context).scaffoldBackgroundColor,
        borderRadius: const BorderRadius.vertical(top: Radius.circular(20)),
      ),
      padding: EdgeInsets.only(
        left: 20,
        right: 20,
        top: 20,
        bottom: MediaQuery.of(context).viewInsets.bottom + 24,
      ),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text(
                  s.adminRecordPayment,
                  style: const TextStyle(
                      fontSize: 18, fontWeight: FontWeight.bold),
                ),
                IconButton(
                  icon: const Icon(Icons.close_rounded),
                  onPressed: () => Navigator.of(context).pop(),
                ),
              ],
            ),
            const Divider(),
            const SizedBox(height: 8),

            // Select Parent Invoice
            invoicesAsync.when(
              loading: () => const LinearProgressIndicator(),
              error: (e, _) => Text(errorMessage(e, s)),
              data: (invoices) {
                final payable = invoices
                    .where((i) =>
                        !i.isPaid &&
                        (double.tryParse(i.balanceDue) ?? 0) > 0)
                    .toList();

                return DropdownButtonFormField<String>(
                  decoration: InputDecoration(
                    labelText: s.adminParentInvoicesTitle,
                    prefixIcon: const Icon(Icons.receipt_long_rounded),
                    border: const OutlineInputBorder(),
                  ),
                  initialValue: _selectedInvoiceId,
                  items: [
                    for (final inv in (payable.isEmpty &&
                            widget.initialInvoice != null
                        ? [widget.initialInvoice!]
                        : payable))
                      DropdownMenuItem(
                        value: inv.id,
                        child: Text(
                          '${inv.parentName} - Dhiman: \$${inv.balanceDue}',
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                  ],
                  onChanged: (val) {
                    setState(() {
                      _selectedInvoiceId = val;
                      final match =
                          invoices.firstWhere((i) => i.id == val);
                      _amountController.text = match.balanceDue;
                    });
                  },
                );
              },
            ),
            const SizedBox(height: 12),

            // Payment Amount
            TextField(
              controller: _amountController,
              keyboardType:
                  const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(
                labelText: s.adminAmountDollars,
                prefixIcon: const Icon(Icons.attach_money_rounded),
                border: const OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 12),

            // Method Picker
            DropdownButtonFormField<String>(
              decoration: InputDecoration(
                labelText: s.adminPaymentMethod,
                prefixIcon: const Icon(Icons.account_balance_wallet_rounded),
                border: const OutlineInputBorder(),
              ),
              initialValue: _paymentMethod,
              items: [
                for (final m in _methods)
                  DropdownMenuItem(value: m, child: Text(m)),
              ],
              onChanged: (val) {
                if (val != null) setState(() => _paymentMethod = val);
              },
            ),
            const SizedBox(height: 12),

            // Reference / Transaction ID
            TextField(
              controller: _referenceController,
              decoration: InputDecoration(
                labelText: s.adminReferenceCode,
                prefixIcon: const Icon(Icons.tag_rounded),
                border: const OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 12),

            // Notes
            TextField(
              controller: _notesController,
              maxLines: 2,
              decoration: InputDecoration(
                labelText: s.adminNotes,
                prefixIcon: const Icon(Icons.note_alt_outlined),
                border: const OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 20),

            ElevatedButton(
              onPressed: _submitting ? null : _submit,
              style: ElevatedButton.styleFrom(
                padding: const EdgeInsets.symmetric(vertical: 14),
              ),
              child: _submitting
                  ? const SizedBox(
                      height: 20,
                      width: 20,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : Text(s.save),
            ),
          ],
        ),
      ),
    );
  }
}

class _BulkBusPaymentSheet extends ConsumerStatefulWidget {
  final AdminVehicle vehicle;
  final List<AdminParentInvoice> payableInvoices;

  const _BulkBusPaymentSheet({
    required this.vehicle,
    required this.payableInvoices,
  });

  @override
  ConsumerState<_BulkBusPaymentSheet> createState() =>
      _BulkBusPaymentSheetState();
}

class _BulkBusPaymentSheetState extends ConsumerState<_BulkBusPaymentSheet> {
  final _referenceController = TextEditingController();
  final _notesController = TextEditingController();
  String _paymentMethod = 'EVC Plus';
  bool _submitting = false;

  static const _methods = [
    'EVC Plus',
    'Zaad',
    'Sahal',
    'Kaash (Cash)',
    'Bank',
  ];

  @override
  void dispose() {
    _referenceController.dispose();
    _notesController.dispose();
    super.dispose();
  }

  final String _idempotencyKey = AdminRepository.newIdempotencyKey();

  Future<void> _submit() async {
    final s = ref.read(stringsProvider);
    setState(() => _submitting = true);
    try {
      final result = await ref
          .read(adminRepositoryProvider)
          .bulkRecordBusPayments(
            vehicleId: widget.vehicle.id,
            method: _paymentMethod,
            reference: _referenceController.text.trim().isEmpty
                ? null
                : _referenceController.text.trim(),
            notes: _notesController.text.trim().isEmpty
                ? null
                : _notesController.text.trim(),
            idempotencyKey: _idempotencyKey,
          );
      if (!mounted) return;
      final paidCount = result['paid_count'] ?? widget.payableInvoices.length;
      final totalAmount = result['total_amount'] ?? '0.00';
      showNotice(
        context,
        '${s.adminBulkPayBus}: $paidCount biil (\$$totalAmount)',
      );
      Navigator.pop(context);
    } catch (e) {
      if (mounted) {
        showNotice(context, errorMessage(e, s), isError: true);
      }
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(stringsProvider);
    double totalDue = 0;
    for (final inv in widget.payableInvoices) {
      totalDue += double.tryParse(inv.balanceDue) ?? 0;
    }

    return Container(
      decoration: BoxDecoration(
        color: Theme.of(context).scaffoldBackgroundColor,
        borderRadius: const BorderRadius.vertical(top: Radius.circular(20)),
      ),
      padding: EdgeInsets.fromLTRB(
        20,
        20,
        20,
        MediaQuery.of(context).viewInsets.bottom + 24,
      ),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                const Icon(Icons.done_all_rounded, color: RaadColors.green),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        s.adminBulkPayBus,
                        style: const TextStyle(
                          fontSize: 17,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      Text(
                        widget.vehicle.displayName,
                        style: TextStyle(fontSize: 12.5, color: context.muted),
                      ),
                    ],
                  ),
                ),
                IconButton(
                  icon: const Icon(Icons.close_rounded),
                  onPressed: () => Navigator.pop(context),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Container(
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: RaadColors.green.withValues(alpha: 0.10),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text(
                    '${widget.payableInvoices.length} biil aan la bixin',
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                  Text(
                    '\$${totalDue.toStringAsFixed(2)}',
                    style: const TextStyle(
                      fontSize: 16,
                      fontWeight: FontWeight.w800,
                      color: RaadColors.green,
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 14),
            DropdownButtonFormField<String>(
              decoration: InputDecoration(
                labelText: s.adminPaymentMethod,
                prefixIcon: const Icon(Icons.account_balance_wallet_rounded),
                border: const OutlineInputBorder(),
              ),
              initialValue: _paymentMethod,
              items: [
                for (final m in _methods)
                  DropdownMenuItem(value: m, child: Text(m)),
              ],
              onChanged: (val) {
                if (val != null) setState(() => _paymentMethod = val);
              },
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _referenceController,
              decoration: InputDecoration(
                labelText: s.adminReferenceCode,
                prefixIcon: const Icon(Icons.tag_rounded),
                border: const OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _notesController,
              maxLines: 2,
              decoration: InputDecoration(
                labelText: s.adminNotes,
                prefixIcon: const Icon(Icons.note_alt_outlined),
                border: const OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 18),
            FilledButton.icon(
              onPressed: _submitting ? null : _submit,
              style: FilledButton.styleFrom(
                backgroundColor: RaadColors.green,
                foregroundColor: Colors.white,
                padding: const EdgeInsets.symmetric(vertical: 14),
              ),
              icon: _submitting
                  ? const SizedBox(
                      height: 18,
                      width: 18,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: Colors.white,
                      ),
                    )
                  : const Icon(Icons.check_rounded),
              label: Text(s.save),
            ),
          ],
        ),
      ),
    );
  }
}
