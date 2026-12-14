"""Exports públicos del paquete de registro de rutas."""

from core.lib.register.auto_router_api import auto_router_api
from core.lib.register.auto_router_templates import auto_router_templates
from core.lib.register.addon_loader import load_addons
from core.lib.register.controller import Controller
from core.lib.register.exceptions import (
    ApiControllerMissingError,
    ControllerFileNotFoundWarning,
    DuplicateRouteHandlerError,
    TemplateControllerMissingError,
    TemplateFileNotFoundWarning,
)
from core.lib.register.template import Template
from core.lib.register.service import Service
from core.lib.register.partial import Partial
from core.lib.register.mcp import MCP, MCPServerConfig
from core.lib.register.auto_router_mcp import auto_router_mcp
from core.lib.source import Source, Apis, Pages, Partials, RouteInfo

__all__: list[str] = [
    "auto_router_api",
    "auto_router_templates",
    "load_addons",
    "ApiControllerMissingError",
    "Controller",
    "ControllerFileNotFoundWarning",
    "DuplicateRouteHandlerError",
    "Template",
    "TemplateControllerMissingError",
    "TemplateFileNotFoundWarning",
    "Service",
    "Partial",
    # Source injection
    "Source",
    "Apis",
    "Pages",
    "Partials",
    "RouteInfo",
    "MCP",
    "MCPServerConfig",
    "auto_router_mcp",
]
