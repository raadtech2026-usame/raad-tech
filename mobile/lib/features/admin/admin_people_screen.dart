import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/l10n/strings.dart';
import '../../shared/widgets.dart';
import 'admin_data.dart';

/// Students and parents of the organization, as the web dashboard lists them (ADR-0067 §1):
/// search, see who is active, and switch a student on or off.
class AdminPeopleScreen extends ConsumerStatefulWidget {
  const AdminPeopleScreen({super.key});

  @override
  ConsumerState<AdminPeopleScreen> createState() => _AdminPeopleScreenState();
}

class _AdminPeopleScreenState extends ConsumerState<AdminPeopleScreen> {
  String _query = '';

  Future<void> _setStudentStatus(_Person student, bool activate) async {
    final s = ref.read(stringsProvider);
    final ok = await confirm(
      context,
      title: activate ? s.peopleActivateConfirm(student.fullName) : s.peopleDisableConfirm(student.fullName),
      s: s,
    );
    if (!ok || !mounted) return;
    try {
      await ref
          .read(adminRepositoryProvider)
          .updateStudentStatus(student.id, activate ? 'active' : 'disabled');
      ref.invalidate(adminStudentsProvider);
    } catch (e) {
      if (mounted) showNotice(context, errorMessage(e, s), isError: true);
    }
  }

  List<_Person> _filter(List<_Person> all) {
    final q = _query.trim().toLowerCase();
    if (q.isEmpty) return all;
    return all
        .where((p) => p.fullName.toLowerCase().contains(q) || (p.phone ?? '').contains(q))
        .toList();
  }

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(stringsProvider);
    return DefaultTabController(
      length: 2,
      child: Scaffold(
        appBar: AppBar(
          title: Text(s.peopleTitle),
          bottom: TabBar(tabs: [Tab(text: s.peopleStudents), Tab(text: s.peopleParents)]),
        ),
        body: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
              child: TextField(
                decoration: InputDecoration(
                  hintText: s.search,
                  prefixIcon: const Icon(Icons.search_rounded),
                ),
                onChanged: (v) => setState(() => _query = v),
              ),
            ),
            Expanded(
              child: TabBarView(
                children: [
                  _PeopleList(
                    value: ref.watch(adminStudentsProvider).whenData(
                          (all) => [
                            for (final x in all)
                              _Person(id: x.id, fullName: x.fullName, status: x.status),
                          ],
                        ),
                    onRetry: () => ref.invalidate(adminStudentsProvider),
                    filter: _filter,
                    trailing: (p) => Switch(
                      value: p.isActive,
                      onChanged: (on) => _setStudentStatus(p, on),
                    ),
                  ),
                  _PeopleList(
                    value: ref.watch(adminParentsProvider).whenData(
                          (all) => [
                            for (final x in all)
                              _Person(id: x.id, fullName: x.fullName, status: 'active', phone: x.phone),
                          ],
                        ),
                    onRetry: () => ref.invalidate(adminParentsProvider),
                    filter: _filter,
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

class _PeopleList extends ConsumerWidget {
  final AsyncValue<List<_Person>> value;
  final VoidCallback onRetry;
  final List<_Person> Function(List<_Person>) filter;
  final Widget Function(_Person)? trailing;
  const _PeopleList({
    required this.value,
    required this.onRetry,
    required this.filter,
    this.trailing,
  });

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = ref.watch(stringsProvider);
    return RefreshIndicator(
      onRefresh: () async => onRetry(),
      child: AsyncBody<List<_Person>>(
        value: value,
        onRetry: onRetry,
        builder: (all) {
          final people = filter(all);
          if (people.isEmpty) {
            return ListView(children: [SizedBox(height: 300, child: EmptyView(icon: Icons.people_outline_rounded, message: s.emptyState))]);
          }
          return ListView.separated(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
            itemCount: people.length,
            separatorBuilder: (_, __) => const SizedBox(height: 8),
            itemBuilder: (_, i) {
              final p = people[i];
              return SectionCard(
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
                child: ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: CircleAvatar(
                    backgroundColor: RaadColors.blue.withValues(alpha: 0.12),
                    child: Text(
                      p.fullName.isEmpty ? '?' : p.fullName.characters.first.toUpperCase(),
                      style: const TextStyle(color: RaadColors.blue, fontWeight: FontWeight.w800),
                    ),
                  ),
                  title: Text(p.fullName, style: const TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text(
                    [if (p.phone != null && p.phone!.isNotEmpty) p.phone!, p.status].join(' · '),
                  ),
                  trailing: trailing?.call(p),
                ),
              );
            },
          );
        },
      ),
    );
  }
}

class _Person {
  final String id;
  final String fullName;
  final String status;
  final String? phone;
  const _Person({required this.id, required this.fullName, required this.status, this.phone});

  bool get isActive => status == 'active';
}
