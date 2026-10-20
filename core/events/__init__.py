import asyncio
import functools
import inspect
from dataclasses import dataclass
from typing import (
    Any,
    Callable,
    Dict,
    Literal,
    Set,
    Tuple,
    Union,
    Awaitable,
    TYPE_CHECKING,
    Optional,
    Iterator,
    ParamSpec,
    TypeVar,
)
from .base.event import Event

P = ParamSpec("P")
R = TypeVar("R")

ExecutionMode = Literal["inline", "task", "thread", "queue"]


@dataclass(frozen=True)
class ExecutionPolicy:
    mode: ExecutionMode


class _TypeExecution:
    """Decorators that attach execution policy metadata to a handler."""

    @staticmethod
    def _decorate(mode: ExecutionMode, handler: Callable[P, R]) -> Callable[P, R]:
        policy = ExecutionPolicy(mode=mode)
        current = handler

        while current is not None:
            try:
                setattr(current, "_channel_event_execution", policy)
            except (AttributeError, TypeError):
                break
            current = getattr(current, "__wrapped__", None)

        return handler

    def inline(self, handler: Callable[P, R]) -> Callable[P, R]:
        return self._decorate("inline", handler)

    def task(self, handler: Callable[P, R]) -> Callable[P, R]:
        return self._decorate("task", handler)

    def thread(self, handler: Callable[P, R]) -> Callable[P, R]:
        return self._decorate("thread", handler)

    def queue(self, handler: Callable[P, R]) -> Callable[P, R]:
        return self._decorate("queue", handler)


_DEFAULT_EXECUTION_POLICY = ExecutionPolicy(mode="inline")


from .utils.type_check import type_check
from .types.channel_event import ABCChannelEvent, ABCEvent


if TYPE_CHECKING:
    from .base.event import TAction


class EventDependency:
    def __init__(self, dependency: Callable):
        self.dependency = dependency


# interator injection of result
def event_result(event: "ABCEvent"):
    try:
        return event.result
    except NameError:
        return None


class ChannelEvent(ABCChannelEvent):

    events: Dict[str, ABCEvent] = {}

    instances = None
    type_execution = _TypeExecution()

    def __new__(cls):
        if not cls.instances:

            cls.instances = super(ChannelEvent, cls).__new__(cls)
        return cls.instances

    def __init__(self):
        # Override to prevent ABCChannelEvent.__init__ from resetting self.events
        if not hasattr(self, "_runtime_loop"):
            self._runtime_loop: asyncio.AbstractEventLoop | None = None
            self._tasks: Set[asyncio.Task] = set()
            self._queues: Dict[int, asyncio.Queue] = {}
            self._queue_workers: Dict[int, asyncio.Task] = {}

    def _ensure_runtime_state(self) -> None:
        loop = asyncio.get_running_loop()

        if self._runtime_loop is loop:
            return

        self._runtime_loop = loop
        self._tasks = set()
        self._queues = {}
        self._queue_workers = {}

    @staticmethod
    def _execution_policy(handler: Callable) -> ExecutionPolicy:
        return getattr(
            handler,
            "_channel_event_execution",
            _DEFAULT_EXECUTION_POLICY,
        )

    async def _invoke_handler(
        self, handler: Callable, args: Tuple, kwargs: Dict
    ) -> Any:
        result = handler(*args, **kwargs)

        if inspect.isawaitable(result):
            return await result

        return result

    async def _invoke_in_thread(
        self, handler: Callable, args: Tuple, kwargs: Dict
    ) -> Any:
        result = await asyncio.to_thread(handler, *args, **kwargs)

        if inspect.isawaitable(result):
            return await result

        return result

    def _report_task_exception(self, task: asyncio.Task, source: str) -> None:
        if task.cancelled():
            return

        exception = task.exception()
        if exception is not None:
            loop = self._runtime_loop
            if loop is not None:
                loop.call_exception_handler(
                    {
                        "message": f"ChannelEvent {source} failed",
                        "exception": exception,
                        "task": task,
                    }
                )

    def _track_task(self, task: asyncio.Task, source: str = "task") -> asyncio.Task:
        self._tasks.add(task)

        def on_done(completed: asyncio.Task) -> None:
            self._tasks.discard(completed)
            self._report_task_exception(completed, source)

        task.add_done_callback(on_done)
        return task

    async def wait_for_tasks(self) -> None:
        while self._tasks:
            await asyncio.gather(*tuple(self._tasks), return_exceptions=True)

    async def _queue_worker(
        self,
        handler: Callable,
        queue: asyncio.Queue,
    ) -> None:
        while True:
            args, kwargs = await queue.get()
            try:
                await self._invoke_handler(handler, args, kwargs)
            except asyncio.CancelledError:
                raise
            except Exception as exception:
                loop = self._runtime_loop
                if loop is not None:
                    loop.call_exception_handler(
                        {
                            "message": "ChannelEvent queue handler failed",
                            "exception": exception,
                            "handler": handler,
                        }
                    )
            finally:
                queue.task_done()

    async def _enqueue_handler(
        self, handler: Callable, args: Tuple, kwargs: Dict
    ) -> None:
        self._ensure_runtime_state()
        handler_key = id(handler)
        queue = self._queues.get(handler_key)

        if queue is None:
            queue = asyncio.Queue()
            self._queues[handler_key] = queue
            self._queue_workers[handler_key] = asyncio.create_task(
                self._queue_worker(handler, queue)
            )

        await queue.put((args, kwargs))

    async def wait_for_queues(self) -> None:
        if self._queues:
            await asyncio.gather(
                *(queue.join() for queue in tuple(self._queues.values()))
            )

    async def shutdown(self) -> None:
        workers = tuple(self._queue_workers.values())
        tasks = tuple(self._tasks)

        for task in (*workers, *tasks):
            task.cancel()

        if workers or tasks:
            await asyncio.gather(*workers, *tasks, return_exceptions=True)

        self._queue_workers.clear()
        self._queues.clear()
        self._tasks.clear()

    async def _call_listeners(
        self, listeners: Set[Callable], args: Tuple, kwargs: Dict, event: "ABCEvent"
    ):
        self._ensure_runtime_state()

        for listener in tuple(listeners):
            sig = inspect.signature(listener)
            target_kwargs = {}

            # Check for generic **kwargs
            has_var_kwargs = any(
                p.kind == p.VAR_KEYWORD for p in sig.parameters.values()
            )

            # Handle regular params and DependsEvent
            for name, param in sig.parameters.items():
                if isinstance(param.default, EventDependency):
                    # dependency logic
                    dep_res = param.default.dependency(event)
                    target_kwargs[name] = dep_res
                elif name in kwargs:
                    target_kwargs[name] = kwargs[name]

            if has_var_kwargs:
                # Add remaining kwargs if **kwargs exists
                for k, v in kwargs.items():
                    if k not in target_kwargs:
                        target_kwargs[k] = v

            listener_args = args
            listener_kwargs = target_kwargs
            policy = self._execution_policy(listener)

            if policy.mode == "inline":
                await self._invoke_handler(
                    listener,
                    listener_args,
                    listener_kwargs,
                )
            elif policy.mode == "task":
                self._track_task(
                    asyncio.create_task(
                        self._invoke_handler(
                            listener,
                            listener_args,
                            listener_kwargs,
                        )
                    )
                )
            elif policy.mode == "thread":
                await self._invoke_in_thread(
                    listener,
                    listener_args,
                    listener_kwargs,
                )
            elif policy.mode == "queue":
                await self._enqueue_handler(
                    listener,
                    listener_args,
                    listener_kwargs,
                )
            else:
                raise ValueError(f"Unsupported execution mode: {policy.mode}")

    async def _iterator(self, event: "ABCEvent", func: Callable, *args, **kwargs):

        result = None

        await self._call_listeners(
            listeners=event._before_listeners, args=args, kwargs=kwargs, event=event
        )

        result = await self._invoke_handler(func, args, kwargs)

        event.result = result

        await self._call_listeners(
            listeners=event._after_listeners, args=args, kwargs=kwargs, event=event
        )

        event.result = None

        return result

    def DependsEvent(self, dependency: Callable):
        return EventDependency(dependency)

    def with_args_types(self, event: "ABCEvent"):

        def meta_decorator(*args_types, **kwargs_types):

            def decorator(
                func: Union[Callable[..., Any], Callable[..., Awaitable]],
            ) -> Any:

                def wrapper(*args, **kwargs):

                    type_check(args_types, kwargs_types, args, kwargs)

                    result = self._iterator(event, func, *args, **kwargs)
                    return result

                return wrapper

            return decorator

        return meta_decorator

    def listen_to(self, event_key: str):
        """



        listen a the execution of a function and emit to an event



        """

        self.events[event_key] = Event()

        event = self.events[event_key]

        return self.with_args_types(event)

    def subscribe_to(
        self,
        event_key: str,
        action: "TAction" = "before",
        handler: Callable[P, R] | None = None,
    ) -> Union[Callable[[Callable[P, R]], Callable[P, R]], Callable[P, R]]:
        """

        subscribe to an event

        """

        def decorator(
            handler: Callable[P, R],
        ) -> Callable[P, R]:

            event: ABCEvent | None = self.events.get(event_key)

            # If event not found create it

            if event is None:

                event = Event()

                self.events[event_key] = event

            event.add_listener(action, handler)

            @functools.wraps(handler)
            def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:

                return handler(*args, **kwargs)

            return wrapper

        if handler is None:

            # if handler is not passed, return decorator
            return decorator
        else:

            # if handler is passed, return decorator with handler

            return decorator(handler)

    def emit_to(self, event_key: str) -> "ABCEvent":
        """

        forced emit to event_key

        """

        event: ABCEvent | None = self.events.get(event_key)

        if event is None:

            event = Event()

            self.events[event_key] = event

        try:

            return event.prepare(self)

        except Exception as e:
            raise e


if __name__ == "__main__":

    async def test():

        channel = ChannelEvent()

        @channel.listen_to("test")(int, int, c=int, d=int)
        async def test_func(a, b, c, d):

            return a + b + c + d

        channel.subscribe_to(
            "test", "after", lambda *args, **kwargs: print(args, kwargs)
        )

        await test_func(1, 2, c=1, d=2)

        channel.emit_to("test").run(1, 2)

    asyncio.run(test())


async def test_type_execution_decorators_are_available_on_channel_instances():
    channel = ChannelEvent()

    @channel.type_execution.queue
    async def handler(_payload):
        return "queued"

    assert handler._channel_event_execution.mode == "queue"


async def test_dispatch_supports_sync_and_async_handlers_without_caller_adapters():
    channel = ChannelEvent()
    received = []

    def sync_handler(payload):
        received.append(("sync", payload))

    async def async_handler(payload):
        received.append(("async", payload))

    channel.subscribe_to("mixed", action="after", handler=sync_handler)
    channel.subscribe_to("mixed", action="after", handler=async_handler)

    event = channel.emit_to("mixed")
    await channel._iterator(event, lambda payload: payload, "payload")

    assert set(received) == {("sync", "payload"), ("async", "payload")}


async def test_task_execution_does_not_block_event_dispatch():
    channel = ChannelEvent()
    started = asyncio.Event()
    release = asyncio.Event()

    @channel.type_execution.task
    async def handler(_payload):
        started.set()
        await release.wait()

    channel.subscribe_to("task", action="after", handler=handler)

    event = channel.emit_to("task")
    await channel._iterator(event, lambda payload: payload, "payload")
    await asyncio.wait_for(started.wait(), timeout=1)

    assert not release.is_set()

    release.set()
    await channel.wait_for_tasks()


async def test_thread_execution_runs_sync_handler_outside_event_loop_thread():
    import threading

    channel = ChannelEvent()
    event_loop_thread = threading.get_ident()
    handler_thread = None

    @channel.type_execution.thread
    def handler(_payload):
        nonlocal handler_thread
        handler_thread = threading.get_ident()

    channel.subscribe_to("thread", action="after", handler=handler)

    event = channel.emit_to("thread")
    await channel._iterator(event, lambda payload: payload, "payload")

    assert handler_thread is not None
    assert handler_thread != event_loop_thread


async def test_queue_execution_runs_handler_and_can_be_drained():
    channel = ChannelEvent()
    received = []

    @channel.type_execution.queue
    async def handler(payload):
        received.append(payload)

    channel.subscribe_to("queue", action="after", handler=handler)

    event = channel.emit_to("queue")
    await channel._iterator(event, lambda payload: payload, "payload")
    await channel.wait_for_queues()
    await channel.shutdown()

    assert received == ["payload"]


async def test_execution_policy_survives_subscription_decorator_order():
    channel = ChannelEvent()
    received = []

    @channel.type_execution.queue
    @channel.subscribe_to("wrapped", action="after")
    async def handler(payload):
        received.append(payload)

    event = channel.emit_to("wrapped")
    await channel._iterator(event, lambda payload: payload, "payload")
    await channel.wait_for_queues()
    await channel.shutdown()

    assert received == ["payload"]


async def test_concurrent_run_calls_keep_their_arguments_isolated():
    channel = ChannelEvent()
    received = []
    completed = asyncio.Event()

    async def handler(payload):
        received.append(payload)
        if len(received) == 2:
            completed.set()

    channel.subscribe_to("isolated", action="after", handler=handler)

    channel.emit_to("isolated").run(1)
    channel.emit_to("isolated").run(2)

    await asyncio.wait_for(completed.wait(), timeout=1)

    assert sorted(received) == [1, 2]
