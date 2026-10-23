from core.lib.register.extension import Extension
from core.config.settings import settings
from fastapi import FastAPI
import fastapi_plugins
from fastapi.middleware.cors import CORSMiddleware



class FastAPIPlugins(Extension):
    def __init__(self, app: FastAPI):
        self.app = app

    def extends(self):
        self.app = fastapi_plugins.register_middleware(
            self.app,
            middleware=[
                (
                    CORSMiddleware,
                    {
                        "allow_origins": [
                            origin.strip()
                            for origin in settings.AUTH_EXTENSION_ORIGINS.split(",")
                            if origin.strip()
                        ],
                        "allow_origin_regex": r"https?://localhost(:\d+)?",
                        "allow_credentials": True,
                        "allow_methods": [
                            "GET",
                            "POST",
                            "PUT",
                            "PATCH",
                            "DELETE",
                            "OPTIONS",
                        ],
                        "allow_headers": [
                            "Authorization",
                            "Content-Type",
                            "X-Correlation-Id",
                            "X-CSRF-Token",
                        ],
                        "expose_headers": ["X-Correlation-Id"],
                    },
                )
            ],
        )
