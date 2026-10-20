import Alpine from "alpinejs";
import "htmx.org";
import { translate } from "../../lib/i18n";

(window as any).Alpine = Alpine;

interface UserRow {
  id: number;
  username: string;
  email: string;
  full_name: string;
  role: number;
  deleted_at: string | null;
}

interface UsersAdminData {
  users: UserRow[];
  page: number;
  search: string;
  showCreate: boolean;
  showEdit: boolean;
  editUser: Partial<UserRow>;

  loadUsers(): Promise<void>;
  createUser(): Promise<void>;
  openEdit(u: UserRow): void;
  updateUser(): Promise<void>;
  toggleDeactivate(u: UserRow): Promise<void>;
  resetPassword(u: UserRow): Promise<void>;
}

const csrfToken = (): string =>
  document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";

const store: UsersAdminData = {
  users: [],
  page: 1,
  search: "",
  showCreate: false,
  showEdit: false,
  editUser: {},

  async loadUsers() {
    const url = `/api/v1/users/?page=${this.page}&page_size=20&search=${this.search}`;
    const res = await fetch(url);
    if (res.ok) {
      const json = await res.json();
      this.users = json.data || [];
    }
  },

  async createUser() {
    const fd = new FormData(document.getElementById("create-user-form") as HTMLFormElement);
    const body = Object.fromEntries(fd);
    const res = await fetch("/api/v1/users/", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
      body: JSON.stringify(body),
    });
    if (res.ok) {
      this.showCreate = false;
      this.loadUsers();
    } else {
      const err = await res.json();
      alert(err.detail || translate("scripts.pages.settings.users.create_failed", "Failed to create user"));
    }
  },

  openEdit(u: UserRow) {
    this.editUser = { ...u };
    this.showEdit = true;
  },

  async updateUser() {
    const fd = new FormData(document.getElementById("edit-user-form") as HTMLFormElement);
    const body = Object.fromEntries(fd);
    const res = await fetch(`/api/v1/users/${this.editUser.id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
      body: JSON.stringify(body),
    });
    if (res.ok) {
      this.showEdit = false;
      this.loadUsers();
    } else {
      const err = await res.json();
      alert(err.detail || translate("scripts.pages.settings.users.update_failed", "Failed to update user"));
    }
  },

  async toggleDeactivate(u: UserRow) {
    const endpoint = u.deleted_at
      ? `/api/v1/users/${u.id}/reactivate`
      : `/api/v1/users/${u.id}/deactivate`;
    const res = await fetch(endpoint, {
      method: "POST",
      headers: { "X-CSRFToken": csrfToken() },
    });
    if (res.ok) {
      this.loadUsers();
    } else {
      const err = await res.json();
      alert(err.detail || translate("scripts.pages.settings.users.operation_failed", "Operation failed"));
    }
  },

  async resetPassword(u: UserRow) {
    const res = await fetch(`/api/v1/users/${u.id}/reset-password`, {
      method: "POST",
      headers: { "X-CSRFToken": csrfToken() },
    });
    const data = await res.json();
    if (res.ok) {
      alert(translate("scripts.pages.settings.users.new_password", "New password: {password}", { password: data.temp_password }));
    } else {
      alert(data.detail || translate("scripts.pages.settings.users.reset_failed", "Password reset failed"));
    }
  },
};

document.addEventListener("alpine:init", () => {
  Alpine.data("usersAdminData", () => ({ ...store }));
});

Alpine.start();
