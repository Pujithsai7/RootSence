"""In-process fault simulation for the orders service.

Each fault changes behaviour and produces the log lines a real system would: library exception text,
never the name of the fault. Remediation endpoints change state so that a correct fix really clears it.
"""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass

from demo_service.telemetry import emit

FAULTS = [
    "db_pool_exhaustion",
    "slow_dependency",
    "memory_leak",
    "bad_config_deploy",
    "disk_full",
    "cache_outage",
]
RED_HERRINGS = ["deploy", "disk_warning"]
TIME_SCALE = 1.0  # tests set 0 so simulated latency costs no wall-clock time


async def _sleep(seconds: float) -> None:
    await asyncio.sleep(seconds * TIME_SCALE)


class RequestFailed(Exception):
    """Raised inside a handler; becomes a 500/504 response."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class ServiceState:
    version: str = "2.7.3"
    previous_version: str = "2.7.2"
    config_ok: bool = True
    pool_size: int = 10
    pool_stuck: int = 0  # connections held by stuck transactions
    in_flight_db: int = 0
    dependency_slow: bool = False
    circuit_breaker: bool = False
    leaking: bool = False
    leaked_mb: float = 0.0
    disk_used_pct: float = 62.0
    cache_ok: bool = True

    # ----- fault injection (chaos only; never reachable from the copilot's action registry) -----
    def inject(self, name: str) -> None:
        if name == "db_pool_exhaustion":
            self.pool_stuck = self.pool_size
        elif name == "slow_dependency":
            self.dependency_slow = True
        elif name == "memory_leak":
            self.leaking = True
        elif name == "bad_config_deploy":
            self.deploy("2.8.0", broken_config=True)
        elif name == "disk_full":
            self.disk_used_pct = 100.0
        elif name == "cache_outage":
            self.cache_ok = False
        elif name == "disk_warning":
            self.disk_used_pct = 83.0
        else:
            raise KeyError(name)

    def deploy(self, version: str, broken_config: bool = False) -> None:
        emit("INFO", "deploy", f"deploy started version={version} previous={self.version} strategy=rolling")
        self.previous_version, self.version = self.version, version
        self.config_ok = not broken_config
        if broken_config:
            emit(
                "ERROR",
                "config",
                "pydantic_core._pydantic_core.ValidationError: 1 validation error for Settings\n"
                "PAYMENTS_TIMEOUT_S\n  Input should be a valid number, unable to parse string as a number "
                "[type=float_parsing, input_value='30s', input_type=str]",
            )
        emit("INFO", "deploy", f"deploy finished version={version} commit={random.getrandbits(28):07x}")

    def active_faults(self) -> list[str]:
        """Ground truth of what is still broken (for the scenario runner and tests, not for agents)."""
        active = []
        if self.pool_size - self.pool_stuck <= 0:
            active.append("db_pool_exhaustion")
        if self.dependency_slow and not self.circuit_breaker:
            active.append("slow_dependency")
        if self.leaking or self.leaked_mb >= 100:
            active.append("memory_leak")
        if not self.config_ok:
            active.append("bad_config_deploy")
        if self.disk_used_pct >= 99:
            active.append("disk_full")
        if not self.cache_ok:
            active.append("cache_outage")
        return active

    # ----- remediation endpoints (these are what allowlisted actions call) -----
    def restart(self) -> None:
        emit("INFO", "orders.lifecycle", f"worker restarting pid={random.randint(1000, 9999)}")
        self.pool_stuck, self.in_flight_db = 0, 0
        self.leaking, self.leaked_mb = False, 0.0
        emit("INFO", "orders.lifecycle", "worker started, accepting connections")

    def rollback(self) -> None:
        self.deploy(self.previous_version)

    def resize_pool(self, size: int) -> None:
        self.pool_size = size
        emit("INFO", "config", f"db pool resized pool_size={size} max_overflow=5")

    def enable_circuit_breaker(self) -> None:
        self.circuit_breaker = True
        emit("INFO", "orders.payments", "circuit breaker enabled for payments-api (fallback=queue)")

    def cleanup_disk(self) -> None:
        self.disk_used_pct = 58.0
        emit("INFO", "orders.maintenance", "removed rotated logs and tmp files, freed 9.6GiB")

    def failover_cache(self) -> None:
        self.cache_ok = True
        emit("INFO", "redis", "switched to replica redis-orders-replica.internal:6379")

    # ----- request-path behaviour -----
    async def use_cache(self, key: str, metrics) -> bool:
        if not self.cache_ok:
            emit(
                "ERROR",
                "redis.connection",
                "redis.exceptions.ConnectionError: Error 111 connecting to redis-orders.internal:6379. "
                "Connection refused.",
            )
            emit("WARNING", "orders.cache", f"cache unavailable, falling back to database for key={key}")
            metrics.record_cache(False)
            return False
        hit = random.random() < 0.85
        metrics.record_cache(hit)
        if not hit and random.random() < 0.1:
            emit("INFO", "orders.cache", f"cache miss key={key}")
        return hit

    async def query_db(self, extra_ms: float = 0.0) -> None:
        if self.pool_size - self.pool_stuck - self.in_flight_db <= 0:
            await _sleep(0.8)  # waiting for a connection (scaled down from a 30 s pool timeout)
            raise RequestFailed(
                500,
                f"sqlalchemy.exc.TimeoutError: QueuePool limit of size {self.pool_size} overflow 5 reached, "
                "connection timed out, timeout 30.00 (Background on this error at: https://sqlalche.me/e/20/3o7r)",
            )
        self.in_flight_db += 1
        try:
            ms = random.uniform(5, 25) + extra_ms
            if random.random() < 0.02:
                ms += random.uniform(180, 260)
                emit(
                    "WARNING",
                    "orders.db",
                    f"slow query {ms:.0f}ms: SELECT * FROM orders WHERE customer_id = $1",
                )
            await _sleep(ms / 1000)
        finally:
            self.in_flight_db -= 1

    async def call_payments(self, metrics) -> None:
        if self.dependency_slow and self.circuit_breaker:
            emit("WARNING", "orders.payments", "payments-api circuit open, charge queued for async capture")
            metrics.record_dependency(1.0)
            return
        ms = random.uniform(1200, 2600) if self.dependency_slow else random.uniform(30, 70)
        metrics.record_dependency(ms)
        if ms > 2000:
            await _sleep(2.0)
            raise RequestFailed(
                504, "httpx.ReadTimeout: timed out (POST https://payments-api.internal:8443/v1/charges)"
            )
        if ms > 1000:
            emit("WARNING", "orders.payments", f"payments-api POST /v1/charges took {ms:.0f}ms")
        await _sleep(ms / 1000)

    def check_config(self) -> None:
        if not self.config_ok and random.random() < 0.7:
            raise RequestFailed(
                500,
                "KeyError: 'TAX_SERVICE_URL' (orders/pricing.py:41 in compute_tax, settings.integrations)",
            )

    def write_receipt(self, order_id: str) -> None:
        if self.disk_used_pct >= 99:
            raise RequestFailed(
                500,
                f"OSError: [Errno 28] No space left on device: '/var/lib/orders/receipts/{order_id}.json'",
            )
        if self.disk_used_pct >= 80 and random.random() < 0.05:
            emit("WARNING", "orders.maintenance", f"disk usage {self.disk_used_pct:.0f}% on /var/lib/orders")

    def leak_tick(self) -> float:
        """Returns extra latency from GC pressure; logs the warnings a leaking Python worker emits."""
        if self.leaking:
            self.leaked_mb += 0.6
        mb = 180 + self.leaked_mb
        if self.leaked_mb > 60 and random.random() < 0.08:
            emit("WARNING", "gunicorn.error", f"worker rss={mb:.0f}MB exceeds soft limit 256MB")
        if self.leaked_mb > 40 and random.random() < 0.05:
            emit("WARNING", "orders.gc", f"gc: generation 2 collection took {self.leaked_mb * 2:.0f}ms")
        if self.leaked_mb > 150 and random.random() < 0.15:
            raise RequestFailed(500, "MemoryError (orders/serializers.py:88 in render_order)")
        return self.leaked_mb * 3
