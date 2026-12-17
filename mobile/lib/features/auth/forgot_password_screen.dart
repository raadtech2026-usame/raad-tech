import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/l10n/strings.dart';
import '../../shared/widgets.dart';

/// "Forgot password" without a mail or SMS service: RAAD has none, and an unauthenticated
/// "send me a reset" endpoint would let anyone probe which numbers have accounts. What the
/// product actually supports is the school administrator resetting a password (ADR-0066), so this
/// screen prepares the request for that person and says nothing about whether the account exists.
class ForgotPasswordScreen extends ConsumerStatefulWidget {
  const ForgotPasswordScreen({super.key});

  @override
  ConsumerState<ForgotPasswordScreen> createState() => _ForgotPasswordScreenState();
}

class _ForgotPasswordScreenState extends ConsumerState<ForgotPasswordScreen> {
  final _who = TextEditingController();

  @override
  void dispose() {
    _who.dispose();
    super.dispose();
  }

  bool get _isPhone => RegExp(r'^[0-9 ]*$').hasMatch(_who.text);

  String get _identifier {
    final raw = _who.text.trim();
    if (!_isPhone || raw.isEmpty) return raw;
    return '+252${raw.replaceAll(' ', '').replaceFirst(RegExp(r'^0+'), '')}';
  }

  Future<void> _copy() async {
    final s = ref.read(stringsProvider);
    if (_identifier.isEmpty) return;
    await Clipboard.setData(ClipboardData(text: s.forgotMessage(_identifier)));
    if (mounted) showNotice(context, s.forgotCopied);
  }

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(stringsProvider);
    return Scaffold(
      appBar: AppBar(title: Text(s.forgotTitle)),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          Container(
            width: 72,
            height: 72,
            decoration: BoxDecoration(
              color: RaadColors.blue.withValues(alpha: 0.10),
              borderRadius: BorderRadius.circular(24),
            ),
            child: const Icon(Icons.lock_reset_rounded, color: RaadColors.blue, size: 36),
          ),
          const SizedBox(height: 18),
          Text(s.forgotExplain, style: TextStyle(color: context.muted, height: 1.4)),
          const SizedBox(height: 20),
          TextField(
            controller: _who,
            keyboardType: TextInputType.emailAddress,
            autocorrect: false,
            onChanged: (_) => setState(() {}),
            decoration: InputDecoration(
              labelText: s.identifierLabel,
              prefixIcon: const Icon(Icons.person_outline_rounded),
              prefixText: _isPhone ? '+252 ' : null,
            ),
          ),
          const SizedBox(height: 20),
          FilledButton.icon(
            onPressed: _identifier.isEmpty ? null : _copy,
            icon: const Icon(Icons.copy_rounded),
            label: Text(s.forgotCopy),
          ),
        ],
      ),
    );
  }
}
