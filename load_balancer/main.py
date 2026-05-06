

import csv
import os
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Query, Request

import algorithms as algo_mod

WORKERS: list[str] = [
    "http://worker-1:8000",
    "http://worker-2:8000",
    "http://worker-3:8000",
]
WORKER_COUNT = len(WORKERS)
REQUEST_TIMEOUT_S = float(os.getenv("REQUEST_TIMEOUT_MS", "30000")) / 1000.0

RESULTS_DIR = Path("/results")
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

_algos: dict[str, algo_mod.BaseAlgorithm] = {}

def _build_algos() -> None:
    
    global _algos
    _algos = {
        "round_robin": algo_mod.build("round_robin", WORKER_COUNT),
        "random": algo_mod.build("random", WORKER_COUNT),
        "least_connections": algo_mod.build("least_connections", WORKER_COUNT),
        "hash": algo_mod.build("hash", WORKER_COUNT),
    }

CSV_HEADERS = [
    "timestamp",
    "algorithm",
    "worker",
    "n",
    "queue_wait_ms",
    "compute_ms",
    "total_worker_ms",
    "upstream_ms",
    "total_ms",
    "status_code",
    "success",
]

_csv_files: dict[str, bool] = {}

def _log_metric(row: dict) -> None:
    
    algo = row["algorithm"]
    filename = RESULTS_DIR / f"results_{algo.replace('-', '_')}.csv"
    write_header = not _csv_files.get(algo, False)

    with open(filename, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_HEADERS)
        if write_header:
            writer.writeheader()
            _csv_files[algo] = True
        writer.writerow(row)

_client: httpx.AsyncClient | None = None
_health_client: httpx.AsyncClient | None = None  

@asynccontextmanager
async def lifespan(app: FastAPI):
    global _client, _health_client
    _client = httpx.AsyncClient(timeout=httpx.Timeout(REQUEST_TIMEOUT_S))
    _health_client = httpx.AsyncClient(timeout=httpx.Timeout(5.0))

    
    _build_algos()

    
    _csv_files.clear()
    for algo_name in _algos:
        csv_path = RESULTS_DIR / f"results_{algo_name}.csv"
        if csv_path.exists() and csv_path.stat().st_size > 0:
            _csv_files[algo_name] = True

    yield

    if _client:
        await _client.aclose()
    if _health_client:
        await _health_client.aclose()

app = FastAPI(title="Load Balancer", lifespan=lifespan)

async def _forward(
    algorithm_name: str,
    worker_idx: int,
    n: int,
    request: Request,
) -> dict:
    
    worker_url = WORKERS[worker_idx]
    request_id = uuid.uuid4().hex

    start = time.perf_counter()
    status_code = 0
    success = False
    worker_data: dict = {}

    try:
        resp = await _client.get(
            f"{worker_url}/cal",
            params={"n": n, "request_id": request_id},
        )
        status_code = resp.status_code
        resp.raise_for_status()
        worker_data = resp.json()
        success = True
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code
        raise HTTPException(status_code=status_code, detail=str(exc))
    except httpx.RequestError as exc:
        status_code = 502
        raise HTTPException(status_code=502, detail=f"Worker unreachable: {exc}")
    finally:
        elapsed_ms = (time.perf_counter() - start) * 1000.0

        _log_metric(
            {
                "timestamp": time.time(),
                "algorithm": algorithm_name,
                "worker": f"worker-{worker_idx + 1}",
                "n": n,
                "queue_wait_ms": worker_data.get("queue_wait_ms", ""),
                "compute_ms": worker_data.get("compute_ms", ""),
                "total_worker_ms": worker_data.get("total_worker_ms", ""),
                "upstream_ms": round(elapsed_ms, 3),
                "total_ms": round(elapsed_ms, 3),
                "status_code": status_code,
                "success": success,
            }
        )

    return {
        "algorithm": algorithm_name,
        "worker": worker_data.get("worker", f"worker-{worker_idx + 1}"),
        "n": n,
        "result": worker_data.get("result"),
        "upstream_ms": round(elapsed_ms, 3),
        "total_ms": round(elapsed_ms, 3),
    }

@app.get("/cal/round-robin")
async def cal_round_robin(
    request: Request,
    n: int = Query(..., ge=1, le=10, description="Workload size"),
):
    algo = _algos["round_robin"]
    idx = algo.pick()
    try:
        return await _forward("round_robin", idx, n, request)
    finally:
        algo.release(idx)

@app.get("/cal/random")
async def cal_random(
    request: Request,
    n: int = Query(..., ge=1, le=10, description="Workload size"),
):
    algo = _algos["random"]
    idx = algo.pick()
    try:
        return await _forward("random", idx, n, request)
    finally:
        algo.release(idx)

@app.get("/cal/least-connections")
async def cal_least_connections(
    request: Request,
    n: int = Query(..., ge=1, le=10, description="Workload size"),
):
    algo = _algos["least_connections"]
    idx = algo.pick()
    try:
        return await _forward("least_connections", idx, n, request)
    finally:
        algo.release(idx)

@app.get("/cal/hash")
async def cal_hash(
    request: Request,
    n: int = Query(..., ge=1, le=10, description="Workload size"),
    key: str = Query(..., description="Hash key for deterministic routing"),
):
    algo = _algos["hash"]
    idx = algo.pick(key=key)
    try:
        return await _forward("hash", idx, n, request)
    finally:
        algo.release(idx)

@app.get("/health")
async def health():
    return {"service": "load-balancer", "status": "ok"}

@app.get("/algorithms")
async def list_algorithms():
    return {
        "algorithms": [
            {"name": "round-robin", "endpoint": "/cal/round-robin"},
            {"name": "random", "endpoint": "/cal/random"},
            {"name": "least-connections", "endpoint": "/cal/least-connections"},
            {"name": "hash", "endpoint": "/cal/hash"},
        ]
    }

@app.get("/metrics")
async def metrics():
    
    summary = {}
    for algo_name in _algos:
        csv_path = RESULTS_DIR / f"results_{algo_name}.csv"
        if csv_path.exists():
            with open(csv_path) as f:
                reader = csv.DictReader(f)
                rows = list(reader)
                total = len(rows)
                successes = sum(1 for r in rows if r["success"] == "True")
                avg_ms = (
                    sum(float(r["total_ms"]) for r in rows) / total
                    if total
                    else 0
                )
                summary[algo_name] = {
                    "total_requests": total,
                    "successes": successes,
                    "failures": total - successes,
                    "avg_total_ms": round(avg_ms, 3),
                }
        else:
            summary[algo_name] = {"total_requests": 0}
    return summary

@app.get("/reset")
async def reset():
    
    
    worker_results = []
    for url in WORKERS:
        try:
            resp = await _health_client.get(f"{url}/clear-queue")
            worker_results.append(resp.json())
        except Exception as exc:
            worker_results.append({"error": str(exc)})

    
    _build_algos()

    return {
        "status": "reset",
        "workers": worker_results,
    }

@app.get("/workers/status")
async def workers_status():
    
    total_depth = 0
    details = []
    for url in WORKERS:
        try:
            resp = await _health_client.get(f"{url}/health")
            data = resp.json()
            depth = data.get("queue_depth", 0)
            total_depth += depth
            details.append(data)
        except Exception as exc:
            details.append({"error": str(exc)})

    return {
        "total_queue_depth": total_depth,
        "all_idle": total_depth == 0,
        "workers": details,
    }
