import Alpine from "alpinejs";
import mask from "@alpinejs/mask";
import focus from "@alpinejs/focus";
import collapse from "@alpinejs/collapse";
import "htmx.org";
import { translate } from "../../lib/i18n";

(window as any).Alpine = Alpine;

Alpine.plugin(mask);
Alpine.plugin(focus);
Alpine.plugin(collapse);

// Store interface for type safety
interface AdminRolesStore {
  selectedRoleId: number | null;
  selectedRoleName: string;
  selectedRoleDesc: string;
  isLoadingPermissions: boolean;
  allPermissions: any[];
  groupedPermissions: Record<string, { items: any[]; expanded: boolean }>;
  selectedPermissions: number[];
  initialPermissions: number[];
  hasChanges: boolean;
  isSaving: boolean;
  modals: { form: boolean; delete: boolean };
  rolesCount: number;
  openModal: (type: "form" | "delete") => void;
  closeModal: (type: "form" | "delete") => void;
  selectRole: (id: number, name: string, desc: string) => Promise<void>;
  initPermissions: (allPerms: any[], rolePermIds: number[]) => void;
  hasPermission: (id: number) => boolean;
  togglePermission: (id: number) => void;
  isGroupFullySelected: (groupName: string) => boolean;
  getGroupSelectedCount: (groupName: string) => number;
  toggleGroup: (groupName: string, checked: boolean) => void;
  checkChanges: () => void;
  savePermissions: () => Promise<void>;
}

// Store implementation
const adminRolesStore: AdminRolesStore = {
  selectedRoleId: null,
  selectedRoleName: "",
  selectedRoleDesc: "",
  isLoadingPermissions: false,
  allPermissions: [],
  groupedPermissions: {},
  selectedPermissions: [],
  initialPermissions: [],
  hasChanges: false,
  isSaving: false,
  modals: {
    form: false,
    delete: false,
  },
  rolesCount: 0,

  openModal(type: "form" | "delete") {
    this.modals[type] = true;
  },

  closeModal(type: "form" | "delete") {
    this.modals[type] = false;
  },

  async selectRole(id: number, name: string, desc: string) {
    if (this.hasChanges) {
      if (!confirm(translate("scripts.pages.settings.roles.discard_changes_confirm", "You have unsaved changes. Discard them?"))) {
        return;
      }
    }

    this.selectedRoleId = id;
    this.selectedRoleName = name;
    this.selectedRoleDesc = desc;
    this.isLoadingPermissions = true;
    this.hasChanges = false;

    // Load permissions via fetch
    try {
      const response = await fetch(`/partials/admin/roles/${id}/editor-data`);
      if (response.ok) {
        const triggerHeader = response.headers.get("HX-Trigger");
        if (triggerHeader) {
          const triggerData = JSON.parse(triggerHeader);
          if (triggerData["permissions-loaded"]) {
            const data = triggerData["permissions-loaded"];
            this.initPermissions(data.permissions, data.rolePermissions);
          }
        }
      }
    } catch (err) {
      this.isLoadingPermissions = false;
      window.dispatchEvent(
        new CustomEvent("notify", {
          detail: {
            variant: "error",
            title: translate("scripts.pages.settings.roles.error_title", "Error"),
            message: translate("scripts.pages.settings.roles.load_permissions_failed", "Failed to load role permissions."),
          },
        }),
      );
    }

    // Load role details
    try {
      const detailsResponse = await fetch(
        `/partials/admin/roles/${id}/details`,
      );
      if (detailsResponse.ok) {
        const html = await detailsResponse.text();
        const detailsContainer = document.getElementById(
          "role-details-container",
        );
        if (detailsContainer) {
          detailsContainer.innerHTML = html;
          if ((window as any).lucide) (window as any).lucide.createIcons();
        }
      }
    } catch (err) {
      /* ignore */
    }

    // Load users list
    try {
      const usersResponse = await fetch(`/partials/admin/roles/${id}/users`);
      if (usersResponse.ok) {
        const html = await usersResponse.text();
        const usersContainer = document.getElementById("role-users-container");
        if (usersContainer) {
          usersContainer.innerHTML = html;
          if ((window as any).lucide) (window as any).lucide.createIcons();
        }
      }
    } catch (err) {
      /* ignore */
    }

    // Update search input hx-get attribute for future searches
    const searchInput = document
      .querySelector("#users-search-results")
      ?.previousElementSibling?.querySelector(
        'input[name="q"]',
      ) as HTMLInputElement;
    if (searchInput) {
      searchInput.setAttribute(
        "hx-get",
        `/partials/admin/roles/${id}/users/search`,
      );
    }
  },

  initPermissions(allPerms: any[], rolePermIds: number[]) {
    this.allPermissions = allPerms;
    this.initialPermissions = [...rolePermIds];
    this.selectedPermissions = [...rolePermIds];
    this.hasChanges = false;

    const grouped: Record<string, { items: any[]; expanded: boolean }> = {};
    allPerms.forEach((p) => {
      const groupName =
        p.context && p.context !== "UNKNOWN" ? p.context : p.type || translate("scripts.pages.settings.roles.other_group", "Other");
      if (!grouped[groupName]) {
        grouped[groupName] = { items: [], expanded: true };
      }
      grouped[groupName].items.push(p);
    });
    this.groupedPermissions = grouped;

    setTimeout(() => {
      this.isLoadingPermissions = false;
      if (window.lucide) window.lucide.createIcons();
    }, 300);
  },

  hasPermission(id: number): boolean {
    return this.selectedPermissions.includes(id);
  },

  togglePermission(id: number) {
    const index = this.selectedPermissions.indexOf(id);
    if (index > -1) {
      this.selectedPermissions.splice(index, 1);
    } else {
      this.selectedPermissions.push(id);
    }
    this.checkChanges();
  },

  isGroupFullySelected(groupName: string): boolean {
    if (!this.groupedPermissions[groupName]) return false;
    const items = this.groupedPermissions[groupName].items;
    if (items.length === 0) return false;
    return items.every((p: any) => this.hasPermission(p.id));
  },

  getGroupSelectedCount(groupName: string): number {
    if (!this.groupedPermissions[groupName]) return 0;
    const items = this.groupedPermissions[groupName].items;
    return items.filter((p: any) => this.hasPermission(p.id)).length;
  },

  toggleGroup(groupName: string, checked: boolean) {
    const items = this.groupedPermissions[groupName].items;
    items.forEach((p: any) => {
      const index = this.selectedPermissions.indexOf(p.id);
      if (checked && index === -1) {
        this.selectedPermissions.push(p.id);
      } else if (!checked && index > -1) {
        this.selectedPermissions.splice(index, 1);
      }
    });
    this.checkChanges();
  },

  checkChanges() {
    const current = [...this.selectedPermissions].sort();
    const initial = [...this.initialPermissions].sort();
    this.hasChanges = JSON.stringify(current) !== JSON.stringify(initial);
  },

  async savePermissions() {
    if (!this.selectedRoleId) return;
    this.isSaving = true;

    try {
      const csrfToken =
        document
          .querySelector('meta[name="csrf-token"]')
          ?.getAttribute("content") || "";

      const response = await fetch(
        `/api/v1/roles/${this.selectedRoleId}/permissions`,
        {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": csrfToken,
          },
          body: JSON.stringify({
            permission_ids: this.selectedPermissions,
          }),
        },
      );

      if (response.ok) {
        this.initialPermissions = [...this.selectedPermissions];
        this.hasChanges = false;
        window.dispatchEvent(
          new CustomEvent("notify", {
            detail: {
              variant: "success",
              title: translate("scripts.pages.settings.roles.success_title", "Success"),
              message: translate("scripts.pages.settings.roles.permissions_saved", "Permissions saved successfully."),
            },
          }),
        );
      } else {
        throw new Error(translate("scripts.pages.settings.roles.save_failed", "Failed to save"));
      }
    } catch (err) {
      window.dispatchEvent(
        new CustomEvent("notify", {
          detail: {
            variant: "error",
            title: translate("scripts.pages.settings.roles.error_title", "Error"),
            message: translate("scripts.pages.settings.roles.save_permissions_failed", "Failed to save permissions."),
          },
        }),
      );
    } finally {
      this.isSaving = false;
    }
  },
};

// Register store with Alpine
document.addEventListener("alpine:init", () => {
  Alpine.store("adminRoles", adminRolesStore);

  Alpine.data("adminRolesData", () => ({
    activeTab: "permissions" as "permissions" | "users",
  }));
});

// Global event listeners
document.addEventListener("roles-list-refresh", () => {
  const store = Alpine.store("adminRoles") as AdminRolesStore | undefined;
  if (store) {
    store.closeModal("form");
    store.closeModal("delete");
  }
});

// Update roles count when list is loaded
document.addEventListener("htmx:afterSettle", ((event: CustomEvent) => {
  const target = event.detail.target;
  if (target && target.id === "roles-list-container") {
    const items = target.querySelectorAll("[x-data]");
    const store = Alpine.store("adminRoles") as AdminRolesStore | undefined;
    if (store) {
      store.rolesCount = items.length;
    }
  }
}) as EventListener);

document.addEventListener("role-deleted", ((event: CustomEvent) => {
  const store = Alpine.store("adminRoles") as AdminRolesStore | undefined;
  if (store && store.selectedRoleId === event.detail.roleId) {
    store.selectedRoleId = null;
    store.selectedRoleName = "";
    store.selectedRoleDesc = "";
    store.selectedPermissions = [];
    store.initialPermissions = [];
    store.hasChanges = false;
  }
}) as EventListener);

// ---------------------------------------------------------------------------
// Global type augmentations
// ---------------------------------------------------------------------------
declare global {
  interface Window {
    htmx: any;
    lucide: { createIcons: () => void };
    Alpine: typeof Alpine;
  }
}

Alpine.start();
