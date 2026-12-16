import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { listExpenses, recordExpense } from "../../school-erp/api";
import { getStaff, listCrew, listStaff } from "./api";
import { PaySalariesDrawer } from "./PaySalariesDrawer";

vi.mock("../../school-erp/api", () => ({
  formatAmount: (amount: string, currency: string) => `${amount} ${currency}`,
  listExpenses: vi.fn(),
  recordExpense: vi.fn(),
  listCategories: vi.fn().mockResolvedValue({ data: [{ id: "cat-1", name: "Bus staff salaries", status: "active" }] }),
  createCategory: vi.fn(),
}));
vi.mock("./api", () => ({ listStaff: vi.fn(), getStaff: vi.fn(), listCrew: vi.fn() }));

const STAFF: Record<string, { monthlySalary: string | null; fullName: string }> = {
  a: { monthlySalary: "200.00", fullName: "Amina" },
  b: { monthlySalary: "150.00", fullName: "Bashir" },
  c: { monthlySalary: null, fullName: "Cali" },
};

describe("PaySalariesDrawer", () => {
  beforeEach(() => {
    vi.mocked(listStaff).mockResolvedValue({
      data: Object.keys(STAFF).map((id) => ({ id })),
      page: { total: 3 },
    } as never);
    vi.mocked(getStaff).mockImplementation(async (id) => ({ id, organizationId: "org", ...STAFF[id] }) as never);
    vi.mocked(listCrew).mockResolvedValue([{ vehicleId: "bus-1" }] as never);
    // Bashir is already paid for whatever month is shown.
    vi.mocked(listExpenses).mockImplementation(async (params) => {
      const reference = String(params.filters.reference);
      return { data: reference.startsWith("SALARY-b-") ? [{ reference, isVoided: false }] : [] } as never;
    });
    vi.mocked(recordExpense).mockResolvedValue({} as never);
  });

  it("pays only the unpaid staff who have a salary, against their bus", async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <PaySalariesDrawer open onClose={vi.fn()} />
      </QueryClientProvider>,
    );

    await userEvent.click(await screen.findByRole("button", { name: "Pay 1 · 200.00 USD" }));

    await waitFor(() => expect(recordExpense).toHaveBeenCalledTimes(1));
    expect(recordExpense).toHaveBeenCalledWith(
      expect.objectContaining({
        amount: "200.00",
        vehicleId: "bus-1",
        categoryId: "cat-1",
        reference: expect.stringMatching(/^SALARY-a-\d{4}-\d{2}$/),
      }),
    );
  });
});
