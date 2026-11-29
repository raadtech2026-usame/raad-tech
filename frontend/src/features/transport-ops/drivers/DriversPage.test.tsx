import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { OffsetPage } from "../../../shared/api/types";

vi.mock("./api", () => ({
  listDrivers: vi.fn(),
  getDriver: vi.fn(),
  registerDriver: vi.fn(),
  updateDriver: vi.fn(),
  updateDriverStatus: vi.fn(),
  listOrganizationsForPicker: vi.fn(),
}));

vi.mock("../staff/api", () => ({
  listStaffDocuments: vi.fn().mockResolvedValue([]),
  listCrew: vi.fn().mockResolvedValue([]),
  listVehiclesForPicker: vi.fn().mockResolvedValue([]),
  listStaff: vi.fn().mockResolvedValue({ data: [], page: { total: 0, page: 1, pageSize: 100 } }),
  listStaffRoles: vi.fn().mockResolvedValue([]),
  listRoutesForPicker: vi.fn().mockResolvedValue([]),
  assignToBus: vi.fn(),
  endCrewAssignment: vi.fn(),
  downloadStaffDocumentAttachment: vi.fn().mockResolvedValue(undefined),
}));

import * as api from "./api";
import * as staffApi from "../staff/api";
import { useAuthStore } from "../../../shared/stores/authStore";
import { DriversPage } from "./DriversPage";

const DRIVER_SUMMARY: api.DriverSummary = {
  id: "01ARZ3NDEKTSV4RRFFQ69G5FDR",
  licenseNo: "DL-00231",
  status: "active",
  staffId: "01ARZ3NDEKTSV4RRFFQ69G5FST",
  fullName: "Ahmed Yusuf",
};

const DRIVER_DETAIL: api.Driver = {
  id: "01ARZ3NDEKTSV4RRFFQ69G5FDR",
  organizationId: "01ARZ3NDEKTSV4RRFFQ69G5FBW",
  userId: "01ARZ3NDEKTSV4RRFFQ69G5FGA",
  licenseNo: "DL-00231",
  status: "active",
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-02T00:00:00Z",
  staffId: "01ARZ3NDEKTSV4RRFFQ69G5FST",
};

function pageOf<T>(data: T[], total: number): OffsetPage<T> {
  return { data, page: { total, page: 1, pageSize: 25 } };
}

function renderPage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <DriversPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("DriversPage", () => {
  beforeEach(() => {
    useAuthStore.setState({
      principal: { userId: "u1", role: "founder", organizationId: null, regionIds: [] },
      accessToken: "t",
      refreshToken: "r",
      status: "authenticated",
      error: null,
    });
    vi.mocked(api.listDrivers).mockReset();
    vi.mocked(api.getDriver).mockReset().mockResolvedValue(DRIVER_DETAIL);
    vi.mocked(api.updateDriverStatus).mockReset();
    vi.mocked(api.updateDriver).mockReset();
    vi.mocked(staffApi.listCrew).mockReset().mockResolvedValue([]);
    vi.mocked(staffApi.listVehiclesForPicker).mockReset().mockResolvedValue([]);
    vi.mocked(staffApi.listStaffDocuments).mockReset().mockResolvedValue([]);
    vi.mocked(staffApi.downloadStaffDocumentAttachment).mockReset().mockResolvedValue(undefined);
    vi.mocked(api.listOrganizationsForPicker)
      .mockReset()
      .mockResolvedValue([{ id: "01ARZ3NDEKTSV4RRFFQ69G5FBW", name: "Green Valley School" }]);
  });

  it("renders skeleton state while loading, then the fetched drivers (license no + status only)", async () => {
    let resolvePage!: (value: OffsetPage<api.DriverSummary>) => void;
    vi.mocked(api.listDrivers).mockReturnValue(
      new Promise((resolve) => {
        resolvePage = resolve;
      }),
    );

    renderPage();

    expect(document.querySelector("table")).toBeInTheDocument();
    expect(screen.queryByText("DL-00231")).not.toBeInTheDocument();

    resolvePage(pageOf([DRIVER_SUMMARY], 1));

    await waitFor(() => expect(screen.getByText("DL-00231")).toBeInTheDocument());
    expect(within(screen.getByRole("table")).getByText("Active")).toBeInTheDocument();
  });

  it("shows an empty state when there are no drivers", async () => {
    vi.mocked(api.listDrivers).mockResolvedValue(pageOf([], 0));

    renderPage();

    await waitFor(() => expect(screen.getByText("No drivers yet")).toBeInTheDocument());
  });

  it("shows an honest error state when the request fails", async () => {
    vi.mocked(api.listDrivers).mockRejectedValue(new Error("network down"));

    renderPage();

    await waitFor(() => expect(screen.getByText("Could not load drivers")).toBeInTheDocument());
  });

  it("opens the detail drawer and fetches the full driver record for the richer fields", async () => {
    vi.mocked(api.listDrivers).mockResolvedValue(pageOf([DRIVER_SUMMARY], 1));

    renderPage();
    await waitFor(() => expect(screen.getByText("DL-00231")).toBeInTheDocument());
    await userEvent.click(screen.getByText("DL-00231"));

    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(api.getDriver).toHaveBeenCalledWith(DRIVER_SUMMARY.id));
    expect(await within(dialog).findByText("Green Valley School")).toBeInTheDocument();
  });

  it("lets a founder deactivate an active driver from the detail drawer", async () => {
    vi.mocked(api.listDrivers).mockResolvedValue(pageOf([DRIVER_SUMMARY], 1));
    vi.mocked(api.updateDriverStatus).mockResolvedValue({ ...DRIVER_DETAIL, status: "inactive" });

    renderPage();
    await waitFor(() => expect(screen.getByText("DL-00231")).toBeInTheDocument());
    await userEvent.click(screen.getByText("DL-00231"));

    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Deactivate" }));

    await waitFor(() => expect(api.updateDriverStatus).toHaveBeenCalledWith(DRIVER_SUMMARY.id, "inactive"));
  });

  it("hides the New Driver action and drawer management actions for a read-only role", async () => {
    useAuthStore.setState({
      principal: { userId: "u1", role: "support_staff", organizationId: null, regionIds: [] },
    });
    vi.mocked(api.listDrivers).mockResolvedValue(pageOf([DRIVER_SUMMARY], 1));

    renderPage();
    await waitFor(() => expect(screen.getByText("DL-00231")).toBeInTheDocument());

    expect(screen.queryByRole("button", { name: /New Driver/i })).not.toBeInTheDocument();

    await userEvent.click(screen.getByText("DL-00231"));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText("Green Valley School");

    expect(within(dialog).queryByRole("button", { name: "Deactivate" })).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Edit driver" })).not.toBeInTheDocument();
  });

  it("lets a founder open Edit driver and submit updated name and license", async () => {
    vi.mocked(api.listDrivers).mockResolvedValue(
      pageOf([{ ...DRIVER_SUMMARY, phone: "+252614883371", assignedVehicleLabel: "AJ-7986 — BUSKA 4AAD" }], 1),
    );
    vi.mocked(api.getDriver).mockResolvedValue({
      ...DRIVER_DETAIL,
      fullName: "DOOLI",
      phone: "+252614883371",
      userRole: "driver",
      assignedVehicleLabel: "AJ-7986 — BUSKA 4AAD",
    });
    vi.mocked(api.updateDriver).mockResolvedValue({
      ...DRIVER_DETAIL,
      fullName: "Goobe",
      phone: "+252614883371",
      licenseNo: "AJ-7987",
    });

    renderPage();
    await waitFor(() => expect(screen.getByText("DL-00231")).toBeInTheDocument());
    await userEvent.click(screen.getByText("DL-00231"));

    const drawer = await screen.findByRole("dialog");
    await within(drawer).findByText("Green Valley School");

    await userEvent.click(within(drawer).getByRole("button", { name: "Edit driver" }));
    const editDialog = (await screen.findAllByRole("dialog")).at(-1)!;
    const nameInput = within(editDialog).getByPlaceholderText(/Hassan Warsame/i);
    await userEvent.clear(nameInput);
    await userEvent.type(nameInput, "Goobe");
    await userEvent.click(within(editDialog).getByRole("button", { name: "Save changes" }));

    await waitFor(() =>
      expect(api.updateDriver).toHaveBeenCalledWith(DRIVER_SUMMARY.id, {
        fullName: "Goobe",
        licenseNo: "DL-00231",
      }),
    );
  });

  it("renders driver identity documents and allows viewing attachments", async () => {
    vi.mocked(api.listDrivers).mockResolvedValue(pageOf([DRIVER_SUMMARY], 1));
    vi.mocked(staffApi.listStaffDocuments).mockResolvedValue([
      {
        id: "doc-1",
        organizationId: "01ARZ3NDEKTSV4RRFFQ69G5FBW",
        staffId: DRIVER_SUMMARY.staffId,
        staffName: "Ahmed Yusuf",
        typeId: "type-license",
        typeName: "Driving License",
        number: "DL-12345",
        issuedOn: "2024-01-01",
        expiresOn: "2028-01-01",
        daysLeft: 500,
        status: "valid",
        notes: null,
        replacedById: null,
        privateFieldsVisible: true,
        createdAt: "2024-01-01T00:00:00Z",
        fileName: "license.pdf",
        fileContentType: "application/pdf",
        hasAttachment: true,
      },
    ]);

    renderPage();
    await waitFor(() => expect(screen.getByText("DL-00231")).toBeInTheDocument());
    await userEvent.click(screen.getByText("DL-00231"));

    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("Driving License")).toBeInTheDocument();
    expect(within(dialog).getByText("license.pdf")).toBeInTheDocument();

    const viewBtn = within(dialog).getByRole("button", { name: /view/i });
    await userEvent.click(viewBtn);
    expect(staffApi.downloadStaffDocumentAttachment).toHaveBeenCalledWith("doc-1", "license.pdf");
  });
});
