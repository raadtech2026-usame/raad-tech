import { createCategory, listCategories } from "../../school-erp/api";

const NAME = "Bus staff salaries";

/** The organization's salary expense category, created on first use; `null` if neither works. */
export async function salaryCategoryId(organizationId: string): Promise<string | null> {
  try {
    const page = await listCategories({
      page: 1, pageSize: 100, sort: { field: "name", direction: "asc" },
      filters: { organization_id: organizationId, kind: "expense" }, search: "",
    });
    const existing = page.data.find(
      (category) => category.status === "active" && category.name.trim().toLowerCase() === NAME.toLowerCase(),
    );
    if (existing) return existing.id;
    return (await createCategory({ name: NAME, kind: "expense", description: "Monthly salary payments to bus staff" })).id;
  } catch {
    return null;
  }
}
