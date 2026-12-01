import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";

vi.mock("./api", () => ({
  listDriverVehicles: vi.fn(),
  listDriverTransferTargetVehicles: vi.fn(),
  listDriverStudents: vi.fn(),
  listMyDriverRosterChanges: vi.fn(),
  listDriverRoutes: vi.fn(),
  lookupDriverParentByPhone: vi.fn(),
  enrollDriverStudents: vi.fn(),
  searchDriverTransferCandidates: vi.fn(),
  transferDriverStudent: vi.fn(),
  removeDriverStudent: vi.fn(),
  assignStudentStop: vi.fn(),
}));

import * as api from "./api";
import { DriverStudentsPage } from "./DriverStudentsPage";

function renderPage() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <DriverStudentsPage />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

describe("DriverStudentsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listDriverVehicles).mockResolvedValue([
      { id: "01JBUS1", plateNo: "AA-100", label: "Bus 1" },
    ]);
    vi.mocked(api.listDriverTransferTargetVehicles).mockResolvedValue([
      { id: "01JBUS1", plateNo: "AA-100", label: "Bus 1" },
      { id: "01JBUS2", plateNo: "BB-200", label: "Bus 2" },
    ]);
    vi.mocked(api.listDriverStudents).mockResolvedValue([
      {
        id: "01JSTU1",
        fullName: "Amina Hassan",
        currentRouteName: "KM4",
        currentStopName: "Tarabuunka",
        vehicleId: "01JBUS1",
        vehicleLabel: "Bus 1 (AA-100)",
        parentId: "01JPAR1",
        parentName: "Halima Ali",
        parentPhone: "+252615550001",
      },
    ]);
    vi.mocked(api.listMyDriverRosterChanges).mockResolvedValue([]);
    vi.mocked(api.listDriverRoutes).mockResolvedValue([
      { id: "01JROUTE1", name: "KM4", stopCount: 0, stops: [] },
    ]);
  });

  it("shows existing parent match warning and exposes NO fee field when adding a student", async () => {
    const user = userEvent.setup();
    vi.mocked(api.lookupDriverParentByPhone).mockResolvedValue({
      found: true,
      parentId: "01JPAR1",
      fullName: "Halima Ali",
      phone: "+252615550001",
      alternatePhone: null,
      address: null,
      emergencyContactName: null,
      emergencyContactPhone: null,
      existingVehicleIds: ["01JBUS2"],
      existingVehicleLabels: ["Bus 2 (BB-200)"],
      children: [
        {
          studentId: "01JSTU_OLD",
          fullName: "Yusuf Ali",
          status: "active",
          vehicleId: "01JBUS2",
          vehiclePlateNo: "BB-200",
          vehicleLabel: "Bus 2",
        },
      ],
    });

    renderPage();
    expect(await screen.findByText("Amina Hassan")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /add student/i }));
    expect(screen.queryByText(/monthly fee/i)).not.toBeInTheDocument();

    const phoneInputs = screen.getAllByPlaceholderText("612345678");
    await user.type(phoneInputs[0], "615550001");

    await waitFor(
      () => {
        expect(screen.getByText(/Lambarkan waxaa hore u leh waalidka/i)).toBeInTheDocument();
      },
      { timeout: 2500 },
    );
    expect(screen.getByText(/Hal Qoys = Hal Bas/)).toBeInTheDocument();
  });
});
