import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/auth/auth_state.dart';
import '../../core/config/env.dart';
import '../../core/l10n/strings.dart';
import '../../shared/widgets.dart';

/// One sign-in screen for both roles. The server decides the role; the app routes on it.
class LoginScreen extends ConsumerStatefulWidget {
  final bool sessionExpired;
  const LoginScreen({super.key, this.sessionExpired = false});

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _identifierController = TextEditingController();
  final _passwordController = TextEditingController();
  bool _isSubmitting = false;
  bool _showPassword = false;
  String? _errorMessage;

  @override
  void dispose() {
    _identifierController.dispose();
    _passwordController.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final s = ref.read(stringsProvider);
    final configurationError = Env.releaseConfigurationError;
    if (configurationError != null) {
      setState(() => _errorMessage = configurationError);
      return;
    }
    setState(() {
      _isSubmitting = true;
      _errorMessage = null;
    });
    try {
      await ref
          .read(authControllerProvider.notifier)
          .login(
            identifier: _identifier,
            password: _passwordController.text,
          );
      debugPrint(
        '[LoginScreen] Login completed successfully; push registration triggered via auth controller.',
      );
    } catch (error) {
      if (mounted) setState(() => _errorMessage = errorMessage(error, s));
    } finally {
      if (mounted) setState(() => _isSubmitting = false);
    }
  }

  /// Digits only (or empty) means a phone number: the +252 prefix is then shown and added for
  /// the person, so they never type it. Anything with a letter or "@" is an email address.
  bool get _isPhone => RegExp(r'^[0-9 ]*$').hasMatch(_identifierController.text);

  String get _identifier {
    final raw = _identifierController.text.trim();
    if (!_isPhone || raw.isEmpty) return raw;
    final digits = raw.replaceAll(' ', '').replaceFirst(RegExp(r'^0+'), '');
    return '+252$digits';
  }

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(stringsProvider);
    final language = ref.watch(languageProvider);
    final message =
        _errorMessage ?? (widget.sessionExpired ? s.sessionExpired : null);
    final scheme = Theme.of(context).colorScheme;
    return Scaffold(
      backgroundColor: Theme.of(context).scaffoldBackgroundColor,
      body: SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            // Brand header: the logo's blue deepening into night, a green road line under it.
            Container(
              padding: EdgeInsets.fromLTRB(
                24,
                MediaQuery.of(context).padding.top + 44,
                24,
                56,
              ),
              decoration: const BoxDecoration(
                gradient: LinearGradient(
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                  colors: [Color(0xFF1E63FF), Color(0xFF0B2E8A)],
                ),
                borderRadius: BorderRadius.vertical(bottom: Radius.circular(36)),
              ),
              child: Column(
                children: [
                  Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: Colors.white,
                      borderRadius: BorderRadius.circular(24),
                    ),
                    child: Image.asset(
                      'assets/logo-raad.png',
                      height: 64,
                      semanticLabel: 'RAAD',
                    ),
                  ),
                  const SizedBox(height: 18),
                  const Text(
                    'RAAD',
                    style: TextStyle(
                      color: Colors.white,
                      fontSize: 30,
                      fontWeight: FontWeight.w800,
                      letterSpacing: 4,
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    s.signInSubtitle,
                    textAlign: TextAlign.center,
                    style: const TextStyle(color: Color(0xFFD6E2FF), fontSize: 14),
                  ),
                  const SizedBox(height: 14),
                  Container(
                    width: 56,
                    height: 4,
                    decoration: BoxDecoration(
                      color: RaadColors.green,
                      borderRadius: BorderRadius.circular(4),
                    ),
                  ),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(24, 28, 24, 24),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  TextField(
                    controller: _identifierController,
                    decoration: InputDecoration(
                      labelText: s.identifierLabel,
                      prefixIcon: const Icon(Icons.person_outline_rounded),
                      // The prefix is part of the field while a number is being typed.
                      prefixText: _isPhone ? '+252 ' : null,
                      prefixStyle: TextStyle(
                        color: scheme.onSurface,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    keyboardType: TextInputType.emailAddress,
                    textInputAction: TextInputAction.next,
                    autocorrect: false,
                    enabled: !_isSubmitting,
                    onChanged: (_) => setState(() {}),
                  ),
                  const SizedBox(height: 16),
                  TextField(
                    controller: _passwordController,
                    decoration: InputDecoration(
                      labelText: s.passwordLabel,
                      prefixIcon: const Icon(Icons.lock_outline_rounded),
                      suffixIcon: IconButton(
                        icon: Icon(
                          _showPassword
                              ? Icons.visibility_off_rounded
                              : Icons.visibility_rounded,
                        ),
                        onPressed: () =>
                            setState(() => _showPassword = !_showPassword),
                      ),
                    ),
                    obscureText: !_showPassword,
                    enabled: !_isSubmitting,
                    onSubmitted: (_) => _submit(),
                  ),
                  if (message != null) ...[
                    const SizedBox(height: 16),
                    Container(
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: scheme.error.withValues(alpha: 0.08),
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(color: scheme.error.withValues(alpha: 0.3)),
                      ),
                      child: Row(
                        children: [
                          Icon(Icons.error_outline_rounded, color: scheme.error, size: 20),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Text(message, style: TextStyle(color: scheme.error)),
                          ),
                        ],
                      ),
                    ),
                  ],
                  const SizedBox(height: 24),
                  FilledButton(
                    onPressed: _isSubmitting ? null : _submit,
                    child: _isSubmitting
                        ? const SizedBox(
                            height: 20,
                            width: 20,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : Text(s.signIn),
                  ),
                  const SizedBox(height: 28),
                  Center(
                    child: SegmentedButton<String>(
                      segments: [
                        ButtonSegment(value: 'so', label: Text(s.somali)),
                        ButtonSegment(value: 'en', label: Text(s.english)),
                      ],
                      selected: {language},
                      showSelectedIcon: false,
                      onSelectionChanged: (value) =>
                          ref.read(languageProvider.notifier).state = value.first,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
