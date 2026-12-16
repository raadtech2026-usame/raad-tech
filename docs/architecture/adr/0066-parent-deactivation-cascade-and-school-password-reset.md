# ADR-0066: Deactivating a parent disables their children; a school resets its own passwords

- Status: Accepted (user direction, 2026-12-16)
- Amends: ADR-0065 §5, ADR-0017 Amendment

## Decisions

1. **Deactivating a parent** ends each child's bus assignment and disables the child, in the same
   transaction. A child with **another active parent** is left as they are. Graduated and
   transferred children keep their record. Billing already stops (ADR-0063). Issued invoices
   stay debt until a person cancels them. **Reactivating the parent does not re-enable the
   children**: an Org Admin does that per child, and assigns a bus again.
2. **`org_admin` holds `iam.users.reset_password`**, limited by the repository scope (ADR-0021)
   to users of their own organization. A password can never be shown (only its hash is stored):
   a user changes their own, or an admin issues a new temporary one shown once.
