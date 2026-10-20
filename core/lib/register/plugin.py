from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Union

if TYPE_CHECKING:
    from fastapi import FastAPI

PluginMethod = Union[Callable[[], None], Callable[[], Awaitable[None]]]

class Plugin(ABC):
    app: 'FastAPI'
    
    def __init__(self, app: 'FastAPI'):
        self.app = app

    @abstractmethod
    def init(self) -> Union[None, Awaitable[None]]:
        pass

    @abstractmethod
    def terminate(self) -> Union[None, Awaitable[None]]:
        pass