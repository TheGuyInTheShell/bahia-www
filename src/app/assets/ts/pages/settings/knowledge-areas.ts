import Alpine from "alpinejs";

(window as any).Alpine = Alpine;

interface Role {
  id: number;
  name: string;
  description: string;
  level: number;
}

interface KnowledgeArea {
  id: number;
  category: string;
  slug: string;
  title: string;
  description: string;
}

interface KnowledgeAreasResponse {
  areas: KnowledgeArea[];
  assigned_area_ids: number[];
}

Alpine.data("knowledgeAreasPage", () => ({
  roles: [] as Role[],
  areas: [] as KnowledgeArea[],
  selectedRoleId: null as number | null,
  selectedRoleName: "",
  selectedAreaIds: [] as number[],
  initialAreaIds: [] as number[],
  roleQuery: "",
  loadingRoles: false,
  loadingAreas: false,
  saving: false,

  get hasChanges(): boolean {
    return (
      JSON.stringify([...this.selectedAreaIds].sort((a, b) => a - b)) !==
      JSON.stringify([...this.initialAreaIds].sort((a, b) => a - b))
    );
  },

  async init() {
    await this.loadRoles();
  },

  async loadRoles() {
    this.loadingRoles = true;
    try {
      const response = await fetch("/api/v1/roles/?page=1&page_size=500");
      if (!response.ok) throw new Error("Failed to load roles.");
      const data = await response.json();
      this.roles = data.data || [];
    } catch {
      this.notify("error", "Failed to load roles.");
    } finally {
      this.loadingRoles = false;
    }
  },

  filteredRoles(): Role[] {
    const query = this.roleQuery.trim().toLowerCase();
    if (!query) return this.roles;
    return this.roles.filter((role) =>
      `${role.name} ${role.description}`.toLowerCase().includes(query),
    );
  },

  async selectRole(role: Role) {
    if (this.hasChanges && !confirm("Discard unsaved area changes?")) return;
    this.selectedRoleId = role.id;
    this.selectedRoleName = role.name;
    this.areas = [];
    this.selectedAreaIds = [];
    this.initialAreaIds = [];
    this.loadingAreas = true;
    try {
      const response = await fetch(`/api/v1/roles/${role.id}/knowledge-areas`);
      if (!response.ok) throw new Error("Failed to load Knowledge area access.");
      const data = (await response.json()) as KnowledgeAreasResponse;
      this.areas = data.areas || [];
      this.selectedAreaIds = [...(data.assigned_area_ids || [])];
      this.initialAreaIds = [...this.selectedAreaIds];
    } catch {
      this.notify("error", "Failed to load Knowledge area access.");
    } finally {
      this.loadingAreas = false;
    }
  },

  groupedAreas(): Record<string, KnowledgeArea[]> {
    return this.areas.reduce(
      (groups: Record<string, KnowledgeArea[]>, area) => {
        (groups[area.category] ||= []).push(area);
        return groups;
      },
      {},
    );
  },

  hasArea(id: number): boolean {
    return this.selectedAreaIds.includes(id);
  },

  toggleArea(id: number) {
    const index = this.selectedAreaIds.indexOf(id);
    if (index >= 0) this.selectedAreaIds.splice(index, 1);
    else this.selectedAreaIds.push(id);
  },

  async save() {
    if (this.selectedRoleId === null) return;
    this.saving = true;
    try {
      const csrfToken =
        document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";
      const response = await fetch(
        `/api/v1/roles/${this.selectedRoleId}/knowledge-areas`,
        {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": csrfToken,
          },
          body: JSON.stringify({ area_ids: this.selectedAreaIds }),
        },
      );
      if (!response.ok) throw new Error("Failed to save Knowledge area access.");
      const data = (await response.json()) as KnowledgeAreasResponse;
      this.selectedAreaIds = [...(data.assigned_area_ids || [])];
      this.initialAreaIds = [...this.selectedAreaIds];
      this.notify("success", "Knowledge area access saved.");
    } catch {
      this.notify("error", "Failed to save Knowledge area access.");
    } finally {
      this.saving = false;
    }
  },

  notify(variant: "success" | "error", message: string) {
    window.dispatchEvent(
      new CustomEvent("notify", {
        detail: {
          variant,
          title: variant === "success" ? "Success" : "Error",
          message,
        },
      }),
    );
  },
}));

Alpine.start();
