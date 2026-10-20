import json
from typing import Annotated

from fastapi import Form as FastAPIForm, Request
from fastapi.responses import HTMLResponse
from fastcore.xml import (
    Div, Table, Thead, Tbody, Tr, Th, Td, Span, Button, I,
    Form, Input, Label, H2, H3, P, to_xml, Textarea
)

from core.lib.decorators import Get, Post, Put, Delete, Services
from core.lib.register import Partial
from core.security.csrf.csrf import CSRF
from core.security.shield import Shield

from src.modules.roles.services import RolesService
from src.modules.roles.schemas import RQRole, RQUpdateRole
from src.modules.role_permissions.services import RolePermissionsService
from src.modules.permissions.services import PermissionsService
from core.lib.i18n.dependencies import get_translator


@Services(RolesService, RolePermissionsService, PermissionsService)
@Shield.register(context="AdminPartial")
class AdminPartial(Partial):
    # Auto-router assigns the instance prefix at runtime. Keeping the empty
    # fallback also makes the partial safe to exercise in isolation.
    prefix = "/partials"
    RolesService: "RolesService"
    RolePermissionsService: "RolePermissionsService"
    PermissionsService: "PermissionsService"

    @Get("/roles/{role_id}/details", response_class=HTMLResponse)
    @Shield.need(
        name="admin.roles.details",
        action="read",
        type="partial",
        description="Role details fragment",
    )
    async def role_details(self, request: Request, role_id: int) -> HTMLResponse:
        translator = get_translator(request)
        role, _ = await self.RolesService.get_role_by_id(role_id=role_id)
        if not role:
            return HTMLResponse(
                content=to_xml(Div(translator("htmx.admin.role_not_found", "Role not found", area="htmx"), cls="text-error p-4")),
                status_code=200,
            )

        users_result, _ = await self.RolesService.get_all_users_by_role(role_id=role_id)
        users_count = len(users_result) if users_result else 0

        perms_result = await self.RolePermissionsService.get_role_permissions(role_id=role_id)
        perms_count = len(perms_result.permissions) if perms_result else 0

        status_badge = Span(
            translator("htmx.admin.active", "Active", area="htmx") if not role.disabled else translator("htmx.admin.disabled", "Disabled", area="htmx"),
            cls=f"badge badge-sm {'badge-success' if not role.disabled else 'badge-warning'}",
        )

        content = to_xml(
            Div(
                Div(
                    Div(
                        Div(
                            I(data_lucide="shield-check", cls="size-6"),
                            cls="size-12 rounded-xl bg-primary/10 text-primary flex items-center justify-center shrink-0",
                        ),
                        Div(
                            H2(role.name, cls="text-xl font-bold"),
                            P(role.description, cls="text-sm text-base-content/60 mt-1"),
                        ),
                        cls="flex items-start gap-4 flex-1",
                    ),
                    Div(
                        Button(
                            I(data_lucide="pencil", cls="size-4 mr-1.5"),
                            translator("htmx.admin.edit", "Edit", area="htmx"),
                            cls="btn btn-outline btn-sm",
                            hx_get=f"{self.prefix}/admin/roles/modal/form/{role_id}",
                            hx_target="#admin-modal-content",
                            hx_swap="innerHTML",
                            **{"@click": "$store.adminRoles.openModal('form')"},
                        ),
                        Button(
                            I(data_lucide="trash-2", cls="size-4 mr-1.5"),
                            translator("htmx.admin.delete", "Delete", area="htmx"),
                            cls="btn btn-outline btn-error btn-sm",
                            hx_get=f"{self.prefix}/admin/roles/modal/delete/{role_id}",
                            hx_target="#admin-delete-content",
                            hx_swap="innerHTML",
                            **{"@click": "$store.adminRoles.openModal('delete')"},
                        ),
                        cls="flex gap-2",
                    ),
                    cls="flex items-start justify-between gap-4",
                ),
                Div(
                    Div(
                        Span(translator("htmx.admin.level", "Level", area="htmx"), cls="text-xs text-base-content/50 uppercase tracking-wider"),
                        Span(str(role.level), cls="text-2xl font-bold text-primary"),
                        cls="flex flex-col items-center p-4 bg-base-200/50 rounded-xl",
                    ),
                    Div(
                        Span(translator("htmx.admin.status", "Status", area="htmx"), cls="text-xs text-base-content/50 uppercase tracking-wider"),
                        status_badge,
                        cls="flex flex-col items-center p-4 bg-base-200/50 rounded-xl",
                    ),
                    Div(
                        Span(translator("htmx.admin.permissions", "Permissions", area="htmx"), cls="text-xs text-base-content/50 uppercase tracking-wider"),
                        Span(str(perms_count), cls="text-2xl font-bold"),
                        cls="flex flex-col items-center p-4 bg-base-200/50 rounded-xl",
                    ),
                    Div(
                        Span(translator("htmx.admin.users", "Users", area="htmx"), cls="text-xs text-base-content/50 uppercase tracking-wider"),
                        Span(str(users_count), cls="text-2xl font-bold"),
                        cls="flex flex-col items-center p-4 bg-base-200/50 rounded-xl",
                    ),
                    cls="grid grid-cols-4 gap-3 mt-6",
                ),
                cls="p-6 bg-base-100 rounded-2xl border border-base-300 shadow-sm",
            )
        )
        return HTMLResponse(content=content, status_code=200)

    @Get("/roles/list", response_class=HTMLResponse)
    @Shield.need(
        name="admin.roles.list",
        action="read",
        type="partial",
        description="Roles list fragment",
    )
    async def roles_list(self, request: Request, search: str = "") -> HTMLResponse:
        translator = get_translator(request)
        result, _ = await self.RolesService.get_all_roles(
            page=1, page_size=50, search=search,
        )
        roles = result.data if result else []

        items = []
        for r in roles:
            disabled_cls = "opacity-50" if r.disabled else ""
            status_dot = Div(
                cls=f"size-2 rounded-full {'bg-success' if not r.disabled else 'bg-warning'} shrink-0"
            )
            items.append(
                Div(
                    Div(
                        Div(
                            status_dot,
                            Span(r.name, cls="font-semibold text-sm truncate"),
                            Span(
                                f"L{r.level}",
                                cls="badge badge-xs badge-outline ml-auto",
                            ),
                            cls="flex items-center gap-2",
                        ),
                        Span(r.description, cls="text-xs text-base-content/50 truncate block mt-1 ml-4"),
                        cls="flex-1 min-w-0",
                    ),
                    Div(
                        Span(f"{r.permissions_count}", cls="text-[10px] font-medium"),
                        I(data_lucide="key", cls="size-3 text-base-content/40"),
                        Span(f"{r.users_count}", cls="text-[10px] font-medium"),
                        I(data_lucide="users", cls="size-3 text-base-content/40"),
                        cls="flex items-center gap-1 text-base-content/40",
                    ),
                    cls=f"flex items-start justify-between gap-2 p-3 rounded-xl cursor-pointer transition-all hover:bg-base-200/50 border border-transparent hover:border-base-300 hover:shadow-sm {disabled_cls}",
                    **{
                        ":class": f"{{'bg-primary/10 border-primary/30 shadow-sm': $store.adminRoles.selectedRoleId === {r.id}}}",
                        "@click": f"$store.adminRoles.selectRole({r.id}, '{r.name}', '{r.description}')",
                    },
                )
            )

        if not items:
            items = [
                Div(
                    I(data_lucide="search-x", cls="size-8 text-base-content/15 mb-2"),
                    P(translator("htmx.admin.no_roles", "No roles found", area="htmx"), cls="text-sm text-base-content/40"),
                    cls="flex flex-col items-center py-12",
                )
            ]

        content = to_xml(Div(*items, cls="space-y-1"))
        return HTMLResponse(content=content, status_code=200)

    @Get("/roles/modal/form", response_class=HTMLResponse)
    @Get("/roles/modal/form/{role_id}", response_class=HTMLResponse)
    @CSRF(["form"])
    @Shield.need(
        name="admin.roles.modal.form",
        action="read",
        type="partial",
        description="Role form modal",
    )
    async def role_form_modal(
        self, request: Request, role_id: int | None = None,
    ) -> HTMLResponse:
        translator = get_translator(request)
        editing = None
        if role_id:
            editing, _ = await self.RolesService.get_role_by_id(role_id=role_id)

        title = translator("htmx.admin.edit_role", "Edit role", area="htmx") if editing else translator("htmx.admin.create_role", "Create new role", area="htmx")
        subtitle = translator("htmx.admin.edit_role_help", "Update role details and configuration", area="htmx") if editing else translator("htmx.admin.create_role_help", "Add a new role to your system", area="htmx")
        action_url = f"{self.prefix}/admin/roles/{role_id}" if editing else f"{self.prefix}/admin/roles"
        method = "PUT" if editing else "POST"

        icon_name = "pencil" if editing else "plus-circle"
        icon_color = "text-primary" if editing else "text-success"

        content = to_xml(
            Div(
                Div(
                    Div(
                        Div(
                            I(data_lucide=icon_name, cls=f"size-6 {icon_color}"),
                            cls=f"size-14 rounded-2xl bg-base-200 flex items-center justify-center shrink-0",
                        ),
                        Div(
                            H3(title, cls="text-lg font-bold"),
                            P(subtitle, cls="text-sm text-base-content/60 mt-0.5"),
                        ),
                        cls="flex items-center gap-4",
                    ),
                    Button(
                        I(data_lucide="x", cls="size-4"),
                        cls="btn btn-ghost btn-sm btn-circle shrink-0",
                        **{"@click": "$store.adminRoles.closeModal('form')"},
                    ),
                    cls="flex items-center justify-between mb-6",
                ),
                Div(id="role-form-error"),
                Form(
                    Input(type="hidden", name="csrf_token", value=f"{request.state.csrf_token}"),
                    Div(
                        Label(
                            Span(translator("htmx.admin.role_name", "Role name", area="htmx"), cls="label-text font-semibold text-sm"),
                            Span("*", cls="text-error"),
                            cls="flex items-center gap-1 mb-2",
                        ),
                        Input(
                            type="text", name="name", required=True,
                            value=editing.name if editing else "",
                            autocomplete="off", autofocus=True,
                            cls="input input-bordered w-full",
                            placeholder=translator("htmx.admin.role_name_placeholder", "e.g. Manager, Cashier, Admin", area="htmx"),
                        ),
                        P(translator("htmx.admin.role_name_help", "A unique name to identify this role", area="htmx"), cls="text-xs text-base-content/50 mt-1.5"),
                        cls="form-control mb-4",
                    ),
                    Div(
                        Label(translator("htmx.admin.description", "Description", area="htmx"), cls="label-text font-semibold text-sm mb-2"),
                        Textarea(
                            name="description",
                            rows="2",
                            cls="textarea textarea-bordered w-full resize-none",
                            placeholder=translator("htmx.admin.role_description_placeholder", "Brief description of this role's purpose...", area="htmx"),
                        ),
                        P(translator("htmx.admin.role_description_help", "Optional description to clarify the role's purpose", area="htmx"), cls="text-xs text-base-content/50 mt-1.5"),
                        cls="form-control mb-4",
                    ) if not editing else Div(
                        Label("Description", cls="label-text font-semibold text-sm mb-2"),
                        Input(
                            type="text", name="description",
                            value=editing.description if editing else "",
                            cls="input input-bordered w-full",
                            placeholder="Role description...",
                        ),
                        cls="form-control mb-4",
                    ),
                    Div(
                        Div(
                            Label("Access Level", cls="label-text font-semibold text-sm"),
                            Span("*", cls="text-error"),
                            cls="flex items-center gap-1 mb-2",
                        ),
                        Div(
                            Input(
                                type="number", name="level", required=True, min="1",
                                value=str(editing.level) if editing else "",
                                cls="input input-bordered w-24 text-center font-mono text-lg",
                                placeholder="1",
                            ),
                            Div(
                                P("Lower numbers = higher access", cls="text-xs text-base-content/60"),
                                P("Level 1 is typically the most privileged", cls="text-xs text-base-content/50"),
                                cls="flex flex-col",
                            ),
                            cls="flex items-center gap-4",
                        ),
                        cls="form-control mb-4",
                    ),
                    Div(
                        Label(
                            Input(
                                type="checkbox", name="disabled",
                                value="true",
                                checked=editing.disabled if editing else False,
                                cls="checkbox checkbox-warning",
                            ),
                            Div(
                                Span("Disable this role", cls="label-text font-semibold text-sm block"),
                                Span("Users with this role won't be able to access the system", cls="text-xs text-base-content/50"),
                                cls="flex flex-col",
                            ),
                            cls="label cursor-pointer justify-start gap-3 p-3 bg-base-200/50 rounded-xl",
                        ),
                        cls="form-control mb-6",
                    ),
                    Div(
                        Button(
                            "Cancel", type="button",
                            cls="btn btn-ghost",
                            **{"@click": "$store.adminRoles.closeModal('form')"},
                        ),
                        Button(
                            I(data_lucide="save", cls="size-4 mr-1.5"),
                            "Save Role" if editing else "Create Role",
                            type="submit",
                            cls="btn btn-primary",
                        ),
                        cls="flex justify-end gap-2",
                    ),
                    hx_post=action_url if method == "POST" else None,
                    hx_put=action_url if method == "PUT" else None,
                    hx_target="#admin-modal-mount",
                    hx_swap="innerHTML",
                    id="role-form",
                ),
                cls="bg-base-100 rounded-2xl p-6 shadow-xl w-full max-w-lg",
                id="admin-modal-content",
            )
        )
        return HTMLResponse(content=content, status_code=200)

    @Get("/roles/modal/delete/{role_id}", response_class=HTMLResponse)
    @Shield.need(
        name="admin.roles.modal.delete",
        action="read",
        type="partial",
        description="Delete role confirmation modal",
    )
    async def role_delete_modal(self, request: Request, role_id: int) -> HTMLResponse:
        role, _ = await self.RolesService.get_role_by_id(role_id=role_id)

        if not role:
            return HTMLResponse(
                content=to_xml(Div("Role not found", cls="text-error p-4")),
                status_code=200,
            )

        users_count = 0
        users_result, _ = await self.RolesService.get_all_users_by_role(role_id=role_id)
        if users_result:
            users_count = len(users_result)

        warning = ""
        if users_count > 0:
            warning = Div(
                Div(
                    I(data_lucide="alert-triangle", cls="size-4 mr-2 text-warning shrink-0 mt-0.5"),
                    Div(
                        P(f"This role has {users_count} user(s).", cls="text-sm font-medium"),
                        P("They will lose their role assignment.", cls="text-xs text-base-content/60 mt-1"),
                    ),
                    cls="flex items-start gap-2 p-3 bg-warning/10 rounded-lg",
                ),
                cls="mb-6",
            )

        content = to_xml(
            Div(
                Div(
                    Div(
                        I(data_lucide="alert-circle", cls="size-6"),
                        cls="flex items-center justify-center w-12 h-12 rounded-full bg-error/10 text-error mx-auto mb-4",
                    ),
                    H3("Delete Role", cls="text-lg font-bold text-center"),
                    P(
                        f'Are you sure you want to delete "{role.name}"?',
                        cls="text-sm text-base-content/70 mt-1 text-center",
                    ),
                    cls="mb-6",
                ),
                warning,
                Div(
                    Button(
                        "Cancel",
                        type="button",
                        cls="btn btn-ghost btn-sm flex-1",
                        **{"@click": "$store.adminRoles.closeModal('delete')"},
                    ),
                    Button(
                        I(data_lucide="trash-2", cls="size-4 mr-1.5"),
                        "Delete",
                        type="button",
                        id="delete-btn",
                        cls="btn btn-error btn-sm flex-1",
                        hx_delete=f"{self.prefix}/admin/roles/{role_id}",
                        hx_target="#admin-modal-mount",
                        hx_swap="innerHTML",
                    ),
                    cls="flex gap-3",
                ),
                cls="bg-base-100 rounded-2xl p-6 shadow-xl w-full max-w-sm",
                id="admin-delete-content",
            )
        )
        return HTMLResponse(content=content, status_code=200)

    @Get("/roles/{role_id}/editor-data", response_class=HTMLResponse)
    @Shield.need(
        name="admin.roles.editor.data",
        action="read",
        type="partial",
        description="Load permissions data for role editor",
    )
    async def role_editor_data(self, request: Request, role_id: int) -> HTMLResponse:
        all_perms_result = await self.PermissionsService.get_all_paginated(
            page=1, page_size=500,
        )
        all_perms = all_perms_result.data if all_perms_result else []

        role_perms_result = await self.RolePermissionsService.get_role_permissions(role_id=role_id)
        role_perm_ids = [p.id for p in role_perms_result.permissions]

        permissions_data = [
            {
                "id": p.id,
                "name": p.name,
                "action": p.action,
                "description": p.description,
                "type": p.type,
                "context": p.context,
            }
            for p in all_perms
        ]

        trigger_payload = json.dumps({
            "permissions-loaded": {
                "permissions": permissions_data,
                "rolePermissions": role_perm_ids,
            },
        })

        return HTMLResponse(
            content="",
            status_code=200,
            headers={"HX-Trigger": trigger_payload},
        )

    @Post("/roles", response_class=HTMLResponse)
    @CSRF(["form"])
    @Shield.need(
        name="admin.roles.create",
        action="write",
        type="partial",
        description="Create role",
    )
    async def create_role(
        self,
        request: Request,
        name: Annotated[str, FastAPIForm()],
        description: Annotated[str, FastAPIForm()] = "",
        level: Annotated[int, FastAPIForm()] = 1,
        disabled: Annotated[str | None, FastAPIForm()] = None,
    ) -> HTMLResponse:
        payload = RQRole(
            name=name,
            description=description,
            level=level,
        )

        _, error = await self.RolesService.create_role(rq_role=payload)

        if error:
            err_html = to_xml(
                Div(
                    I(data_lucide="alert-circle", cls="size-4 mr-1 shrink-0"),
                    Span(
                        str(getattr(error, "message", "Error creating role")),
                        cls="text-sm",
                    ),
                    cls="alert alert-error p-3 rounded-xl flex items-center gap-1",
                )
            )
            return HTMLResponse(
                content=err_html,
                status_code=200,
                headers={"HX-Retarget": "#role-form-error", "HX-Reswap": "innerHTML"},
            )

        trigger_payload = json.dumps({
            "roles-list-refresh": True,
            "notify": {
                "variant": "success",
                "title": "Role created",
                "message": f'"{name}" was created.',
            },
        })
        return HTMLResponse(
            content="",
            status_code=200,
            headers={"HX-Trigger": trigger_payload},
        )

    @Put("/roles/{role_id}", response_class=HTMLResponse)
    @CSRF(["form"])
    @Shield.need(
        name="admin.roles.update",
        action="write",
        type="partial",
        description="Update role",
    )
    async def update_role(
        self,
        request: Request,
        role_id: int,
        name: Annotated[str, FastAPIForm()],
        description: Annotated[str, FastAPIForm()] = "",
        level: Annotated[int, FastAPIForm()] = 1,
        disabled: Annotated[str | None, FastAPIForm()] = None,
    ) -> HTMLResponse:
        payload = RQUpdateRole(
            name=name,
            description=description,
            level=level,
            disabled=(disabled == "true"),
        )

        _, error = await self.RolesService.update_role(role_id=role_id, payload=payload)

        if error:
            err_html = to_xml(
                Div(
                    I(data_lucide="alert-circle", cls="size-4 mr-1 shrink-0"),
                    Span(
                        str(getattr(error, "message", "Error updating role")),
                        cls="text-sm",
                    ),
                    cls="alert alert-error p-3 rounded-xl flex items-center gap-1",
                )
            )
            return HTMLResponse(
                content=err_html,
                status_code=200,
                headers={"HX-Retarget": "#role-form-error", "HX-Reswap": "innerHTML"},
            )

        trigger_payload = json.dumps({
            "roles-list-refresh": True,
            "notify": {
                "variant": "success",
                "title": "Role updated",
                "message": f'"{name}" was updated.',
            },
        })
        return HTMLResponse(
            content="",
            status_code=200,
            headers={"HX-Trigger": trigger_payload},
        )

    @Delete("/roles/{role_id}", response_class=HTMLResponse)
    @Shield.need(
        name="admin.roles.delete",
        action="delete",
        type="partial",
        description="Delete role",
    )
    async def delete_role(self, request: Request, role_id: int) -> HTMLResponse:
        _, error = await self.RolesService.delete_role(role_id=role_id)

        if error:
            err_html = to_xml(
                Div(
                    I(data_lucide="alert-circle", cls="size-4 mr-1 shrink-0"),
                    Span(
                        str(getattr(error, "message", "Error deleting role")),
                        cls="text-sm",
                    ),
                    cls="alert alert-error p-3 rounded-xl flex items-center gap-1",
                )
            )
            return HTMLResponse(
                content=err_html,
                status_code=200,
                headers={"HX-Retarget": "#admin-delete-content", "HX-Reswap": "innerHTML"},
            )

        trigger_payload = json.dumps({
            "roles-list-refresh": True,
            "role-deleted": {"roleId": role_id},
            "notify": {
                "variant": "success",
                "title": "Role deleted",
                "message": "Role was removed.",
            },
        })
        return HTMLResponse(
            content="",
            status_code=200,
            headers={"HX-Trigger": trigger_payload},
        )

    @Get("/roles/{role_id}/users", response_class=HTMLResponse)
    @Shield.need(
        name="admin.roles.users",
        action="read",
        type="partial",
        description="Users with this role",
    )
    async def role_users(self, request: Request, role_id: int) -> HTMLResponse:
        users_result, _ = await self.RolesService.get_all_users_by_role(role_id=role_id)
        users = users_result or []

        if not users:
            content = to_xml(
                Div(
                    I(data_lucide="users", cls="size-8 text-base-content/15 mb-2"),
                    P("No users with this role", cls="text-sm text-base-content/40"),
                    cls="flex flex-col items-center py-12",
                )
            )
            return HTMLResponse(content=content, status_code=200)

        rows = []
        for u in users:
            rows.append(
                Tr(
                    Td(
                        Span(u.full_name or u.username, cls="text-sm font-medium"),
                        cls="py-2",
                    ),
                    Td(Span(u.username, cls="text-xs text-base-content/60")),
                    Td(Span(u.email, cls="text-xs text-base-content/60")),
                    cls="hover:bg-base-200/40 transition-colors",
                )
            )

        content = to_xml(
            Div(
                Table(
                    Thead(Tr(
                        Th("Name", cls="text-xs"),
                        Th("Username", cls="text-xs"),
                        Th("Email", cls="text-xs"),
                    )),
                    Tbody(*rows),
                    cls="table table-sm w-full",
                ),
                cls="overflow-x-auto",
            )
        )
        return HTMLResponse(content=content, status_code=200)

    @Get("/roles/{role_id}/users/search", response_class=HTMLResponse)
    @Shield.need(
        name="admin.roles.users.search",
        action="read",
        type="partial",
        description="Search users not in this role",
    )
    async def search_users_not_in_role(
        self, request: Request, role_id: int, q: str = "",
    ) -> HTMLResponse:
        users_result, _ = await self.RolesService.search_users_not_in_role(
            role_id=role_id, query=q,
        )
        users = users_result or []

        if not users:
            content = to_xml(
                Div(
                    P("No users found", cls="text-sm text-base-content/40 text-center py-4"),
                )
            )
            return HTMLResponse(content=content, status_code=200)

        items = []
        for u in users:
            items.append(
                Div(
                    Div(
                        Span(u.full_name or u.username, cls="text-sm font-medium"),
                        Span(u.username, cls="text-xs text-base-content/50"),
                        cls="flex flex-col",
                    ),
                    Button(
                        I(data_lucide="user-plus", cls="size-3 mr-1"),
                        "Assign",
                        cls="btn btn-primary btn-xs",
                        hx_post=f"{self.prefix}/admin/roles/{role_id}/users/{u.id}",
                        hx_target="#users-search-results",
                        hx_swap="innerHTML",
                        hx_vals=json.dumps({"q": q}),
                    ),
                    cls="flex items-center justify-between p-3 rounded-lg border border-base-200 hover:border-primary/30 hover:bg-base-200/30 transition-colors",
                )
            )

        content = to_xml(Div(*items, cls="space-y-2"))
        return HTMLResponse(content=content, status_code=200)

    @Post("/roles/{role_id}/users/{user_id}", response_class=HTMLResponse)
    @Shield.need(
        name="admin.roles.users.assign",
        action="write",
        type="partial",
        description="Assign user to role",
    )
    async def assign_user_to_role(
        self, request: Request, role_id: int, user_id: int, q: str = "",
    ) -> HTMLResponse:
        _, error = await self.RolesService.assign_role_to_user(
            user_id=user_id, role_id=role_id,
        )

        if error:
            return HTMLResponse(
                content=to_xml(
                    Div(
                        I(data_lucide="alert-circle", cls="size-4 mr-1"),
                        Span(str(getattr(error, "message", "Error")), cls="text-sm"),
                        cls="alert alert-error p-3 rounded-xl flex items-center gap-1",
                    )
                ),
                status_code=200,
            )

        trigger_payload = json.dumps({
            "roles-list-refresh": True,
            "users-tab-refresh": True,
            "notify": {
                "variant": "success",
                "title": "User assigned",
                "message": "User was assigned to this role.",
            },
        })

        search_result, _ = await self.RolesService.search_users_not_in_role(
            role_id=role_id, query=q,
        )
        users = search_result or []

        if not users:
            content = to_xml(
                Div(
                    P("No users found", cls="text-sm text-base-content/40 text-center py-4"),
                )
            )
        else:
            items = []
            for u in users:
                items.append(
                    Div(
                        Div(
                            Span(u.full_name or u.username, cls="text-sm font-medium"),
                            Span(u.username, cls="text-xs text-base-content/50"),
                            cls="flex flex-col",
                        ),
                        Button(
                            I(data_lucide="user-plus", cls="size-3 mr-1"),
                            "Assign",
                            cls="btn btn-primary btn-xs",
                            hx_post=f"{self.prefix}/admin/roles/{role_id}/users/{u.id}",
                            hx_target="#users-search-results",
                            hx_swap="innerHTML",
                            hx_vals=json.dumps({"q": q}),
                        ),
                        cls="flex items-center justify-between p-3 rounded-lg border border-base-200 hover:border-primary/30 hover:bg-base-200/30 transition-colors",
                    )
                )
            content = to_xml(Div(*items, cls="space-y-2"))

        return HTMLResponse(
            content=content,
            status_code=200,
            headers={"HX-Trigger": trigger_payload},
        )
