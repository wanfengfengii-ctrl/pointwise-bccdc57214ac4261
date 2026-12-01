from collections import deque
from dataclasses import dataclass, field
from threading import RLock
from uuid import uuid4


@dataclass(frozen=True, slots=True)
class DevicePage:
    page_number: int
    text: str


@dataclass(frozen=True, slots=True)
class DeviceRequest:
    pages: tuple[DevicePage, ...]
    supply_pack: str = 'default'


@dataclass(frozen=True, slots=True)
class DeviceReply:
    task_id: str
    entries: tuple[tuple[int, str], ...]


@dataclass(frozen=True, slots=True)
class PrintedSheet:
    sheet_id: str
    text: str


class DeviceFailure(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class _Scenario:
    events: tuple[int, ...] | None = None
    reply: str = 'ok'
    before_reply: int | None = None
    manifest: str = 'ordered'


@dataclass(slots=True)
class _Task:
    pack: str
    events: deque[tuple[DevicePage, bool]]
    reply_entries: list[tuple[int, str]] | None
    out_of_paper: bool = field(default=False)


class DeviceRig:
    def __init__(self, *, serial_prefix: str | None = None):
        self._prefix = serial_prefix if serial_prefix is not None else uuid4().hex
        self._lock = RLock()
        self._packs: dict[str, deque[str]] = {}
        self._known_stock: set[str] = set()
        self._tasks: dict[str, _Task] = {}
        self._tray: list[PrintedSheet] = []
        self._submissions: list[DeviceRequest] = []
        self._scenarios: deque[_Scenario] = deque()
        self._stock_counter = 0

    @property
    def submissions(self) -> tuple[DeviceRequest, ...]:
        with self._lock:
            return tuple(self._submissions)

    def task_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._tasks)

    def load_supply(self, name: str, sheet_ids: tuple[str, ...]) -> None:
        with self._lock:
            stock = tuple(sheet_ids)
            if not name or any(not isinstance(item, str) or not item.strip() for item in stock):
                raise ValueError('供纸包名称和原纸号必须有效。')
            unique = set(stock)
            if len(unique) != len(stock) or self._known_stock.intersection(unique):
                raise ValueError('同一原纸只能装入一次。')
            self._known_stock.update(unique)
            self._packs.setdefault(name, deque()).extend(stock)

    def queue_scenario(self, events: tuple[int, ...] | None = None, *, reply: str = 'ok',
                       before_reply: int | None = None, manifest: str = 'ordered') -> None:
        # Positive events print one page. Negative events consume a page without printing it.
        if reply not in ('ok', 'lost', 'failed') or manifest not in ('ordered', 'reverse', 'duplicate', 'short'):
            raise ValueError('无效台架场景。')
        if before_reply is not None and (reply != 'lost' or before_reply < 0):
            raise ValueError('只有失答场景可在事件队列排空前返回。')
        with self._lock:
            self._scenarios.append(_Scenario(None if events is None else tuple(events),
                                             reply, before_reply, manifest))

    def _take_sheet(self, pack: str) -> str | None:
        if pack in self._packs:
            return self._packs[pack].popleft() if self._packs[pack] else None
        if pack != 'default':
            return None
        while True:
            self._stock_counter += 1
            sheet_id = f'{self._prefix}-P{self._stock_counter:06d}'
            if sheet_id not in self._known_stock:
                self._known_stock.add(sheet_id)
                return sheet_id

    def _run_events(self, task: _Task, count: int) -> None:
        for _ in range(min(count, len(task.events))):
            page, emit = task.events.popleft()
            if not emit:
                continue
            sheet_id = self._take_sheet(task.pack)
            if sheet_id is None:
                task.out_of_paper = True
                continue
            self._tray.append(PrintedSheet(sheet_id, page.text))
            if task.reply_entries is not None:
                task.reply_entries.append((page.page_number, sheet_id))

    def submit(self, request: DeviceRequest) -> DeviceReply:
        with self._lock:
            pages = {page.page_number: page for page in request.pages}
            if not pages or len(pages) != len(request.pages) or any(number <= 0 for number in pages):
                raise DeviceFailure('invalid_request')
            scenario = self._scenarios.popleft() if self._scenarios else _Scenario()
            order = tuple(pages) if scenario.events is None else scenario.events
            if len(order) != len(pages) or set(map(abs, order)) != set(pages):
                raise ValueError('台架场景必须为每个请求页指定一个事件。')
            events = deque((pages[abs(number)], number > 0) for number in order)
            task_id = f'{self._prefix}-T{len(self._tasks) + 1:06d}'
            task = _Task(request.supply_pack, events, [] if scenario.reply == 'ok' else None)
            self._submissions.append(request)
            self._tasks[task_id] = task
            if scenario.reply == 'failed':
                task.events.clear()
                raise DeviceFailure('device_rejected')
            steps = len(events) if scenario.before_reply is None else scenario.before_reply
            self._run_events(task, steps)
            if scenario.reply == 'lost':
                raise DeviceFailure('reply_lost')
            if task.out_of_paper:
                task.reply_entries = None
                raise DeviceFailure('out_of_paper')
            entries = task.reply_entries
            task.reply_entries = None
            if scenario.manifest == 'reverse':
                entries.reverse()
            elif scenario.manifest == 'short':
                entries = entries[:-1]
            elif scenario.manifest == 'duplicate' and entries:
                if len(entries) > 1:
                    entries[1] = (entries[1][0], entries[0][1])
                else:
                    entries.append(entries[0])
            return DeviceReply(task_id, tuple(entries))

    def advance(self, task_id: str, steps: int = 1) -> bool:
        if type(steps) is not int or steps < 0:
            raise ValueError('推进步数须为非负整数。')
        with self._lock:
            task = self._tasks[task_id]
            self._run_events(task, steps)
            return not task.events

    def observe_drain(self, task_id: str) -> bool:
        with self._lock:
            return not self._tasks[task_id].events

    def read_tray(self) -> tuple[PrintedSheet, ...]:
        with self._lock:
            return tuple(self._tray)
