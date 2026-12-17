import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../network/api_client.dart';
import '../network/api_exception.dart';
import '../push/push_service.dart';
import '../storage/secure_token_storage.dart';
import 'auth_repository.dart';
import 'auth_session.dart';
import 'principal.dart';

sealed class AuthState {
  const AuthState();
}

/// Startup: checking secure storage for a refresh token before deciding where to go.
class AuthInitial extends AuthState {
  const AuthInitial();
}

class AuthUnauthenticated extends AuthState {
  /// True when the app signed the person out because the session could not be renewed.
  final bool sessionExpired;
  const AuthUnauthenticated({this.sessionExpired = false});
}

class AuthAuthenticated extends AuthState {
  final AuthSession session;
  const AuthAuthenticated(this.session);
}

class AuthController extends StateNotifier<AuthState> {
  final AuthRepository _authRepository;
  final SecureTokenStorage _tokenStorage;
  final ApiClient _apiClient;
  final PushService _push;

  AuthController(
    this._authRepository,
    this._tokenStorage,
    this._apiClient,
    this._push,
  ) : super(const AuthInitial()) {
    _apiClient.onUnauthorized = _renewSession;
    _restoreSession();
  }

  Future<void> _restoreSession() async {
    final refreshToken = await _tokenStorage.readRefreshToken();
    if (refreshToken == null) {
      state = const AuthUnauthenticated();
      return;
    }
    try {
      await _applySession(await _authRepository.refresh(refreshToken));
    } on ApiException catch (e) {
      if (e.isNetwork) {
        // Offline at startup: check if a cached session exists to keep the user authenticated
        // rather than kicking them out to the login screen.
        final cached = await _tokenStorage.readSession();
        if (cached != null) {
          _apiClient.setAccessToken(cached.accessToken);
          state = AuthAuthenticated(cached);
          debugPrint(
            '[AuthController] Restored session from cache for user ${cached.principal.userId}. Triggering push registration...',
          );
          _push.register().catchError((error, stackTrace) {
            debugPrint(
              '[AuthController] Push registration on cached session restore failed: $error, stack: $stackTrace',
            );
          });
          return;
        }
        state = const AuthUnauthenticated();
        return;
      }
      // Signed out only when the server REFUSED the token (revoked, expired, bad). A busy or
      // failing server (5xx, 429) is not a reason to make someone type their password again: keep
      // the token and let them in on the saved session; the next request renews it.
      final refused = e.statusCode == 400 || e.statusCode == 401 || e.statusCode == 403;
      if (!refused) {
        final cached = await _tokenStorage.readSession();
        if (cached != null) {
          _apiClient.setAccessToken(cached.accessToken);
          state = AuthAuthenticated(cached);
          return;
        }
        state = const AuthUnauthenticated();
        return;
      }
      await _tokenStorage.clear();
      state = const AuthUnauthenticated();
    } catch (e) {
      final cached = await _tokenStorage.readSession();
      if (cached != null) {
        _apiClient.setAccessToken(cached.accessToken);
        state = AuthAuthenticated(cached);
        debugPrint(
          '[AuthController] Restored session from fallback cache for user ${cached.principal.userId}. Triggering push registration...',
        );
        _push.register().catchError((error, stackTrace) {
          debugPrint(
            '[AuthController] Push registration on fallback session restore failed: $error, stack: $stackTrace',
          );
        });
        return;
      }
      await _tokenStorage.clear();
      state = const AuthUnauthenticated();
    }
  }

  /// Called by [ApiClient] when a request answers 401. The refresh token rotates on every
  /// use, so the new one replaces the stored one before anything else happens.
  Future<bool> _renewSession() async {
    final current = state;
    if (current is! AuthAuthenticated) return false;
    try {
      final session = await _authRepository.refresh(
        current.session.refreshToken,
      );
      await _applySession(session);
      return true;
    } on ApiException catch (e) {
      // Only a refusal ends the session; a server hiccup does not.
      final refused = e.statusCode == 400 || e.statusCode == 401 || e.statusCode == 403;
      if (!refused) return false;
      await _signOutLocally(sessionExpired: true);
      return false;
    } catch (_) {
      return false;
    }
  }

  Future<void> login({
    required String identifier,
    required String password,
  }) async {
    final session = await _authRepository.login(
      identifier: identifier,
      password: password,
    );
    await _applySession(session);
  }

  /// Public method to explicitly trigger push token registration.
  Future<void> registerPushToken() async {
    final current = state;
    if (current is AuthAuthenticated) {
      debugPrint(
        '[AuthController] Explicit push registration requested for user ${current.session.principal.userId}.',
      );
      try {
        await _push.register();
      } catch (e, s) {
        debugPrint(
          '[AuthController] Explicit push registration failed: $e, stack: $s',
        );
      }
    }
  }

  /// Replaces the password. Forced changes clear `isPasswordChangeRequired`; voluntary
  /// changes verify [currentPassword] on the server.
  Future<void> changePassword(
    String newPassword, {
    String? currentPassword,
  }) async {
    await _authRepository.changePassword(
      newPassword,
      currentPassword: currentPassword,
    );
    final current = state;
    if (current is AuthAuthenticated) {
      final old = current.session;
      final updated = AuthSession(
        accessToken: old.accessToken,
        refreshToken: old.refreshToken,
        principal: Principal(
          userId: old.principal.userId,
          role: old.principal.role,
          organizationId: old.principal.organizationId,
          isPasswordChangeRequired: false,
        ),
      );
      await _tokenStorage.saveSession(updated);
      state = AuthAuthenticated(updated);
    }
  }

  Future<void> logout() async {
    final current = state;
    if (current is AuthAuthenticated) {
      await _push.unregister().catchError((e, s) {
        debugPrint('[AuthController] Push unregister failed on logout: $e, stack: $s');
      });
      try {
        await _authRepository.logout(current.session.refreshToken);
      } catch (_) {
        // Best effort: a failed server-side revoke must never block the local sign-out.
      }
    }
    await _signOutLocally();
  }

  Future<void> _signOutLocally({bool sessionExpired = false}) async {
    await _tokenStorage.clear();
    await _apiClient.clearCache();
    _apiClient.clearAccessToken();
    state = AuthUnauthenticated(sessionExpired: sessionExpired);
  }

  Future<void> _applySession(AuthSession session) async {
    await _tokenStorage.saveRefreshToken(session.refreshToken);
    await _tokenStorage.saveSession(session);
    _apiClient.setAccessToken(session.accessToken);
    final wasSignedIn = state is AuthAuthenticated;
    state = AuthAuthenticated(session);
    if (!wasSignedIn) {
      debugPrint(
        '[AuthController] Sign-in complete for user ${session.principal.userId}. Triggering push registration...',
      );
      _push.register().catchError((error, stackTrace) {
        debugPrint(
          '[AuthController] Push registration failed post-login: $error, stack: $stackTrace',
        );
      });
    }
  }
}

final apiClientProvider = Provider<ApiClient>((ref) => ApiClient());

final secureTokenStorageProvider = Provider<SecureTokenStorage>(
  (ref) => const SecureTokenStorage(),
);

final authRepositoryProvider = Provider<AuthRepository>((ref) {
  return AuthRepository(ref.watch(apiClientProvider));
});

final authControllerProvider = StateNotifierProvider<AuthController, AuthState>(
  (ref) {
    return AuthController(
      ref.watch(authRepositoryProvider),
      ref.watch(secureTokenStorageProvider),
      ref.watch(apiClientProvider),
      ref.watch(pushServiceProvider),
    );
  },
);

/// The signed-in principal, or null.
final principalProvider = Provider<Principal?>((ref) {
  final state = ref.watch(authControllerProvider);
  return state is AuthAuthenticated ? state.session.principal : null;
});

final userProfileProvider = FutureProvider.autoDispose<UserProfile>((ref) {
  ref.watch(principalProvider);
  return ref.watch(authRepositoryProvider).profile();
});
