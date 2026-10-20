import inspect
import functools
from typing import Callable, TypeVar, cast
from core.events import ChannelEvent
from core.lib.hooks.wrapper import _wrap_hooks_handler

channel = ChannelEvent()

T = TypeVar("T")


def on_user_created(func: Callable[..., T]) -> Callable[..., T]:
    """Decorator to register a function to run when an user is created."""
    handler = _wrap_hooks_handler(func)
    return cast(
        Callable[..., T],
        channel.subscribe_to("user.created", action="after", handler=handler),
    )



def trigger_user_created(
    func: Callable[..., T],
) -> Callable[..., T]:
    """Decorator to trigger the user.created event after a successful execution."""

    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        result = (
            await func(*args, **kwargs)
            if inspect.iscoroutinefunction(func)
            else func(*args, **kwargs)
        )

        if isinstance(result, tuple) and len(result) == 2:
            data, err = result
            if not err and data:
                channel.emit_to("user.created").run(data)
        elif result:
            channel.emit_to("user.created").run(result)

        return result

    return cast(Callable[..., T], wrapper)