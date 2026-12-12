from dataclasses import dataclass, field
from enum import Enum
import threading
import time
from typing import Any, Callable, Dict, List, Optional


class SimulationMode(str, Enum):
    PLAY = "PLAY"
    PAUSE = "PAUSE"
    STEP = "STEP"


class ThreadState(str, Enum):
    RUNNING = "RUNNING"
    BLOCKED = "BLOCKED"


@dataclass
class WorkerStatus:
    worker_id: str
    role: str
    state: ThreadState = ThreadState.RUNNING
    reason: str = "Ready"
    delay: float = 1.5
    last_action: str = "Initialized"


@dataclass
class SimulationSnapshot:
    tick: int
    buffer: List[Any]
    capacity: int
    mode: SimulationMode
    empty_count: int
    full_count: int
    mutex_locked: bool
    mutex_owner: Optional[str]
    num_producers: int
    num_consumers: int
    workers: Dict[str, WorkerStatus]
    logs: List[str] = field(default_factory=list)
    last_event: Optional[Dict[str, Any]] = None


class ProducerConsumerSimulation:
    def __init__(
        self,
        capacity: int = 4,
        num_producers: int = 2,
        num_consumers: int = 2,
        producer_delay: float = 1.5,
        consumer_delay: float = 1.8,
        on_update: Optional[Callable[[SimulationSnapshot], None]] = None,
    ) -> None:
        if capacity <= 0:
            raise ValueError("Buffer capacity must be greater than 0")

        self.capacity = max(2, min(12, int(capacity)))
        self.num_producers = max(1, min(6, int(num_producers)))
        self.num_consumers = max(1, min(6, int(num_consumers)))
        self.producer_delay = max(0.2, min(6.0, float(producer_delay)))
        self.consumer_delay = max(0.2, min(6.0, float(consumer_delay)))

        self.buffer: List[Any] = []
        self._item_counter = 0
        self._tick = 0

        # Semaphores and mutex for bounded buffer synchronization in Python
        self.empty = threading.Semaphore(self.capacity)
        self.full = threading.Semaphore(0)
        self.mutex = threading.Lock()

        self._empty_value = self.capacity
        self._full_value = 0
        self._mutex_owner: Optional[str] = None
        self._last_event: Optional[Dict[str, Any]] = None

        self._mode = SimulationMode.PAUSE
        self._mode_condition = threading.Condition()
        self._step_budget = 0
        self._stop_event = threading.Event()
        self._state_lock = threading.Lock()
        self._on_update = on_update

        self._logs: List[str] = []
        self._workers: Dict[str, WorkerStatus] = {}
        self._threads: List[threading.Thread] = []

        self._init_workers()

    def _init_workers(self) -> None:
        self._workers.clear()
        for i in range(1, self.num_producers + 1):
            wid = f"P{i}"
            self._workers[wid] = WorkerStatus(
                worker_id=wid,
                role="PRODUCER",
                delay=self.producer_delay,
                last_action="Ready to produce",
            )
        for i in range(1, self.num_consumers + 1):
            wid = f"C{i}"
            self._workers[wid] = WorkerStatus(
                worker_id=wid,
                role="CONSUMER",
                delay=self.consumer_delay,
                last_action="Ready to consume",
            )

    def start(self) -> None:
        if self._threads:
            return
        self._stop_event.clear()
        for wid, status in self._workers.items():
            target = (
                self._producer_loop if status.role == "PRODUCER" else self._consumer_loop
            )
            t = threading.Thread(target=target, args=(wid,), name=wid, daemon=True)
            self._threads.append(t)
            t.start()
        self._record_log(
            f"Simulation initialized in PAUSE mode (Capacity={self.capacity}, P={self.num_producers}, C={self.num_consumers}).",
            {"type": "INIT"},
        )
        self._emit_snapshot()

    def stop(self) -> None:
        self._stop_event.set()
        with self._mode_condition:
            self._mode_condition.notify_all()
        for t in self._threads:
            t.join(timeout=1.0)
        self._threads.clear()

    def reconfigure(
        self,
        capacity: Optional[int] = None,
        num_producers: Optional[int] = None,
        num_consumers: Optional[int] = None,
        producer_delay: Optional[float] = None,
        consumer_delay: Optional[float] = None,
        keep_playing: bool = False,
    ) -> None:
        was_playing = keep_playing or (self._mode == SimulationMode.PLAY)
        self.stop()

        with self._state_lock:
            if capacity is not None:
                self.capacity = max(2, min(12, int(capacity)))
            if num_producers is not None:
                self.num_producers = max(1, min(6, int(num_producers)))
            if num_consumers is not None:
                self.num_consumers = max(1, min(6, int(num_consumers)))
            if producer_delay is not None:
                self.producer_delay = max(0.2, min(6.0, float(producer_delay)))
            if consumer_delay is not None:
                self.consumer_delay = max(0.2, min(6.0, float(consumer_delay)))

            self.buffer = []
            self._item_counter = 0
            self.empty = threading.Semaphore(self.capacity)
            self.full = threading.Semaphore(0)
            self.mutex = threading.Lock()
            self._empty_value = self.capacity
            self._full_value = 0
            self._mutex_owner = None
            self._step_budget = 0
            self._mode = SimulationMode.PLAY if was_playing else SimulationMode.PAUSE
            self._init_workers()

        self.start()

    def play(self) -> None:
        with self._mode_condition:
            self._mode = SimulationMode.PLAY
            self._step_budget = 0
            self._mode_condition.notify_all()
        self._record_log("Simulation mode switched to PLAY.", {"type": "MODE", "mode": "PLAY"})
        self._emit_snapshot()

    def pause(self) -> None:
        with self._mode_condition:
            self._mode = SimulationMode.PAUSE
            self._step_budget = 0
            self._mode_condition.notify_all()
        self._record_log("Simulation mode switched to PAUSE.", {"type": "MODE", "mode": "PAUSE"})
        self._emit_snapshot()

    def step_forward(self, steps: int = 1) -> None:
        count = max(1, int(steps))
        with self._mode_condition:
            self._mode = SimulationMode.STEP
            self._step_budget += count
            self._mode_condition.notify_all()
        self._record_log(f"Step Forward requested ({count} step).", {"type": "STEP", "steps": count})
        self._emit_snapshot()

    def set_role_speed(self, role: str, delay: float) -> None:
        role_upper = role.upper()
        safe_delay = max(0.2, min(6.0, float(delay)))
        with self._state_lock:
            if role_upper == "PRODUCER":
                self.producer_delay = safe_delay
            elif role_upper == "CONSUMER":
                self.consumer_delay = safe_delay
            for status in self._workers.values():
                if status.role == role_upper:
                    status.delay = safe_delay
        self._record_log(
            f"{role_upper} delay set to {safe_delay:.2f}s.",
            {"type": "SPEED", "role": role_upper, "delay": safe_delay},
        )
        self._emit_snapshot()

    def _acquire_step_permission(self) -> bool:
        with self._mode_condition:
            while not self._stop_event.is_set():
                if self._mode == SimulationMode.PLAY:
                    return True
                if self._mode == SimulationMode.STEP and self._step_budget > 0:
                    self._step_budget -= 1
                    if self._step_budget == 0:
                        self._mode = SimulationMode.PAUSE
                    return True
                self._mode_condition.wait(timeout=0.1)
        return False

    def _set_worker_state(
        self,
        wid: str,
        state: ThreadState,
        reason: str,
        action: Optional[str] = None,
        emit: bool = True,
    ) -> None:
        with self._state_lock:
            ws = self._workers[wid]
            ws.state = state
            ws.reason = reason
            if action is not None:
                ws.last_action = action
        if emit:
            self._emit_snapshot()

    def _get_worker_delay(self, wid: str) -> float:
        with self._state_lock:
            return self._workers[wid].delay

    def _record_log(self, message: str, event: Optional[Dict[str, Any]] = None) -> None:
        with self._state_lock:
            self._tick += 1
            self._logs.append(f"[T{self._tick:04d}] {message}")
            self._logs = self._logs[-120:]
            if event is not None:
                self._last_event = {**event, "tick": self._tick}

    def _emit_snapshot(self) -> None:
        if not self._on_update:
            return
        with self._state_lock:
            snap = SimulationSnapshot(
                tick=self._tick,
                buffer=list(self.buffer),
                capacity=self.capacity,
                mode=self._mode,
                empty_count=self._empty_value,
                full_count=self._full_value,
                mutex_locked=self._mutex_owner is not None,
                mutex_owner=self._mutex_owner,
                num_producers=self.num_producers,
                num_consumers=self.num_consumers,
                workers={
                    k: WorkerStatus(
                        worker_id=v.worker_id,
                        role=v.role,
                        state=v.state,
                        reason=v.reason,
                        delay=v.delay,
                        last_action=v.last_action,
                    )
                    for k, v in self._workers.items()
                },
                logs=list(self._logs),
                last_event=dict(self._last_event) if self._last_event else None,
            )
        self._on_update(snap)

    def _producer_loop(self, wid: str) -> None:
        while not self._stop_event.is_set():
            if not self._acquire_step_permission():
                break

            # 1) Wait on `empty` semaphore to prevent Buffer Overflow
            self._set_worker_state(
                wid,
                ThreadState.BLOCKED,
                "ينتظر wait(empty): المخزن ممتلئ (منع Overflow)",
                "wait(empty)",
            )
            self.empty.acquire()
            if self._stop_event.is_set():
                self.empty.release()
                break

            # 2) Enter Critical Section via `mutex` to prevent Race Condition
            self._set_worker_state(
                wid,
                ThreadState.BLOCKED,
                "ينتظر wait(mutex): خيط آخر داخل القسم الحرج",
                "wait(mutex)",
            )
            with self.mutex:
                with self._state_lock:
                    self._empty_value = max(0, self._empty_value - 1)
                    self._mutex_owner = wid
                self._set_worker_state(
                    wid,
                    ThreadState.RUNNING,
                    "داخل القسم الحرج: إضافة عنصر إلى المخزن المحدود",
                    "Produce -> Buffer",
                )
                time.sleep(min(0.45, self._get_worker_delay(wid) * 0.35))
                with self._state_lock:
                    self._item_counter += 1
                    item = f"{wid}#{self._item_counter}"
                    self.buffer.append(item)
                    self._full_value = min(self.capacity, len(self.buffer))
                    self._empty_value = max(0, self.capacity - len(self.buffer))
                self._record_log(
                    f"{wid} أضاف {item} داخل القسم الحرج ({len(self.buffer)}/{self.capacity})",
                    {"type": "PRODUCE", "worker": wid, "item": item, "index": len(self.buffer) - 1},
                )
                self._emit_snapshot()
                time.sleep(max(0.2, self._get_worker_delay(wid) * 0.65))
                with self._state_lock:
                    self._mutex_owner = None

            # 3) Signal `full` semaphore that a new item is ready
            self.full.release()
            self._set_worker_state(
                wid,
                ThreadState.RUNNING,
                "نفّذ signal(full): عنصر جديد جاهز للاستهلاك",
                "signal(full)",
            )

    def _consumer_loop(self, wid: str) -> None:
        while not self._stop_event.is_set():
            if not self._acquire_step_permission():
                break

            # 1) Wait on `full` semaphore to prevent Buffer Underflow
            self._set_worker_state(
                wid,
                ThreadState.BLOCKED,
                "ينتظر wait(full): المخزن فارغ (منع Underflow)",
                "wait(full)",
            )
            self.full.acquire()
            if self._stop_event.is_set():
                self.full.release()
                break

            # 2) Enter Critical Section via `mutex` to consume item safely
            self._set_worker_state(
                wid,
                ThreadState.BLOCKED,
                "ينتظر wait(mutex): بانتظار دخول القسم الحرج بأمان",
                "wait(mutex)",
            )
            with self.mutex:
                with self._state_lock:
                    self._full_value = max(0, self._full_value - 1)
                    self._mutex_owner = wid
                self._set_worker_state(
                    wid,
                    ThreadState.RUNNING,
                    "داخل القسم الحرج: سحب عنصر من المخزن المحدود",
                    "Consume <- Buffer",
                )
                time.sleep(min(0.45, self._get_worker_delay(wid) * 0.35))
                with self._state_lock:
                    item = self.buffer.pop(0) if self.buffer else None
                    self._full_value = len(self.buffer)
                    self._empty_value = max(0, self.capacity - len(self.buffer))
                if item is not None:
                    self._record_log(
                        f"{wid} سحب {item} من القسم الحرج ({len(self.buffer)}/{self.capacity})",
                        {"type": "CONSUME", "worker": wid, "item": item},
                    )
                self._emit_snapshot()
                time.sleep(max(0.2, self._get_worker_delay(wid) * 0.65))
                with self._state_lock:
                    self._mutex_owner = None

            # 3) Signal `empty` semaphore that a slot is now free
            self.empty.release()
            self._set_worker_state(
                wid,
                ThreadState.RUNNING,
                "نفّذ signal(empty): أُعيدت خانة فارغة إلى المخزن",
                "signal(empty)",
            )
