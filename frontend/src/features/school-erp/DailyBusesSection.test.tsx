import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  listDailyBuses: vi.fn(),
  listDailyFares: vi.fn(),
  getDailyFareReport: vi.fn(),
  setDailyFare: vi.fn(),
  recordIncome: vi.fn(),
  listIncome: vi.fn(),
  updateIncome: vi.fn(),
  voidIncome: vi.fn(),
  markDailyFareOffDay: vi.fn(),
  clearDailyFareOffDay: vi.fn(),
}));

import {
  getDailyFareReport,
  listDailyBuses,
  listDailyFares,
  listIncome,
  markDailyFareOffDay,
  recordIncome,
  setDailyFare,
  updateIncome,
  voidIncome,
  type DailyFareReport,
} from "./api";
import { DailyBusesSection } from "./DailyBusesSection";

const BUS = { id: "BUS1", label: "T-100 · Bus 7" };

function report(days: DailyFareReport["vehicles"][number]["days"] = []): DailyFareReport {
  return {
    start: "2026-12-01",
    end: "2026-12-10",
    currency: "USD",
    expectedAmount: "80.00",
    collectedAmount: "50.00",
    shortfallAmount: "30.00",
    expenseAmount: "12.00",
    netAmount: "38.00",
    missingDays: 3,
    vehicles: [
      {
        vehicleId: "BUS1",
        currency: "USD",
        expectedAmount: "80.00",
        collectedAmount: "50.00",
        shortfallAmount: "30.00",
        expenseAmount: "12.00",
        netAmount: "38.00",
        expectedDays: 8,
        collectedDays: 5,
        partialDays: 0,
        missingDays: 3,
        offDays: 0,
        days,
      },
    ],
  };
}

function renderSection(canManage = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DailyBusesSection canManage={canManage} />
    </QueryClientProvider>,
  );
}

describe("DailyBusesSection", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(listDailyBuses).mockResolvedValue([BUS]);
    vi.mocked(listDailyFares).mockResolvedValue([
      {
        vehicleId: "BUS1", currency: "USD", dailyFee: "10.00", weekdays: [0, 1, 2, 3, 4, 5],
        effectiveFrom: "2026-12-01", endedOn: null, upcomingEffectiveFrom: null,
        upcomingDailyFee: null, offDays: [],
      },
    ]);
  });

  it("shows expected, collected and missing per bus", async () => {
    vi.mocked(getDailyFareReport).mockResolvedValue(report());
    renderSection();
    expect(await screen.findByText("T-100 · Bus 7")).toBeInTheDocument();
    expect(screen.getByText(/10\.00.*\/ day/)).toBeInTheDocument();
    expect(await screen.findByText(/Missing/, { selector: "p *, p" })).toBeInTheDocument();
  });

  it("explains how to enable a daily bus when there is none", async () => {
    vi.mocked(listDailyBuses).mockResolvedValue([]);
    vi.mocked(getDailyFareReport).mockResolvedValue({ ...report(), vehicles: [] });
    renderSection();
    expect(await screen.findByText(/No vehicle is set to the daily-fare service/)).toBeInTheDocument();
  });

  it("records a missing day's collection as daily-vehicle income for that bus", async () => {
    vi.mocked(getDailyFareReport).mockResolvedValue(
      report([{ day: "2026-12-03", status: "missing", expected: "10.00", collected: "0.00", offReason: null }]),
    );
    vi.mocked(recordIncome).mockResolvedValue({} as never);
    renderSection();
    await userEvent.click(await screen.findByRole("button", { name: "Days" }));
    await userEvent.click(await screen.findByRole("button", { name: "Record collection" }));
    await userEvent.click(await screen.findByRole("button", { name: "Record" }));
    await waitFor(() =>
      expect(recordIncome).toHaveBeenCalledWith({
        amount: "10.00",
        currency: "USD",
        occurredOn: "2026-12-03",
        incomeType: "daily_vehicle",
        vehicleId: "BUS1",
      }),
    );
  });

  it("saves a fare for all seven days without asking for working days", async () => {
    vi.mocked(getDailyFareReport).mockResolvedValue(report());
    vi.mocked(setDailyFare).mockResolvedValue({} as never);
    renderSection();
    expect(await screen.findByText(/not Sun/)).toBeInTheDocument(); // an older Mon–Sat fare
    await userEvent.click(screen.getByRole("button", { name: "Change fare" }));
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save fare" }));
    await waitFor(() =>
      expect(setDailyFare).toHaveBeenCalledWith(
        "BUS1",
        expect.objectContaining({ dailyFee: "10.00", weekdays: [0, 1, 2, 3, 4, 5, 6] }),
      ),
    );
  });

  it("marks one day off straight from the bus's row", async () => {
    vi.mocked(getDailyFareReport).mockResolvedValue(report());
    vi.mocked(markDailyFareOffDay).mockResolvedValue({} as never);
    renderSection();
    await userEvent.click(await screen.findByRole("button", { name: "Day off" }));
    const now = new Date();
    const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    expect(screen.getByLabelText("Day")).toHaveValue(today);
    await userEvent.click(screen.getByRole("button", { name: "Mark day off" }));
    await waitFor(() =>
      expect(markDailyFareOffDay).toHaveBeenCalledWith("BUS1", { day: today, reason: "technical", note: null }),
    );
  });

  describe("correcting a recorded collection", () => {
    const COLLECTED = { day: "2026-12-03", status: "collected" as const, expected: "10.00", collected: "10.00", offReason: null };
    const entry = (id: string, over = {}) => ({
      id, organizationId: "ORG1", categoryId: "CAT1", amount: "10.00", currency: "USD",
      occurredOn: "2026-12-03", description: "Morning", reference: "R-1", vehicleId: "BUS1",
      incomeType: "daily_vehicle" as const, isVoided: false, voidedReason: null, ...over,
    });

    beforeEach(() => {
      vi.mocked(getDailyFareReport).mockResolvedValue(report([COLLECTED]));
      vi.mocked(listIncome).mockResolvedValue({
        data: [entry("INC1"), entry("INC2", { isVoided: true, amount: "99.00" })],
        pagination: { page: 1, pageSize: 100, total: 2, totalPages: 1 },
      } as never);
    });

    async function openDay() {
      renderSection();
      await userEvent.click(await screen.findByRole("button", { name: "Days" }));
      await userEvent.click(await screen.findByRole("button", { name: "Edit or undo" }));
    }

    it("asks only for that bus's live entries on that day", async () => {
      await openDay();
      expect(await screen.findAllByRole("button", { name: "Undo" })).toHaveLength(1);
      expect(vi.mocked(listIncome).mock.calls[0]![0].filters).toEqual({
        vehicle_id: "BUS1", occurred_on: "2026-12-03", income_type: "daily_vehicle",
      });
      expect(screen.queryByText(/99\.00/)).not.toBeInTheDocument();
    });

    it("edits the amount and keeps the fields the dialog does not show", async () => {
      vi.mocked(updateIncome).mockResolvedValue({} as never);
      await openDay();
      await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
      const amount = screen.getByLabelText("Corrected amount");
      await userEvent.clear(amount);
      expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
      await userEvent.type(amount, "8.50");
      await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
      await waitFor(() =>
        expect(updateIncome).toHaveBeenCalledWith("INC1", {
          amount: "8.50", currency: "USD", occurredOn: "2026-12-03", incomeType: "daily_vehicle",
          vehicleId: "BUS1", categoryId: "CAT1", description: "Morning", reference: "R-1",
        }),
      );
    });

    it("undoes the collection with a reason", async () => {
      vi.mocked(voidIncome).mockResolvedValue({} as never);
      await openDay();
      await userEvent.click(await screen.findByRole("button", { name: "Undo" }));
      await userEvent.click(screen.getByRole("button", { name: "Undo collection" }));
      await waitFor(() => expect(voidIncome).toHaveBeenCalledWith("INC1", "Entered by mistake"));
    });

    it("is not offered to a viewer who cannot manage", async () => {
      renderSection(false);
      await userEvent.click(await screen.findByRole("button", { name: "Days" }));
      await screen.findByText("2026-12-03");
      expect(screen.queryByRole("button", { name: "Edit or undo" })).not.toBeInTheDocument();
    });
  });

  it("offers no writing actions to a viewer who cannot manage", async () => {
    vi.mocked(getDailyFareReport).mockResolvedValue(report());
    renderSection(false);
    await screen.findByText("T-100 · Bus 7");
    expect(screen.queryByRole("button", { name: /fare/i })).not.toBeInTheDocument();
  });
});
