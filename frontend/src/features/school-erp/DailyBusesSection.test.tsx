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
  markDailyFareOffDay: vi.fn(),
  clearDailyFareOffDay: vi.fn(),
}));

import {
  getDailyFareReport,
  listDailyBuses,
  listDailyFares,
  recordIncome,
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
        closedDays: 0,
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

  it("offers no writing actions to a viewer who cannot manage", async () => {
    vi.mocked(getDailyFareReport).mockResolvedValue(report());
    renderSection(false);
    await screen.findByText("T-100 · Bus 7");
    expect(screen.queryByRole("button", { name: /fare/i })).not.toBeInTheDocument();
  });
});
