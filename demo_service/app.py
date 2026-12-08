"""Demo 'orders' microservice that we break on purpose.

Run: uvicorn demo_service.app:app --port 8080
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import os
import random
import uuid
from collections.abc import AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from demo_service.faults import FAULTS, RED_HERRINGS, RequestFailed, ServiceState, _sleep
from demo_service.telemetry import Metrics, emit, monotonic_ms

FLUSH_INTERVAL_S = 1.0
# On Lambda: one snapshot per request (instances freeze between requests, so a background loop can't run) and
# fault state shared through DynamoDB (each concurrent instance has its own memory). See demo_service/lambda_handler.
PER_REQUEST_METRICS = os.environ.get("DEMO_PER_REQUEST_METRICS") == "1"
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")  # required on /admin/* when set (public Lambda Function URL)
state = ServiceState()
metrics = Metrics()
store = None  # optional shared-state store with load() -> ServiceState and save(ServiceState)


def _gauges() -> dict[str, float]:
    return {
        "memory_rss_mb": round(180 + state.leaked_mb + random.uniform(-3, 3), 1),
        "disk_used_pct": state.disk_used_pct,
        "db_pool_in_use": min(state.pool_size, state.pool_stuck + state.in_flight_db),
    }


async def _flush_loop() -> None:
    while True:
        await asyncio.sleep(FLUSH_INTERVAL_S)
        metrics.flush(_gauges(), FLUSH_INTERVAL_S)


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    emit("INFO", "orders.lifecycle", f"orders service starting version={state.version}")
    task = asyncio.create_task(_flush_loop())
    yield
    task.cancel()


app = FastAPI(title="orders", lifespan=lifespan)


@app.middleware("http")
async def _admin_auth_and_shared_state(request: Request, call_next):
    global state
    admin = request.url.path.startswith("/admin")
    if admin and ADMIN_TOKEN and not hmac.compare_digest(request.headers.get("x-admin-token", ""), ADMIN_TOKEN):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    if store is None:
        return await call_next(request)
    state = store.load()
    response = await call_next(request)
    # shortcut: last write wins, so a request saving leak growth can undo a concurrent admin call. Fine for a
    # demo (the copilot's fixes run after the load stops); use conditional writes if load and admin overlap.
    if (admin and request.method != "GET") or state.leaking:
        store.save(state)
    return response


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
    if PER_REQUEST_METRICS:
        metrics.flush(_gauges(), FLUSH_INTERVAL_S)  # rps=1 per request; CloudWatch sums it per period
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
