import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/auth/auth_state.dart';
import '../../core/config/env.dart';
import '../../core/l10n/strings.dart';
import '../../core/theme/theme_mode.dart';
import '../../shared/widgets.dart';
import 'forgot_password_screen.dart';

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
    final dark = Theme.of(context).brightness == Brightness.dark;
    final ink = dark ? Colors.white : const Color(0xFF0B1230);
    final muted = dark ? const Color(0xFFA9B6D8) : const Color(0xFF55618A);

    return Scaffold(
      body: Container(
        decoration: BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: dark
                ? const [Color(0xFF0B1224), Color(0xFF111C3D)]
                : const [Color(0xFFF2F6FF), Color(0xFFD9E5FF)],
          ),
        ),
        child: Stack(
          children: [
            // Soft background shapes, the same glassy bubbles as the design reference.
            _Bubble(top: -90, left: -80, size: 240, dark: dark),
            _Bubble(top: 210, right: -70, size: 150, dark: dark),
            _Bubble(bottom: -70, left: -50, size: 190, dark: dark),
            _Bubble(bottom: -110, right: -70, size: 260, dark: dark),
            SafeArea(
              child: Center(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.fromLTRB(28, 12, 28, 24),
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 420),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Align(
                          alignment: Alignment.centerRight,
                          child: _SoftIconButton(
                            dark: dark,
                            icon: dark ? Icons.light_mode_rounded : Icons.dark_mode_rounded,
                            tooltip: dark ? s.themeLight : s.themeDark,
                            onTap: () => ref
                                .read(themeModeProvider.notifier)
                                .set(dark ? ThemeMode.light : ThemeMode.dark),
                          ),
                        ),
                        const SizedBox(height: 4),
                        Center(
                          child: Container(
                            padding: const EdgeInsets.all(22),
                            decoration: BoxDecoration(
                              color: dark ? const Color(0xFF16213F) : Colors.white.withValues(alpha: 0.85),
                              borderRadius: BorderRadius.circular(36),
                              border: Border.all(
                                color: dark ? const Color(0xFF2A3B6E) : Colors.white,
                                width: 1.5,
                              ),
                              boxShadow: [
                                BoxShadow(
                                  color: const Color(0xFF1E63FF).withValues(alpha: dark ? 0.25 : 0.18),
                                  blurRadius: 36,
                                  offset: const Offset(0, 16),
                                ),
                              ],
                            ),
                            child: Image.asset('assets/logo-raad.png', height: 84, semanticLabel: 'RAAD'),
                          ),
                        ),
                        const SizedBox(height: 22),
                        Text(
                          s.welcomeBack,
                          textAlign: TextAlign.center,
                          style: TextStyle(
                            color: ink,
                            fontSize: 30,
                            fontWeight: FontWeight.w800,
                            letterSpacing: -0.5,
                          ),
                        ),
                        const SizedBox(height: 6),
                        Text(
                          s.signInToContinue,
                          textAlign: TextAlign.center,
                          style: TextStyle(color: muted, fontSize: 14, letterSpacing: 0.4),
                        ),
                        const SizedBox(height: 26),
                        _SoftField(
                          dark: dark,
                          child: TextField(
                            controller: _identifierController,
                            decoration: _fieldDecoration(
                              label: s.identifierLabel,
                              icon: Icons.person_outline_rounded,
                              muted: muted,
                              prefixText: _isPhone ? '+252 ' : null,
                              prefixColor: ink,
                            ),
                            keyboardType: TextInputType.emailAddress,
                            textInputAction: TextInputAction.next,
                            autocorrect: false,
                            enabled: !_isSubmitting,
                            onChanged: (_) => setState(() {}),
                          ),
                        ),
                        const SizedBox(height: 14),
                        _SoftField(
                          dark: dark,
                          child: TextField(
                            controller: _passwordController,
                            decoration: _fieldDecoration(
                              label: s.passwordLabel,
                              icon: Icons.lock_outline_rounded,
                              muted: muted,
                              suffix: IconButton(
                                icon: Icon(
                                  _showPassword ? Icons.visibility_rounded : Icons.visibility_off_rounded,
                                  color: muted,
                                ),
                                onPressed: () => setState(() => _showPassword = !_showPassword),
                              ),
                            ),
                            obscureText: !_showPassword,
                            enabled: !_isSubmitting,
                            onSubmitted: (_) => _submit(),
                          ),
                        ),
                        if (message != null) ...[
                          const SizedBox(height: 14),
                          Container(
                            padding: const EdgeInsets.all(12),
                            decoration: BoxDecoration(
                              color: scheme.error.withValues(alpha: 0.08),
                              borderRadius: BorderRadius.circular(16),
                              border: Border.all(color: scheme.error.withValues(alpha: 0.3)),
                            ),
                            child: Row(
                              children: [
                                Icon(Icons.error_outline_rounded, color: scheme.error, size: 20),
                                const SizedBox(width: 10),
                                Expanded(child: Text(message, style: TextStyle(color: scheme.error))),
                              ],
                            ),
                          ),
                        ],
                        Align(
                          alignment: Alignment.centerRight,
                          child: TextButton(
                            onPressed: _isSubmitting
                                ? null
                                : () => Navigator.of(context).push(
                                      MaterialPageRoute<void>(
                                        builder: (_) => const ForgotPasswordScreen(),
                                      ),
                                    ),
                            child: Text(
                              s.forgotPassword,
                              style: const TextStyle(color: RaadColors.blue),
                            ),
                          ),
                        ),
                        const SizedBox(height: 8),
                        _GradientButton(
                          label: s.signIn,
                          busy: _isSubmitting,
                          onTap: _isSubmitting ? null : _submit,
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
                        const SizedBox(height: 22),
                        Text(
                          s.loginTagline,
                          textAlign: TextAlign.center,
                          style: TextStyle(
                            color: muted,
                            fontSize: 11,
                            letterSpacing: 2.4,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  InputDecoration _fieldDecoration({
    required String label,
    required IconData icon,
    required Color muted,
    String? prefixText,
    Color? prefixColor,
    Widget? suffix,
  }) {
    return InputDecoration(
      hintText: label,
      hintStyle: TextStyle(color: muted),
      prefixIcon: Icon(icon, color: muted),
      prefixText: prefixText,
      prefixStyle: TextStyle(color: prefixColor, fontWeight: FontWeight.w700),
      suffixIcon: suffix,
      filled: false,
      border: InputBorder.none,
      enabledBorder: InputBorder.none,
      focusedBorder: InputBorder.none,
      disabledBorder: InputBorder.none,
      contentPadding: const EdgeInsets.symmetric(vertical: 20, horizontal: 8),
    );
  }
}

/// A raised, rounded field surface: the soft look of the design reference.
class _SoftField extends StatelessWidget {
  final bool dark;
  final Widget child;
  const _SoftField({required this.dark, required this.child});

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: dark ? const Color(0xFF16213F) : Colors.white.withValues(alpha: 0.8),
        borderRadius: BorderRadius.circular(24),
        border: Border.all(color: dark ? const Color(0xFF26356A) : Colors.white, width: 1.5),
        boxShadow: [
          BoxShadow(
            color: const Color(0xFF1E63FF).withValues(alpha: dark ? 0.18 : 0.10),
            blurRadius: 20,
            offset: const Offset(0, 8),
          ),
        ],
      ),
      child: child,
    );
  }
}

class _SoftIconButton extends StatelessWidget {
  final bool dark;
  final IconData icon;
  final String tooltip;
  final VoidCallback onTap;
  const _SoftIconButton({
    required this.dark,
    required this.icon,
    required this.tooltip,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: tooltip,
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: onTap,
        child: Container(
          width: 48,
          height: 48,
          decoration: BoxDecoration(
            color: dark ? const Color(0xFF16213F) : Colors.white.withValues(alpha: 0.85),
            borderRadius: BorderRadius.circular(18),
            boxShadow: [
              BoxShadow(
                color: const Color(0xFF1E63FF).withValues(alpha: 0.14),
                blurRadius: 14,
                offset: const Offset(0, 6),
              ),
            ],
          ),
          child: Icon(icon, color: dark ? Colors.white : const Color(0xFF0B1230)),
        ),
      ),
    );
  }
}

class _GradientButton extends StatelessWidget {
  final String label;
  final bool busy;
  final VoidCallback? onTap;
  const _GradientButton({required this.label, required this.busy, required this.onTap});

  @override
  Widget build(BuildContext context) {
    return Opacity(
      opacity: onTap == null && !busy ? 0.6 : 1,
      child: InkWell(
        borderRadius: BorderRadius.circular(28),
        onTap: onTap,
        child: Container(
          height: 60,
          padding: const EdgeInsets.symmetric(horizontal: 12),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(28),
            gradient: const LinearGradient(
              colors: [Color(0xFF2F74FF), Color(0xFF1746C9)],
            ),
            boxShadow: [
              BoxShadow(
                color: const Color(0xFF1E63FF).withValues(alpha: 0.4),
                blurRadius: 24,
                offset: const Offset(0, 10),
              ),
            ],
          ),
          child: Row(
            children: [
              const SizedBox(width: 44),
              Expanded(
                child: Center(
                  child: busy
                      ? const SizedBox(
                          height: 22,
                          width: 22,
                          child: CircularProgressIndicator(strokeWidth: 2.4, color: Colors.white),
                        )
                      : Text(
                          label,
                          style: const TextStyle(
                            color: Colors.white,
                            fontSize: 19,
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                ),
              ),
              Container(
                width: 44,
                height: 44,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: Colors.white.withValues(alpha: 0.2),
                ),
                child: const Icon(Icons.arrow_forward_rounded, color: Colors.white),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _Bubble extends StatelessWidget {
  final double? top, bottom, left, right;
  final double size;
  final bool dark;
  const _Bubble({this.top, this.bottom, this.left, this.right, required this.size, required this.dark});

  @override
  Widget build(BuildContext context) {
    return Positioned(
      top: top,
      bottom: bottom,
      left: left,
      right: right,
      child: IgnorePointer(
        child: Container(
          width: size,
          height: size,
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            gradient: LinearGradient(
              begin: Alignment.topLeft,
              end: Alignment.bottomRight,
              colors: dark
                  ? [const Color(0xFF1B2B5C), const Color(0xFF0F1A3A)]
                  : [Colors.white.withValues(alpha: 0.9), const Color(0xFFBFD3FF)],
            ),
            border: Border.all(
              color: dark ? const Color(0xFF2A3B6E) : Colors.white,
              width: 2,
            ),
          ),
        ),
      ),
    );
  }
}
