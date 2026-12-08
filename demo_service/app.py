"""Demo 'orders' microservice that we break on purpose.

Run: uvicorn demo_service.app:app --port 8080
"""

from __future__ import annotations

import asyncio
import contextlib
import random
import uuid
from collections.abc import AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from demo_service.faults import FAULTS, RED_HERRINGS, RequestFailed, ServiceState, _sleep
from demo_service.telemetry import Metrics, emit, monotonic_ms

FLUSH_INTERVAL_S = 1.0
state = ServiceState()
metrics = Metrics()


async def _flush_loop() -> None:
    while True:
        await asyncio.sleep(FLUSH_INTERVAL_S)
        metrics.flush(
            {
                "memory_rss_mb": round(180 + state.leaked_mb + random.uniform(-3, 3), 1),
                "disk_used_pct": state.disk_used_pct,
                "db_pool_in_use": min(state.pool_size, state.pool_stuck + state.in_flight_db),
            },
            FLUSH_INTERVAL_S,
        )


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    emit("INFO", "orders.lifecycle", f"orders service starting version={state.version}")
    task = asyncio.create_task(_flush_loop())
    yield
    task.cancel()


app = FastAPI(title="orders", lifespan=lifespan)


async def _handle(method: str, path: str, work) -> JSONResponse:
    start = monotonic_ms()
    try:
        body = await work()
        status = 200
    except RequestFailed as e:
        emit("ERROR", "orders.api", str(e), method=method, path=path, status=e.status)
        body, status = {"error": "internal error"}, e.status
    except HTTPException as e:
        body, status = {"error": e.detail}, e.status_code
    latency = monotonic_ms() - start
    metrics.record_request(latency, status >= 500)
    if random.random() < 0.01:
        emit("WARNING", "py.warnings", "DeprecationWarning: datetime.datetime.utcnow() is deprecated")
    emit("INFO", "uvicorn.access", f"{method} {path} {status} {latency:.0f}ms", status=status)
    return JSONResponse(body, status_code=status)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok" if not state.active_faults() else "degraded", "version": state.version}


@app.post("/orders")
async def create_order() -> JSONResponse:
    order_id = f"ord_{uuid.uuid4().hex[:10]}"

    async def work() -> dict:
        await _sleep(state.leak_tick() / 1000)
        state.check_config()
        await state.use_cache(f"customer:{random.randint(1, 500)}", metrics)
        await state.query_db(0 if state.cache_ok else random.uniform(80, 150))
        await state.call_payments(metrics)
        state.write_receipt(order_id)
        return {"order_id": order_id, "status": "created"}

    return await _handle("POST", "/orders", work)


@app.get("/orders/{order_id}")
async def get_order(order_id: str) -> JSONResponse:
    async def work() -> dict:
        await _sleep(state.leak_tick() / 1000)
        if not await state.use_cache(f"order:{order_id}", metrics):
            await state.query_db(0 if state.cache_ok else random.uniform(80, 150))
        if random.random() < 0.05:
            emit("INFO", "orders.api", f"order not found order_id={order_id}")
            raise HTTPException(404, "not found")
        return {"order_id": order_id, "status": "shipped"}

    return await _handle("GET", f"/orders/{order_id}", work)


# ---------------- admin: chaos (used by the scenario runner only) ----------------


@app.post("/admin/faults/{name}")
async def inject_fault(name: str) -> dict:
    if name not in FAULTS + RED_HERRINGS:
        raise HTTPException(404, f"unknown fault {name}")
    state.inject(name)
    return {"injected": name}


@app.get("/admin/faults")
async def list_faults() -> dict:
    return {"active": state.active_faults(), "version": state.version}


@app.delete("/admin/faults")
async def reset() -> dict:
    global state
    state = ServiceState()
    return {"reset": True}


class DeployRequest(BaseModel):
    version: str


@app.post("/admin/deploy")
async def deploy(req: DeployRequest) -> dict:
    state.deploy(req.version)
    return {"version": state.version}


# ---------------- admin: remediation (targets of allowlisted actions) ----------------


class PoolRequest(BaseModel):
    size: int = Field(ge=10, le=50)


class BreakerRequest(BaseModel):
    dependency: str = "payments-api"


@app.post("/admin/restart")
async def restart() -> dict:
    state.restart()
    return {"restarted": True}


@app.post("/admin/rollback")
async def rollback() -> dict:
    state.rollback()
    return {"version": state.version}


@app.post("/admin/db/pool")
async def resize_pool(req: PoolRequest) -> dict:
    state.resize_pool(req.size)
    return {"pool_size": state.pool_size}


@app.post("/admin/circuit-breaker")
async def circuit_breaker(req: BreakerRequest) -> dict:
    if req.dependency != "payments-api":
        raise HTTPException(404, f"unknown dependency {req.dependency}")
    state.enable_circuit_breaker()
    return {"circuit_breaker": True}


@app.post("/admin/disk/cleanup")
async def disk_cleanup() -> dict:
    state.cleanup_disk()
    return {"disk_used_pct": state.disk_used_pct}


@app.post("/admin/cache/failover")
async def cache_failover() -> dict:
    state.failover_cache()
    return {"cache_ok": True}
