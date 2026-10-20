import pytest
import os
import sys
import inspect
from typing import Any
from fastapi import FastAPI
from fastapi.params import Depends as DependsParam
from fastapi.testclient import TestClient

from core.security.shield import (
    Shield, 
    ShieldGroup,
    ShieldPermissionError, 
    ShieldRegistryError, 
    ResolverProvider,
    PermissionDefinition
)
from core.security.shield.registry import permission_registry

# --- Fixtures y Utils ---

@pytest.fixture(autouse=True)
def clean_registry():
    """Limpia el registro antes y despues de cada test."""
    permission_registry.clear()
    yield
    permission_registry.clear()

class MockProvider(ResolverProvider):
    def __init__(self, allowed: bool):
        self.allowed = allowed
    
    def resolve(self, name: str, type_str: str, action: str, context: str, scopes, **kwargs: Any) -> bool:
        return self.allowed

# --- Tests de Registro Manual e Imperativo ---

def test_shield_create():
    Shield.create(
        name="test:manual",
        action="create",
        type="action",
        description="A manual permission",
        context="GlobalContext",
        meta=[("module", "tests")]
    )
    
    # check if it ended up in registry under "GlobalContext"
    node = permission_registry.get_node("GlobalContext")
    assert node is not None
    assert len(node.permissions) == 1
    assert node.permissions[0].name == "test:manual"
    assert node.permissions[0].meta.pairs[0][0] == "module"
    assert node.permissions[0].meta.pairs[0][1] == "tests"

def test_shield_create_duplication_fails():
    Shield.create(name="test:dup", action="create", type="action", description="1", context="Ctx")
    with pytest.raises(ShieldRegistryError):
        Shield.create(name="test:dup", action="create", type="action", description="2", context="Ctx")

def test_shield_use_allows_execution():
    provider = MockProvider(allowed=True)
    
    executed = False
    def my_action():
        nonlocal executed
        executed = True
        return "Success"
        
    result = Shield.use(name="test:action", action="execute", type="action", context="Ctx", scopes=None)(provider, my_action)
    
    assert executed
    assert result == "Success"

def test_shield_use_denies_execution():
    provider = MockProvider(allowed=False)
    
    def my_action():
        return "Success"
        
    with pytest.raises(ShieldPermissionError) as exc_info:
        Shield.use(name="test:action", action="execute", type="action", context="Ctx", scopes=None)(provider, my_action)
        
    assert exc_info.value.name == "test:action"
    assert exc_info.value.context == "Ctx"
    assert "No permission for 'test:action'" in str(exc_info.value)


@pytest.mark.asyncio
async def test_shield_use_awaits_async_provider_before_callback():
    class AsyncDenyProvider(ResolverProvider):
        async def resolve(self, name, type_str, action, context, scopes, **kwargs):
            return False

    executed = False

    def callback():
        nonlocal executed
        executed = True
        return "must not run"

    result = Shield.use("async:action", "execute", "action", "Ctx", None)(
        AsyncDenyProvider(), callback
    )

    assert inspect.isawaitable(result)
    with pytest.raises(ShieldPermissionError):
        await result
    assert not executed


def test_shield_arg_is_a_fastapi_dependency_and_denies():
    class DenyProvider(ResolverProvider):
        def resolve(self, name, type_str, action, context, scopes, **kwargs):
            return False

    Shield._resolvers["ArgCtx"] = DenyProvider()
    dependency = Shield.arg(
        name="arg:read",
        action="read",
        type="argument",
        description="Read argument",
        default="fallback",
        context="ArgCtx",
    )
    assert isinstance(dependency, DependsParam)

    app = FastAPI()

    @app.get("/arg")
    def endpoint(value=dependency):
        return {"value": value}

    response = TestClient(app).get("/arg")
    assert response.status_code == 403


def test_shield_arg_returns_default_after_authorization():
    class AllowProvider(ResolverProvider):
        def resolve(self, name, type_str, action, context, scopes, **kwargs):
            return True

    Shield._resolvers["ArgCtx"] = AllowProvider()
    dependency = Shield.arg(
        name="arg:read",
        action="read",
        type="argument",
        description="Read argument",
        default="fallback",
        context="ArgCtx",
    )
    app = FastAPI()

    @app.get("/arg-allowed")
    def endpoint(value=dependency):
        return {"value": value}

    response = TestClient(app).get("/arg-allowed")
    assert response.status_code == 200
    assert response.json() == {"value": "fallback"}


def test_shield_registers_arg_permission_from_dependency_default():
    permission_registry.clear()

    @Shield.register(context="ArgCtx")
    class ArgController:
        def read(self, permission=Shield.arg(
            name="arg:read",
            action="read",
            type="argument",
            description="Read argument",
            default=None,
        )):
            return permission

    permissions = getattr(ArgController.read, "__shield_permissions__")
    assert permissions[0]["name"] == "arg:read"
    assert permissions[0]["context"] == "ArgCtx"

# --- Tests de Decoradores (Clase y Metodo) ---

from core.lib.decorators import Get

@Shield.register
class ExampleController:
    @Shield.need(name="example:read", action="read", type="endpoint", description="Read example")
    def read(self):
        pass

@Shield.register(context="CustomContext")
class CustomContextController:
    @Get("/custom")
    @Shield.need(name="custom:read", action="read", type="endpoint", description="Custom read")
    def read(self):
        pass
    
    def unannotated(self):
        pass

def test_shield_decorators_inject_metadata():
    assert getattr(ExampleController, "__shield_context_marker__") is True
    # sin contexto explícito, @Shield.register usa el nombre de la clase como fallback
    assert getattr(ExampleController, "__shield_context__") == "ExampleController"

    assert getattr(CustomContextController, "__shield_context_marker__") is True
    assert getattr(CustomContextController, "__shield_context__") == "CustomContext"
    
    perms = getattr(CustomContextController.read, "__shield_permissions__")
    assert len(perms) == 1
    assert perms[0]["name"] == "custom:read"
    assert perms[0]["context"] is None # hereda el de la clase en tiempo de escaneo

    # Verification of dependency injection
    deps = getattr(ExampleController.read, "__dependencies__")
    assert len(deps) == 1
    assert deps[0].__class__.__name__ == "Depends"

    # Verification of integration with Core HTTP decorator (`@Get`)
    route_def = getattr(CustomContextController.read, "__route_definition__")
    assert route_def is not None
    assert "dependencies" in route_def.kwargs
    assert len(route_def.kwargs["dependencies"]) == 1
    assert route_def.kwargs["dependencies"][0].__class__.__name__ == "Depends"

# --- Tests de Shield ARG ---

def test_shield_arg_descriptor():
    marker = Shield.arg(
        name="test:arg", 
        action="read",
        type="argument", 
        description="Arg desc",
        default="DefaultValue",
        context="ArgCtx",
        meta=("k", "v")
    )
    
    assert isinstance(marker, DependsParam)
    spec = marker.dependency.__shield_arg_spec__
    assert spec["permission"]["name"] == "test:arg"
    assert spec["permission"]["context"] == "ArgCtx"

# --- Tests de Scanner y Arbol Jerárquico ---

def test_shield_scan_resolves_and_builds_tree(tmp_path):
    # Crear un modulo temporal en el file system para que lo lea el scanner
    d = tmp_path / "src"
    d.mkdir()
    p = d / "fake_controller.py"
    
    content = '''
from core.security.shield import Shield

@Shield.register(context="ModuleA")
class ModuleAController:
    @Shield.need(name="modA:read", action="read", type="endpoint", description="Read A")
    def read(self): pass

@Shield.register  # Tomara el contexto default del scan o fallback
class ModuleBController:
    @Shield.need(name="modB:read", action="read", type="endpoint", description="Read B")
    def read(self): pass
    
    @Shield.need(name="custom:op", action="execute", type="endpoint", description="C", context="OverrideCtx")
    def op(self): pass
'''
    p.write_text(content)
    
    latest_dict = {}
    def receiver(d: dict):
        nonlocal latest_dict
        latest_dict = d

    # El scanner le pasa contexto global AppBase. 
    # El archivo se carga, ModuleA impone su propio context ("ModuleA")
    # ModuleB no impone contexto: @Shield.register usa el nombre de la clase
    # como fallback ("ModuleBController"), y queda colgado de "AppBase".
    # Y `op` impone "OverrideCtx", que colgando de "AppBase", se une
    Shield.scan(str(d), receiver, context="AppBase")
    
    # El arbol reconstruido a nivel global (de root) deberia tener "AppBase"
    # con ModuleA, ModuleBController y OverrideCtx como hijos
    assert "permissions" in latest_dict
    
    import json
    print("\n--- DICCIONARIO DE PERMISOS GENERADO ---")
    print(json.dumps(latest_dict, indent=2, default=str))
    print("----------------------------------------\n")

    # Check "AppBase" via directly querying the index as well for sanity
    app_base_node = permission_registry.get_node("AppBase")
    assert app_base_node is not None

    # ModuleB sin contexto explícito → fallback al nombre de la clase,
    # colgado de "AppBase" (el default del scan)
    module_b_node = permission_registry.get_node("ModuleBController")
    assert module_b_node is not None
    assert len(module_b_node.permissions) == 1
    assert module_b_node.permissions[0].name == "modB:read"
    assert module_b_node.permissions[0].context == "ModuleBController"
    assert "ModuleBController" in app_base_node.childs
    
    # Check OverrideCtx que fue colgado al AppBase ya que era el contexto default
    assert "OverrideCtx" in app_base_node.childs
    override_node = app_base_node.childs["OverrideCtx"]
    assert len(override_node.permissions) == 1
    assert override_node.permissions[0].name == "custom:op"
    
    # ModuleA fue insertado en el vacio o colgado del root porque declaro propio context pero sin padre explicito global
    module_a_node = permission_registry.get_node("ModuleA")
    assert module_a_node is not None
    assert module_a_node.permissions[0].name == "modA:read"

def test_clean_registry_empties_everything():
    Shield.create("test", "create", "t", "d", "c")
    assert permission_registry.get_node("c") is not None
    permission_registry.clear()
    assert permission_registry.get_node("c") is None


def test_shield_group_preserves_nested_children_in_menu_tree():
    class FiatChildren:
        currencies = Shield.can(
            "options.fiat.currencies",
            "read",
            "ui",
            description="Currencies",
        )

    class OptionsChildren:
        fiat = Shield.can(
            "options.fiat",
            "read",
            "ui",
            description="Fiat",
        ).children(FiatChildren)

    class NestedMenu(ShieldGroup):
        __context__ = "NestedMenu"

        options = Shield.can(
            "options",
            "read",
            "ui",
            description="Options",
        ).children(OptionsChildren)

    tree = NestedMenu.to_consume()

    assert tree["options"]["children"]["fiat"]["children"]["currencies"]["name"] == (
        "options.fiat.currencies"
    )
    options_node = permission_registry.get_node("options")
    assert options_node is not None
    assert "options.fiat" in options_node.childs


def test_scanner_continues_after_unexpected_module_import_error(monkeypatch):
    from core.security.shield import scanner as shield_scanner

    def broken_import(_module_name):
        raise SyntaxError("broken module")

    monkeypatch.setattr(shield_scanner.importlib, "import_module", broken_import)
    shield_scanner._inspect_file(__file__, None)


def test_scan_keeps_the_other_permissions_when_one_conflicts(tmp_path):
    """Un `(name, type)` con dos acciones no puede abortar el escaneo.

    `permissions` tiene UniqueConstraint(name, type) y una sola columna
    `action`: un nombre no puede representar dos acciones. El conflicto se
    reporta, pero ya no se pierde en silencio el resto del archivo.
    """
    d = tmp_path / "src"
    d.mkdir()
    p = d / "conflicting_controller.py"
    p.write_text(
        '''
from core.security.shield import Shield

@Shield.register(context="Conflicting")
class ConflictingController:
    @Shield.need(name="mod:read", action="read", type="endpoint", description="A")
    def read(self): pass

    @Shield.need(name="mod:shared", action="read", type="endpoint", description="B")
    def shared_read(self): pass

    @Shield.need(name="mod:shared", action="write", type="endpoint", description="C")
    def shared_write(self): pass

    @Shield.need(name="mod:tail", action="read", type="endpoint", description="D")
    def tail(self): pass
'''
    )

    Shield.scan(str(d), lambda data: None, context="AppBase")

    node = permission_registry.get_node("Conflicting")
    assert node is not None
    names = {item.name for item in node.permissions}
    assert "mod:read" in names
    assert "mod:shared" in names
    # El permiso que viene después del conflicto también debe estar.
    assert "mod:tail" in names


def test_scan_accepts_two_endpoints_sharing_one_permission(tmp_path):
    """Compartir un permiso entre endpoints es lo normal, no un error.

    La fila es una sola (permissions es única por name+type) y ambos endpoints
    resuelven contra ella al pedir (name, context, action, type).
    """
    d = tmp_path / "src"
    d.mkdir()
    p = d / "shared_controller.py"
    p.write_text(
        '''
from core.security.shield import Shield

@Shield.register(context="Shared")
class SharedController:
    @Shield.need(name="mod:list", action="read", type="endpoint", description="A")
    def index(self): pass

    @Shield.need(name="mod:list", action="read", type="endpoint", description="B")
    def detail(self): pass
'''
    )

    Shield.scan(str(d), lambda data: None, context="AppBase")

    node = permission_registry.get_node("Shared")
    assert node is not None
    assert [item.name for item in node.permissions] == ["mod:list"]
