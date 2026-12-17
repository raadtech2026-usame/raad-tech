import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:raad_mobile/features/admin/admin_data.dart';
import 'package:raad_mobile/features/admin/admin_people_screen.dart';

import 'support.dart';

void main() {
  testWidgets('students and parents are listed and searchable', (tester) async {
    final admin = FakeAdminRepository()
      ..studentList = const [
        AdminStudent(id: 's1', fullName: 'Amina Ali', status: 'active'),
        AdminStudent(id: 's2', fullName: 'Bashir Nur', status: 'disabled'),
      ]
      ..parentList = const [
        AdminParent(id: 'p1', fullName: 'Ali Farah', phone: '+252611111111'),
      ];
    await tester.pumpWidget(
      testApp(
        const AdminPeopleScreen(),
        repository: FakeRepository(),
        admin: admin,
        role: 'org_admin',
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Amina Ali'), findsOneWidget);
    expect(find.text('Bashir Nur'), findsOneWidget);

    await tester.enterText(find.byType(TextField), 'bashir');
    await tester.pump();
    expect(find.text('Amina Ali'), findsNothing);
    expect(find.text('Bashir Nur'), findsOneWidget);

    await tester.tap(find.text('Parents'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '');
    await tester.pump();
    expect(find.text('Ali Farah'), findsOneWidget);
  });
}
