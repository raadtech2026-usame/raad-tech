# ADR-0070: Vehicle Type, Service Mode and the Daily-Fare Bus

## Status

**Accepted** (user directive 2026-12-20). Builds on ADR-0047 (`daily_vehicle` income) and ADR-0052
(operating closures); amends neither.

## Context

A vehicle was only a plate, a label, a capacity and a status. Nothing said whether it was a school
bus or a small car, and nothing separated a bus that carries enrolled students (billed monthly)
from one that earns a fixed fare every day. Daily collections existed only as hand-entered
`Income(daily_vehicle)` rows, so the system could not say that a day was *missing*: a forgotten
entry looked the same as a day with no work.

The owner's rules: every vehicle is **either** monthly **or** daily, never both; a daily bus's fare
is fixed, the administrator may change it, and the report must show expected against collected
and what is missing; days off (a weekday, a breakdown) are exceptions; daily income stays apart
from the students' monthly bus finance.

## Decision

1. **`vehicles.vehicle_type`** (`school_bus`/`minibus`/`van`/`car`) and **`vehicles.service_mode`**
   (`monthly_students`/`daily_fare`). Additive, defaulting to what every existing vehicle already
   was (`school_bus`, `monthly_students`). The type is a label and grants nothing.
2. **`school_erp.VehicleDailyFare`** (`erp_vehicle_daily_fares`, one per bus) holds only what is
   *expected*: a list of rates (fee, working weekdays, `effective_from`), the bus's own off days,
   and an optional end date. Rates and off days are JSON text on the row: short lists only ever
   read with their bus.
3. **Collected is the existing `Income(daily_vehicle)`.** No collection is stored twice, no
   Profit & Loss figure moves, and `student_revenue` is untouched.
4. **A change of fare is a new rate, never an edit.** Past days keep the fare in force on them.
   A change may not reach into a closed month (ADR-0065): setting a fare from a date refuses when
   any month from that date on is closed; marking a day off refuses when its month is closed.
5. **A day is expected** when a rate is in force, its weekday is a working day, the bus has no off
   day, the organization has no operating closure (ADR-0052, read through `OperatingDaysPort`), the
   day is not after today and not after the end date. A day expected and not fully collected is
   `missing` (or `partial`); nothing is silently dropped.
6. **The shortfall is summed per day**, `max(expected − collected, 0)`, so one generous day never
   hides a missed one (the `balance_due` clamp lesson, ADR-0040).
7. **Only a `daily_fare` bus can be given a fare** (`VehicleServicePort`, answered by
   `fleet_device`; a bus of another organization is a 404).
8. Routes under `/school-finance/daily-fares` (list, report, set fare, mark/clear off day, stop),
   permissions `school_erp.vehicle_daily_fares.list` (org_admin and the four RAAD staff roles) and
   `.manage` (org_admin). A catalogue report `org.daily_fares`. Frontend: a "Daily buses" tab on the
   organization finance page, and type/service on the vehicle forms and list.

## Consequences

- Nothing is expected from any bus until an Org Admin sets a fare: no existing figure changes.
- **Students and daily buses (amendment, same day).** Assigning a student to a `daily_fare` bus is
  refused (409) through `transport_ops`' `VehicleServiceModePort`. The reverse is not enforced:
  switching a bus that already has students to `daily_fare` leaves them on its monthly invoices
  until moved (`fleet_device` cannot read assignments). The edit form says so.
- **School closures do not apply to daily buses (amendment, 2026-12-20, user decision).** A
  closure (ADR-0052, e.g. a school holiday) is school-wide and used to mark every daily-bus day
  "Closed" with nothing expected and no way to record a collection. A daily bus may run on a school
  holiday, so only the bus's own days off excuse it; `OperatingDaysPort`, the adapter and the
  `closed` day status were removed. Months closed for the books (ADR-0065) still block fare changes.
- **Reminders (amendment, same day).** A job (`remind_missing_daily_fares`, hourly, on by default,
  `RAAD_WORKERS__DAILY_FARE_REMINDERS=false` disables it) tells every active Org Admin of an
  organization which of its daily buses had days up to *yesterday* without the full fare, once
  per day (`reminded_through`, migration `e2f3a4b5c6d7`). It looks back 7 days at most, ignores off
  days and closures, and never includes today. Days are UTC dates.
- **Seven days a week (amendment, 2027-01-01, user decision).** The fare form no longer asks for
  working days: a daily bus works all seven, and a day it does not work is marked off one day at a
  time ("Day off" on the bus's row), which removes it from what is expected. The API still takes
  `weekdays`. A fare saved earlier keeps its own days until it is saved again, so no past figure
  moves by itself.
- **Correcting a collection (amendment, 2027-01-01).** The Days list offers "Edit or undo" on any
  day with money. It uses the existing income update and void: undo voids the entry with a reason
  (never deletes it) and the day becomes missing again. Both are refused in a closed month.
- Closures are organization-wide (ADR-0052). A bus-specific absence is an off day.
- The report is capped at 366 days and refuses mixed currencies, as every finance total does.
- **Not verified against PostgreSQL**: the migration SQL was generated offline and the repository
  has no integration test, because no database was reachable when this was written. Run
  `alembic upgrade head`, `alembic check` and the integration suite before deploying.
