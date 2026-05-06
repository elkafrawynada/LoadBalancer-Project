from contextlib import asynccontextmanager
import asyncio
import math
import os
import time
import uuid

from fastapi import FastAPI, HTTPException, Query

WORKER_ID: str = os.getenv("WORKER_ID", "unknown")
WORKER_CONCURRENCY: int = int(os.getenv("WORKER_CONCURRENCY", "1"))

_semaphore: asyncio.Semaphore
_in_queue: int = 0
_in_queue_lock: asyncio.Lock

@asynccontextmanager
async def lifespan(app: FastAPI):
    global _semaphore, _in_queue_lock
    _semaphore = asyncio.Semaphore(WORKER_CONCURRENCY)
    _in_queue_lock = asyncio.Lock()
    yield

app = FastAPI(title=f"Worker {WORKER_ID}", lifespan=lifespan)

def _heavy(n: int) -> float:
    total = 0.0
    limit = n * 1_000_000
    for i in range(1, limit + 1):
        total += math.sqrt(i * abs(math.sin(i))) / math.log(i + 1)
    return total

@app.get("/health")
async def health():
    async with _in_queue_lock:
        current_depth = _in_queue
    return {
        "worker": f"worker-{WORKER_ID}",
        "status": "ok",
        "queue_depth": current_depth,
        "concurrency": WORKER_CONCURRENCY,
    }

@app.get("/cal")
async def calculate(
    n: int = Query(..., ge=1, le=10, description="Workload size"),
    request_id: str = Query(default_factory=lambda: uuid.uuid4().hex),
):
    global _in_queue

    
    async with _in_queue_lock:
        _in_queue += 1

    queue_enter = time.perf_counter()

    try:
        async with _semaphore:
            queue_wait_ms = (time.perf_counter() - queue_enter) * 1000.0

            compute_start = time.perf_counter()
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(None, _heavy, n)
            compute_ms = (time.perf_counter() - compute_start) * 1000.0

    finally:
        async with _in_queue_lock:
            _in_queue -= 1

    total_worker_ms = (time.perf_counter() - queue_enter) * 1000.0

    return {
        "worker": f"worker-{WORKER_ID}",
        "n": n,
        "result": result,
        "request_id": request_id,
        "queue_wait_ms": round(queue_wait_ms, 3),
        "compute_ms": round(compute_ms, 3),
        "total_worker_ms": round(total_worker_ms, 3),
    }

@app.get("/clear-queue")
async def clear_queue():
    
    global _in_queue
    async with _in_queue_lock:
        old = _in_queue
        _in_queue = 0
    return {"worker": WORKER_ID, "cleared": old}
