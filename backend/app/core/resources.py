import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager
import threading
import weakref

from fastapi import HTTPException, UploadFile, status

from app.core.config import settings

_LOCK = threading.Lock()
_USER_INFLIGHT: dict[str, int] = defaultdict(int)
_LOOP_SEMAPHORES: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, tuple[int, asyncio.Semaphore]] = (
    weakref.WeakKeyDictionary()
)

CHUNK_SIZE = 64 * 1024


def _get_loop_semaphore() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    cap = max(1, settings.heavy_task_concurrency)
    with _LOCK:
        entry = _LOOP_SEMAPHORES.get(loop)
        if entry is None or entry[0] != cap:
            sem = asyncio.Semaphore(cap)
            _LOOP_SEMAPHORES[loop] = (cap, sem)
            return sem
        return entry[1]


def reset_resource_locks() -> None:
    """Test helper to clear in-flight counters and loop semaphores."""
    with _LOCK:
        _USER_INFLIGHT.clear()
        _LOOP_SEMAPHORES.clear()


def get_inflight_count(user_id: str | None = None) -> int:
    with _LOCK:
        if user_id is not None:
            return _USER_INFLIGHT.get(user_id, 0)
        return sum(_USER_INFLIGHT.values())


@asynccontextmanager
async def acquire_heavy_slot(user_id: str, label: str = "operation"):
    """Bound global and per-user concurrent heavy work (Chromium, PDF, ZIP, exports)."""
    per_user_cap = max(1, settings.heavy_task_per_user)
    with _LOCK:
        if _USER_INFLIGHT[user_id] >= per_user_cap:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Another {label} is already in progress for your workspace. Please wait.",
                headers={"Retry-After": "5"},
            )
        _USER_INFLIGHT[user_id] += 1

    sem = _get_loop_semaphore()
    acquired = False
    try:
        try:
            await asyncio.wait_for(
                sem.acquire(),
                timeout=max(0.05, settings.heavy_task_wait_seconds),
            )
            acquired = True
        except TimeoutError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The service is busy processing another document or capture. Please try again shortly.",
                headers={"Retry-After": "5"},
            ) from exc
        yield
    finally:
        if acquired:
            sem.release()
        with _LOCK:
            if _USER_INFLIGHT[user_id] > 0:
                _USER_INFLIGHT[user_id] -= 1
            if _USER_INFLIGHT[user_id] == 0:
                _USER_INFLIGHT.pop(user_id, None)


async def run_heavy_sync(user_id: str, label: str, func, *args, timeout: float | None = None):
    """Execute a blocking function off-loop while holding the heavy slot until the worker finishes (NEW-13)."""
    import anyio

    async with acquire_heavy_slot(user_id, label):
        done_ev = asyncio.Event()
        box: dict[str, object] = {}

        async def _worker():
            try:
                box["result"] = await anyio.to_thread.run_sync(func, *args)
            except BaseException as exc:
                box["exc"] = exc
            finally:
                done_ev.set()

        _ = asyncio.create_task(_worker())
        try:
            await asyncio.wait_for(asyncio.shield(done_ev.wait()), timeout=timeout)
        except TimeoutError:
            # Wait for the worker thread to finish before releasing the heavy slot
            await done_ev.wait()
            raise
        if "exc" in box:
            raise box["exc"]  # type: ignore[misc]
        return box.get("result")


async def read_upload_bounded(
    upload: UploadFile,
    max_bytes: int,
    label: str = "file",
) -> bytes:
    """Stream an UploadFile in bounded chunks and reject oversized payloads before full allocation."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            max_mb = max(1, max_bytes // (1024 * 1024))
            raise HTTPException(
                status_code=413,
                detail=f"Uploaded {label} exceeds the maximum size of {max_mb} MB ({max_bytes} bytes).",
            )
        chunks.append(chunk)
    return b"".join(chunks)
