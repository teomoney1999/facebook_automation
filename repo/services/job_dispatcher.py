"""
Job Dispatcher & Task Queue Engine for Facebook Automation Bot.

Provides thread-safe multi-task orchestration, non-blocking execution,
independent job cancellation, and real-time progress callbacks for the Task Manager UI.
"""

from dataclasses import dataclass, field
from enum import Enum
import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional


class JobStatus(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


@dataclass
class JobItem:
    """Represents a discrete bot execution task in the dispatcher."""

    job_id: str
    name: str
    job_type: str  # "POST_GROUPS", "JOIN_GROUPS", "SCAN_META", "CHECK_DOM"
    account_id: str = "default"
    account_name: str = ""
    status: JobStatus = JobStatus.QUEUED
    progress: float = 0.0  # 0.0 to 100.0%
    current_step: int = 0
    total_steps: int = 1
    details: str = "Đang trong hàng đợi..."
    created_at: float = field(default_factory=time.time)
    stop_event: threading.Event = field(default_factory=threading.Event)
    pause_event: threading.Event = field(default_factory=threading.Event)
    error_message: Optional[str] = None
    target_fn: Optional[Callable[..., Any]] = None
    kwargs: Dict[str, Any] = field(default_factory=dict)
    duration_str: str = "—"

    def update_progress(self, current: int, total: int, details: Optional[str] = None):
        """Updates progress metrics thread-safely."""
        self.current_step = current
        self.total_steps = max(total, 1)
        self.progress = min(100.0, max(0.0, (current / self.total_steps) * 100.0))
        if details:
            self.details = details

    def pause(self):
        """Requests cooperative pause for this job."""
        self.pause_event.set()
        if self.status == JobStatus.RUNNING:
            self.status = JobStatus.PAUSED
            self.details = "Đang tạm dừng..."

    def resume(self):
        """Resumes a paused job."""
        self.pause_event.clear()
        if self.status == JobStatus.PAUSED:
            self.status = JobStatus.RUNNING
            self.details = "Đang tiếp tục thực thi..."

    def cancel(self):
        """Signals independent cancellation for this job."""
        self.stop_event.set()
        self.pause_event.clear()
        if self.status == JobStatus.QUEUED:
            self.status = JobStatus.CANCELLED
            self.details = "Đã hủy khi đang trong hàng đợi."


class JobDispatcher:
    """
    Central Coordinator managing per-account execution lanes, parallel cross-account workers,
    independent job pause/cancellation, and UI Task Manager observability.
    """

    def __init__(self, logger: Optional[logging.Logger] = None):
        self._jobs: Dict[str, JobItem] = {}
        self._lanes: Dict[str, List[str]] = {}
        self._lane_threads: Dict[str, threading.Thread] = {}
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._listeners: List[Callable[[JobItem], Any]] = []
        self._logger = logger or logging.getLogger("JobDispatcher")
        self._counter = 0

    @property
    def is_running(self) -> bool:
        """Returns True if any account worker lane thread is active."""
        with self._lock:
            return any(t.is_alive() for t in self._lane_threads.values())

    def is_account_running(self, account_id: str) -> bool:
        """Returns True if a given account has an active lane or pending/running/paused job."""
        with self._lock:
            t = self._lane_threads.get(account_id)
            if t is not None and t.is_alive():
                return True
            return any(
                j.account_id == account_id and j.status in (JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.PAUSED)
                for j in self._jobs.values()
            )

    def active_account_ids(self) -> List[str]:
        """Returns sorted list of account_ids currently executing or queued."""
        with self._lock:
            active = {
                j.account_id
                for j in self._jobs.values()
                if j.status in (JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.PAUSED)
            }
            for acc_id, th in self._lane_threads.items():
                if th.is_alive():
                    active.add(acc_id)
            return sorted(active)

    def submit_job(
        self,
        name: str,
        job_type: str,
        target_fn: Callable[..., Any],
        total_steps: int = 1,
        details: str = "Sẵn sàng chạy...",
        account_id: str = "default",
        account_name: str = "",
        **kwargs: Any,
    ) -> JobItem:
        """
        Enqueues a new job in the target account's lane and ensures that account's
        worker thread is running. Jobs for different accounts run concurrently; jobs for
        the same account run sequentially to protect that account's Chrome SingletonLock.
        """
        clean_acc_id = (account_id or "default").strip() or "default"
        with self._lock:
            self._counter += 1
            job_id = f"JOB-{self._counter:03d}"
            job = JobItem(
                job_id=job_id,
                name=name,
                job_type=job_type,
                account_id=clean_acc_id,
                account_name=account_name or clean_acc_id,
                status=JobStatus.QUEUED,
                progress=0.0,
                current_step=0,
                total_steps=max(total_steps, 1),
                details=details,
                target_fn=target_fn,
                kwargs=kwargs,
            )
            self._jobs[job_id] = job
            self._lanes.setdefault(clean_acc_id, []).append(job_id)
            self._logger.info(
                "📋 Đã nạp tác vụ mới vào hàng đợi [%s]: %s [%s] (%s)",
                clean_acc_id,
                job_id,
                job_type,
                name,
            )

            self._stop_event.clear()
            lane_thread = self._lane_threads.get(clean_acc_id)
            if lane_thread is None or not lane_thread.is_alive():
                lane_thread = threading.Thread(
                    target=self._worker_loop,
                    args=(clean_acc_id,),
                    name=f"JobLane-{clean_acc_id}",
                    daemon=True,
                )
                self._lane_threads[clean_acc_id] = lane_thread
                lane_thread.start()

        self._notify_listeners(job)
        return job

    def pause_job(self, job_id: str) -> bool:
        """Pauses a specific job cooperatively."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job.status not in (JobStatus.RUNNING, JobStatus.QUEUED):
                return False
            job.pause()
            self._logger.info("⏸️ Đã tạm dừng tác vụ: %s (%s)", job_id, job.name)
        self._notify_listeners(job)
        return True

    def resume_job(self, job_id: str) -> bool:
        """Resumes a paused job."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return False
            job.resume()
            self._logger.info("▶️ Đã tiếp tục tác vụ: %s (%s)", job_id, job.name)
        self._notify_listeners(job)
        return True

    def pause_account(self, account_id: str) -> bool:
        """Pauses all active jobs belonging to account_id."""
        changed: List[JobItem] = []
        with self._lock:
            for job in self._jobs.values():
                if job.account_id == account_id and job.status in (JobStatus.RUNNING, JobStatus.QUEUED):
                    job.pause()
                    changed.append(job)
        for job in changed:
            self._notify_listeners(job)
        return bool(changed)

    def resume_account(self, account_id: str) -> bool:
        """Resumes all paused jobs belonging to account_id."""
        changed: List[JobItem] = []
        with self._lock:
            for job in self._jobs.values():
                if job.account_id == account_id and job.status == JobStatus.PAUSED:
                    job.resume()
                    changed.append(job)
        for job in changed:
            self._notify_listeners(job)
        return bool(changed)

    def cancel_account(self, account_id: str) -> bool:
        """Cancels all active/queued jobs belonging to account_id without affecting other accounts."""
        changed: List[JobItem] = []
        with self._lock:
            for job in self._jobs.values():
                if job.account_id == account_id and job.status in (JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.PAUSED):
                    job.cancel()
                    changed.append(job)
            if changed:
                self._logger.warning("🛑 Đã gửi tín hiệu dừng cho tài khoản: %s", account_id)
        for job in changed:
            self._notify_listeners(job)
        return bool(changed)

    def cancel_job(self, job_id: str) -> bool:
        """Cancels a specific job by ID without affecting others."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return False
            job.cancel()
            self._logger.warning("🛑 Đã gửi tín hiệu hủy tác vụ: %s (%s)", job_id, job.name)
        self._notify_listeners(job)
        return True

    def cancel_all(self):
        """Cancels all active, paused, and queued jobs across all accounts."""
        with self._lock:
            for job in self._jobs.values():
                if job.status in (JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.PAUSED):
                    job.cancel()
            self._logger.warning("🛑 Đã gửi tín hiệu hủy TẤT CẢ các tác vụ trong Task Manager.")

    def clear_completed(self):
        """Removes completed, cancelled, or failed jobs from history."""
        with self._lock:
            active_ids = {
                jid for jid, job in self._jobs.items()
                if job.status in (JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.PAUSED)
            }
            self._jobs = {jid: j for jid, j in self._jobs.items() if jid in active_ids}
            for acc_id in list(self._lanes.keys()):
                self._lanes[acc_id] = [jid for jid in self._lanes[acc_id] if jid in active_ids]
                if not self._lanes[acc_id]:
                    del self._lanes[acc_id]

    def get_jobs(self, account_id: Optional[str] = None) -> List[JobItem]:
        """Returns a snapshot copy of all known jobs (optionally filtered by account_id)."""
        with self._lock:
            if account_id is None:
                return list(self._jobs.values())
            return [j for j in self._jobs.values() if j.account_id == account_id]

    def get_job(self, job_id: str) -> Optional[JobItem]:
        """Retrieves a specific job by ID."""
        with self._lock:
            return self._jobs.get(job_id)

    def add_listener(self, listener: Callable[[JobItem], Any]):
        """Registers a callback to receive job state changes."""
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove_listener(self, listener: Callable[[JobItem], Any]):
        """Unregisters a callback."""
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    def _notify_listeners(self, job: JobItem):
        """Invokes registered callbacks thread-safely."""
        with self._lock:
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(job)
            except Exception as e:
                self._logger.debug("Lỗi callback listener trong JobDispatcher: %s", e)

    def _worker_loop(self, account_id: str = "default"):
        """
        Per-account execution loop.
        Runs sequentially within a single account lane to prevent Chrome SingletonLock collisions,
        while allowing different accounts to run concurrently in separate threads.
        """
        self._logger.info("⚡ Luồng điều phối cho tài khoản [%s] đã khởi động.", account_id)
        while not self._stop_event.is_set():
            next_job_id: Optional[str] = None
            with self._lock:
                lane_queue = self._lanes.get(account_id, [])
                if lane_queue:
                    next_job_id = lane_queue.pop(0)

            if not next_job_id:
                break

            with self._lock:
                job = self._jobs.get(next_job_id)

            if not job or job.stop_event.is_set():
                if job:
                    job.status = JobStatus.CANCELLED
                    self._notify_listeners(job)
                continue

            # Start execution
            job.status = JobStatus.RUNNING
            job.details = "Đang bắt đầu thực thi..."
            self._logger.info("🚀 [%s] Bắt đầu thực thi tác vụ: %s (%s)", account_id, job.job_id, job.name)
            self._notify_listeners(job)

            start_t = time.time()
            try:
                if job.target_fn:
                    job.target_fn(job, **job.kwargs)

                if job.stop_event.is_set():
                    job.status = JobStatus.CANCELLED
                    job.details = "Đã dừng theo yêu cầu."
                    self._logger.warning("🛑 [%s] Tác vụ %s đã dừng (Cancelled).", account_id, job.job_id)
                else:
                    job.status = JobStatus.COMPLETED
                    job.progress = 100.0
                    job.details = "Hoàn thành xuất sắc."
                    self._logger.info("🎉 [%s] Tác vụ %s đã hoàn thành 100%%.", account_id, job.job_id)
            except Exception as err:
                job.status = JobStatus.FAILED
                job.error_message = str(err)
                job.details = f"Lỗi: {err}"
                self._logger.error("❌ [%s] Tác vụ %s thất bại: %s", account_id, job.job_id, err, exc_info=True)
            finally:
                duration = max(0.0, time.time() - start_t)
                job.duration_str = f"{int(duration // 60)}p {int(duration % 60)}s" if duration >= 60 else f"{int(duration)}s"
                self._notify_listeners(job)

        self._logger.info("🏁 Luồng điều phối cho tài khoản [%s] đã kết thúc.", account_id)
