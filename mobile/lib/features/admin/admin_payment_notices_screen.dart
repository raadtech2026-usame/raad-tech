import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/l10n/strings.dart';
import '../../shared/widgets.dart';
import 'admin_data.dart';

/// Payment messages (ADR-0068). The person who collects the money pastes the confirmation
/// message; the server reads it and records the payment only when nothing is in doubt. Anything
/// doubtful stays here as "needs review" with the reason, never guessed.
class AdminPaymentNoticesScreen extends ConsumerStatefulWidget {
  const AdminPaymentNoticesScreen({super.key});

  @override
  ConsumerState<AdminPaymentNoticesScreen> createState() => _AdminPaymentNoticesScreenState();
}

class _AdminPaymentNoticesScreenState extends ConsumerState<AdminPaymentNoticesScreen> {
  final _text = TextEditingController();
  bool _sending = false;

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final s = ref.read(stringsProvider);
    final body = _text.text.trim();
    if (body.length < 4) return;
    setState(() => _sending = true);
    try {
      final notice = await ref.read(adminRepositoryProvider).submitPaymentNotice(body);
      _text.clear();
      ref.invalidate(adminPaymentNoticesProvider);
      if (!mounted) return;
      showNotice(
        context,
        notice.duplicate
            ? s.noticesDuplicate
            : notice.status == 'applied'
                ? s.noticesApplied
                : notice.reason ?? s.noticesReview,
      );
    } catch (e) {
      if (mounted) showNotice(context, errorMessage(e, s), isError: true);
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  Future<void> _reject(PaymentNotice n) async {
    final s = ref.read(stringsProvider);
    final reason = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(s.noticesReject),
        content: TextField(controller: reason, decoration: InputDecoration(labelText: s.noticesRejectReason)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(s.cancel)),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text(s.save)),
        ],
      ),
    );
    final text = reason.text.trim();
    reason.dispose();
    if (ok != true || text.isEmpty || !mounted) return;
    try {
      await ref.read(adminRepositoryProvider).rejectPaymentNotice(n.id, text);
      ref.invalidate(adminPaymentNoticesProvider);
    } catch (e) {
      if (mounted) showNotice(context, errorMessage(e, s), isError: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(stringsProvider);
    final notices = ref.watch(adminPaymentNoticesProvider);
    return Scaffold(
      appBar: AppBar(title: Text(s.noticesTitle)),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Text(s.noticesHint),
          const SizedBox(height: 12),
          TextField(
            controller: _text,
            minLines: 3,
            maxLines: 6,
            maxLength: 1000,
            decoration: const InputDecoration(border: OutlineInputBorder()),
          ),
          FilledButton.icon(
            onPressed: _sending ? null : _send,
            icon: const Icon(Icons.send_rounded),
            label: Text(s.noticesSend),
          ),
          const SizedBox(height: 16),
          AsyncBody<List<PaymentNotice>>(
            value: notices,
            onRetry: () => ref.invalidate(adminPaymentNoticesProvider),
            builder: (items) {
              if (items.isEmpty) return Padding(padding: const EdgeInsets.all(24), child: Center(child: Text(s.noticesEmpty)));
              return Column(children: [for (final n in items) _tile(n, s)]);
            },
          ),
        ],
      ),
    );
  }

  Widget _tile(PaymentNotice n, Strings s) {
    final (label, color) = switch (n.status) {
      'applied' => (s.noticesApplied, Colors.green),
      'rejected' => (s.noticesRejected, Colors.grey),
      _ => (s.noticesReview, Colors.orange),
    };
    return Card(
      child: ListTile(
        title: Text('${n.amount ?? '?'} ${n.currency ?? ''} · ${n.senderPhone ?? '?'}'),
        subtitle: Text([label, if (n.reason != null) n.reason!].join(' · ')),
        leading: Icon(Icons.sms_outlined, color: color),
        trailing: n.status == 'needs_review'
            ? IconButton(icon: const Icon(Icons.block_rounded), tooltip: s.noticesReject, onPressed: () => _reject(n))
            : null,
      ),
    );
  }
}
