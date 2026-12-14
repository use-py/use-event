---
name: use-event
description: "当需要用 use-event 在 Python 进程内发布订阅事件、注册同步或异步 handler、控制优先级、临时注册 handler，或排查 handler 未执行、异常被吞和异步派发不等待问题时使用；覆盖 EventBus、on/emit/off 的真实 API 与常见坑。"
---

<!-- 可复用模板：保留下面 10 个二级标题，替换包名、版本、API 事实与示例即可。 -->

# use-event

基准版本：**use-event 0.2.2**（main commit `0166885`）。`pyproject.toml` 与 PyPI 发布版本都是 **0.2.2**，Python 约束 `>=3.11,<4.0`，license MIT；包内 `__version__` 由 `importlib.metadata` 读取已安装包版本，当前返回 **0.2.2**。运行时无第三方依赖。
本文件以仓库 `src/`、`pyproject.toml`、README 和 `tests/` 为准。README 中的基本示例可用，但异步行为的关键边界是“emit 后继续执行”，下文会展开。

## When to use / When not to use

**适合使用：**

- 在同一个 Python 进程内做松耦合事件分发，避免业务代码直接依赖所有后续动作。
- 用装饰器、显式函数或上下文管理器注册同步 handler。
- 同一事件内按优先级排序 handler；数字越小越先执行，相同优先级按注册顺序执行。
- 在事件循环或普通同步代码中调用 async handler；库会自动检测并调度执行。
- 用 `EventBus()` 创建独立事件总线，隔离测试或不同业务域的全局状态。

**不适合使用：**

- 需要跨进程、跨服务、持久化、重试、死信、回放或消息确认：这是进程内事件总线，不是消息队列。
- 需要拿到 handler 的返回值、等待所有 async handler 完成，或用 emit 的结果做后续流程：`emit()` 固定返回 `None`。
- 需要 handler 异常中断发布方、事务回滚或严格全序执行：异常会被捕获并写 warning 日志。
- 混合同步和 async handler 且优先级必须跨类型严格生效：库先执行所有同步 handler，再调度所有 async handler。
- 需要事件类型、payload schema 校验、通配符、命名空间或事件继承：事件名只是字符串，payload 透传。

## Install & prerequisites

```bash
# shell：安装发布版
pip install use-event

# shell：从当前 main 做开发安装并跑测试
poetry install --with test
poetry run python -m pytest -q
```

预期：

- 当前 PyPI 发布版是 `use-event 0.2.2`，Requires-Python `>=3.11,<4.0`，license MIT，与 main 一致。
- `python -c "import use_event; print(use_event.on)"` 能正常导入并打印函数对象。
- 基础事件总线无外部服务；FastAPI 示例才需要单独安装 `fastapi`，它不是本包依赖。

前置条件：

- Python `>=3.11,<4.0`；仓库 CI 只测最低支持的 3.11。
- 导入名固定为 `use_event`，包名为 `use-event`。
- 公开 API 是 `EventBus`、`EventHandler`、`EventContextManager`、`on`、`emit`、`off`；顶层函数绑定模块级默认总线。

## Quick start

优先用独立 `EventBus()`，避免测试或多个模块互相污染模块级默认总线。

```python
# file: quickstart.py
from use_event import EventBus


events = EventBus()
received = []


@events.on("order_created")
def handle_order(order_id, status, *, source):
    received.append((order_id, status, source))


events.emit("order_created", "ORD-001", "paid", source="web")
events.off("order_created", handle_order)
events.emit("order_created", "ORD-002", "paid", source="app")

print(received)
```

预期输出：

```text
[('ORD-001', 'paid', 'web')]
```

- `emit` 把位置参数和关键字参数原样传给每个 handler；handler 返回值会被丢弃。
- `off(event, handler)` 按函数对象移除；移除后再 emit 不会调用它。
- `emit` 一个没有 handler 的事件不会报错。

## Decorator

这里指事件 handler 注册。顶层签名为 `on(event_name, handler=None, priority=0)`：

- `handler` 省略时返回装饰器；装饰器原样返回函数，不改变其签名或直接调用的返回值。
- `handler` 传入时返回 `EventContextManager`；只有进入 `with` 才注册，退出时移除。
- `priority` 默认是 `0`；同组 handler 先按数字升序，再按注册顺序执行。
- 装饰器在 import 时立即注册；模块级 `@on(...)` 会写入全局默认总线。

```python
# file: decorator_priority.py
from use_event import EventBus


events = EventBus()
order = []


@events.on("order_created", priority=2)
def log_order(order_id):
    order.append(f"log:{order_id}")


@events.on("order_created", priority=1)
def send_email(order_id):
    order.append(f"email:{order_id}")


@events.on("order_created", priority=1)
def reserve_stock(order_id):
    order.append(f"stock:{order_id}")


events.emit("order_created", "ORD-001")
print(order)
```

预期输出：

```text
['email:ORD-001', 'stock:ORD-001', 'log:ORD-001']
```

上下文管理器适合临时订阅，异常路径也会清理：

```python
# file: temporary_handler.py
from use_event import EventBus


events = EventBus()
seen = []


def temporary_handler(event_name):
    seen.append(event_name)


with events.on("temporary_event", temporary_handler, priority=1):
    events.emit("temporary_event", "inside")

events.emit("temporary_event", "outside")
print(seen)
```

预期输出：

```text
['inside']
```

`off(event)` 不传 handler 时清空该事件的全部 handler。`off` 找不到 handler 时保持静默，不抛异常。

## FastAPI

use-event 没有 FastAPI 中间件或路由集成；应用集成就是把 `EventBus` 放进应用生命周期，并在 shutdown 时确保不再派发事件。同步 handler 会随 `emit` 直接执行，下面的示例可离线验证：

```python
# file: fastapi_app.py
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.testclient import TestClient

from use_event import EventBus


audit = []


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.events = EventBus()
    @app.state.events.on("user_created")
    def audit_user(user_id):
        audit.append(f"created:{user_id}")

    yield
    app.state.events = None


app = FastAPI(lifespan=lifespan)

@app.post("/users/{user_id}")
def create_user(user_id: int):
    app.state.events.emit("user_created", user_id)
    return {"id": user_id}


if __name__ == "__main__":
    with TestClient(app) as client:
        response = client.post("/users/1")
    print(response.status_code, response.json())
    print(audit)
```

预期输出：

```text
200 {'id': 1}
['created:1']
```

在 async route 中注册 async handler 时，`emit()` 会创建后台 task 并立即返回。FastAPI 不会替你等待它；如果响应前必须完成事件处理，要在应用层显式记录并 await 这些 task。进程 shutdown 前也要等待仍在执行的 async handler，否则它们可能被取消或不完成。

## Backend choices

use-event 没有 backend 架构；选择点是“同步组”和“async 组”的执行语义。

| 场景 | 当前行为 |
| --- | --- |
| 只注册同步 handler | 取排序后的 handler，按顺序同步执行；`emit` 返回后它们都已完成。 |
| 只注册 async handler | 在事件循环中用 `asyncio.create_task` 并发执行；不在事件循环中时启动 daemon 线程并 `asyncio.run`。 |
| 混合同步与 async handler | 先执行全部同步 handler，再调度全部 async handler；优先级不跨这两个组重排。 |
| 同组相同优先级 | 按注册顺序执行或创建。 |
| handler 抛异常 | 捕获后用 `logging.getLogger("use_event.core").warning` 记录，后续 handler 继续执行。 |
| handler 返回值 | 不收集、不返回；`emit()` 固定返回 `None`。 |

```python
# file: dispatch_groups.py
import asyncio
import time

from use_event import EventBus


events = EventBus()
results = []


@events.on("user_created", priority=10)
def sync_second(user_id):
    results.append(f"sync-second:{user_id}")


@events.on("user_created", priority=1)
async def async_handler(user_id):
    await asyncio.sleep(0.01)
    results.append(f"async:{user_id}")


@events.on("user_created", priority=5)
def sync_first(user_id):
    results.append(f"sync-first:{user_id}")


events.emit("user_created", 1)
time.sleep(0.03)
print(results)
```

预期输出：

```text
['sync-first:1', 'sync-second:1', 'async:1']
```

async handler 并发启动；不要用它们之间的完成顺序表达业务优先级。上面的输出由 `asyncio.sleep` 时长固定，真实 I/O 的完成顺序可能变化。

异常边界和返回值边界可以用下面的离线示例验证：

```python
# file: error_boundary.py
import logging

from use_event import EventBus


logger = logging.getLogger("use_event.core")
records = []


class CollectWarnings(logging.Handler):
    def emit(self, record):
        records.append(self.format(record))


logger.addHandler(CollectWarnings(level=logging.WARNING))
logger.setLevel(logging.WARNING)

events = EventBus()
results = []


@events.on("task_finished", priority=1)
def failing_handler():
    raise ValueError("boom")


@events.on("task_finished", priority=2)
def working_handler():
    results.append("working")
    return "return-value-ignored"


emit_result = events.emit("task_finished")
print(results, type(emit_result).__name__)
print(records[0])
```

预期输出：

```text
['working'] NoneType
Error in sync handler failing_handler: boom
```

## Configuration matrix

| API | 签名/字段 | 默认值 | 行为 |
| --- | --- | --- | --- |
| `EventBus()` | 无参数 | 空监听器表 | 独立事件总线；推荐用于测试和多业务域。 |
| `bus.on(event_name, handler=None, priority=0)` | `handler=None` | `priority=0` | 省略 handler 返回装饰器；传入 handler 返回上下文管理器。 |
| `bus.emit(event_name, *args, **kwargs)` | payload 透传 | 无 | 返回 `None`；不等待 async handler。 |
| `bus.off(event_name, handler=None)` | `handler=None` | 清空该事件 | 传 handler 时只移除第一个匹配的函数对象。 |
| `EventHandler` | `func`, `priority`, `is_async`, `registration_order` | `priority=0` | dataclass；后三个由初始化或总线维护。 |
| `EventContextManager` | 总线、事件名、handler、优先级 | 无 | `__enter__` 注册，`__exit__` 移除。 |
| 顶层 `on/emit/off` | 与实例方法相同 | 全局默认总线 | 便于小型脚本；进程内全局共享状态。 |

配置边界：

- Python 下限 `3.11`，上限 `<4.0`。
- 运行时依赖：无。
- 事件名是普通字符串，没有模式匹配或层级派发。
- 日志器名是 `use_event.core`；发布源码不会抛出 handler 内部异常。

## Common pitfalls

1. **顶层默认总线是进程内全局状态**：多个模块对同一事件注册会影响彼此；应用和测试优先用独立 `EventBus()`。
2. **`with on(event, handler)` 才注册**：`events.on(event, handler)` 返回的对象本身还没有注册 handler；装饰器模式才是 import 时立即注册。
3. **emit 不等待 async handler**：async handler 是 fire-and-forget。普通同步代码中它在 daemon 线程的事件循环里执行；事件循环中它成为 task。
4. **优先级不跨同步/async 组**：即使 async handler 优先级更小，也会在所有同步 handler 之后调度。
5. **handler 异常不会传播**：发布方不会看到异常，handler 后面的 handler 仍执行；需要失败感知时要自己写日志、队列或显式调用。
6. **返回值被丢弃**：不要把事件 handler 当作会返回结果的回调；`emit()` 永远返回 `None`。
7. **`off` 按函数对象匹配**：装饰原函数、闭包或 lambda 后要保留原引用；传新 lambda 无法移除旧闭包。重复注册同一个函数时一次只移除一个。
8. **参数不匹配只会被记录**：payload 不是 schema 校验过的；签名不一致会捕获为异常并继续其他 handler。
9. **异步完成顺序不确定**：同组 async handler 按优先级/注册顺序创建，但并发完成顺序取决于各自 I/O 或延时。
10. **库不做线程安全承诺**：多线程同时注册、移除或 emit 时，调用方需要自行同步。
11. **没有通配符或层级事件**：`"user.*"` 只是一个普通字符串，不会匹配 `"user.created"`。
12. **`__version__` 依赖已安装的包元数据**：它通过 `importlib.metadata` 读取已安装包的版本；直接在源码目录运行而没有安装本包时，查不到元数据会回退成 `0.0.0`。核对已安装版本用 `importlib.metadata.version("use-event")`。

## Validation

仓库自身基线：

```bash
# shell：在仓库根目录执行
poetry install --with test
poetry run python -m pytest -q
```

隔离环境验证（不要复用仓库 `.venv`）：

```bash
# shell：安装仓库源码并检查公开 API
uv venv /tmp/use-event-skill-venv --python 3.11
uv pip install --python /tmp/use-event-skill-venv/bin/python -e .
uv pip install --python /tmp/use-event-skill-venv/bin/python fastapi
uv pip install --python /tmp/use-event-skill-venv/bin/python httpx2
/tmp/use-event-skill-venv/bin/python check_public_api.py
```

```python
# file: check_public_api.py
import use_event


REQUIRED = [
    "EventBus",
    "EventHandler",
    "EventContextManager",
    "on",
    "emit",
    "off",
]

assert set(use_event.__all__) == set(REQUIRED)
assert all(hasattr(use_event, name) for name in REQUIRED)
print(f"public API OK: {len(REQUIRED)} names")
```

预期输出：

```text
public API OK: 6 names
```

接入后的行为验收：

- 同一事件注册多个同步 handler 时，优先级数字小的先执行；相同优先级保持注册顺序。
- `off(event, handler)` 后再 emit，该 handler 不执行；`with events.on(...)` 退出后临时 handler 不执行。
- handler 抛异常时进程继续运行，其他 handler 执行，`use_event.core` logger 收到 warning。
- async handler 的执行结果在 `emit()` 后不是立即可见的；等待足够时间或显式 await 应用层 task 后再断言。
- 混合派发时同步 handler 全部先执行，再出现 async handler 的结果。

## Version & compatibility

- **基准**：main commit `0166885`；`pyproject.toml` 版本 `0.2.2`，Python 约束 `^3.11`（即 `>=3.11,<4.0`），license MIT。
- **发布状态**：PyPI 当前版本是 `0.2.2`，Requires-Python `>=3.11,<4.0`，license MIT，与 main 的 `pyproject.toml` 一致。
- **版本号读取**：`use_event.__version__` 由 `importlib.metadata` 读取已安装包版本，当前为 `0.2.2`，与 `pyproject.toml` 一致；核对已安装包也可直接用 `importlib.metadata.version("use-event")`。
- **依赖边界**：无运行时依赖；测试依赖 Poetry 的 `test` group。FastAPI 只是集成示例依赖，不是包依赖。
- **API 稳定性**：项目仍是 0.x，minor 或补丁版本可能继续调整行为；建议约束为 `use-event>=0.2,<0.3`。
- **发布边界**：`skills/use-event/SKILL.md` 只存在于仓库，不会进入 wheel；wheel 只包含 `use_event/` 包。
