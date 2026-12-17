# ======================================================================
# PYTHON OBSERVABILITY MODULE (Unified app_http_* Contract)
# Uses official `prometheus_client` if installed; otherwise falls back cleanly
# without crashing or emitting fake baseline series.
# Supports Flask and FastAPI / Starlette.
# ======================================================================
from __future__ import annotations

import os
import sys
import time

LATENCY_BUCKETS = [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]

try:
    from prometheus_client import (
        CONTENT_TYPE_LATEST,
        Counter,
        Gauge,
        Histogram,
        REGISTRY,
        generate_latest,
        make_asgi_app,
    )
    HAS_PROM_CLIENT = True
except ImportError:
    HAS_PROM_CLIENT = False
    CONTENT_TYPE_LATEST = "text/plain; version=0.0.4; charset=utf-8"

if HAS_PROM_CLIENT:
    APP_HTTP_REQUESTS = Counter(
        "app_http_requests_total",
        "Total HTTP requests processed by method, route template, and status code",
        ["method", "route", "status_code"],
    )
    APP_HTTP_ERRORS = Counter(
        "app_http_errors_total",
        "Total HTTP 5xx responses processed",
        ["method", "route", "status_code"],
    )
    APP_HTTP_DURATION = Histogram(
        "app_http_request_duration_seconds",
        "HTTP request duration in seconds",
        ["method", "route"],
        buckets=LATENCY_BUCKETS,
    )
    _FALLBACK_RSS_GAUGE = None
    if os.name == "nt":
        try:
            import psutil  # type: ignore
            _proc = psutil.Process(os.getpid())
            _FALLBACK_RSS_GAUGE = Gauge(
                "process_resident_memory_bytes",
                "Current process resident memory size in bytes (psutil)",
            )
            _FALLBACK_RSS_GAUGE.set_function(lambda: _proc.memory_info().rss)
        except Exception:
            _FALLBACK_RSS_GAUGE = None

    def record_http_request(method: str, route: str, status_code: int | str, duration_sec: float) -> None:
        status_str = str(status_code)
        APP_HTTP_REQUESTS.labels(method, route, status_str).inc()
        APP_HTTP_DURATION.labels(method, route).observe(max(0.0, float(duration_sec)))
        try:
            if int(status_code) >= 500:
                APP_HTTP_ERRORS.labels(method, route, status_str).inc()
        except (TypeError, ValueError):
            pass

    def _render_metrics() -> bytes:
        return generate_latest(REGISTRY)
else:
    _START_TIME = time.time()
    _REQ_COUNTS: dict[tuple[str, str, str], int] = {}
    _ERR_COUNTS: dict[tuple[str, str, str], int] = {}
    _DUR_SUM: dict[tuple[str, str], float] = {}
    _DUR_COUNT: dict[tuple[str, str], int] = {}
    _DUR_BUCKETS: dict[tuple[str, str], list[int]] = {}

    def _current_rss_bytes() -> int:
        try:
            with open("/proc/self/statm", "r", encoding="utf-8") as fh:
                pages = int(fh.read().split()[1])
                return pages * os.sysconf("SC_PAGE_SIZE")
        except Exception:
            pass
        try:
            import psutil  # type: ignore
            return int(psutil.Process(os.getpid()).memory_info().rss)
        except Exception:
            return 0

    def record_http_request(method: str, route: str, status_code: int | str, duration_sec: float) -> None:
        status_str = str(status_code)
        r_key = (method, route, status_str)
        d_key = (method, route)
        _REQ_COUNTS[r_key] = _REQ_COUNTS.get(r_key, 0) + 1
        try:
            if int(status_code) >= 500:
                _ERR_COUNTS[r_key] = _ERR_COUNTS.get(r_key, 0) + 1
        except (TypeError, ValueError):
            pass
        _DUR_SUM[d_key] = _DUR_SUM.get(d_key, 0.0) + max(0.0, float(duration_sec))
        _DUR_COUNT[d_key] = _DUR_COUNT.get(d_key, 0) + 1
        if d_key not in _DUR_BUCKETS:
            _DUR_BUCKETS[d_key] = [0] * len(LATENCY_BUCKETS)
        for idx, le in enumerate(LATENCY_BUCKETS):
            if duration_sec <= le:
                _DUR_BUCKETS[d_key][idx] += 1

    def _render_metrics() -> bytes:
        cpu = os.times()
        v = sys.version_info
        lines = [
            "# HELP process_cpu_seconds_total Total CPU time in seconds.",
            "# TYPE process_cpu_seconds_total counter",
            f"process_cpu_seconds_total {cpu.user + cpu.system:.6f}",
            "# HELP process_resident_memory_bytes Resident memory size in bytes.",
            "# TYPE process_resident_memory_bytes gauge",
            f"process_resident_memory_bytes {_current_rss_bytes()}",
            "# HELP process_start_time_seconds Start time of the process since unix epoch in seconds.",
            "# TYPE process_start_time_seconds gauge",
            f"process_start_time_seconds {int(_START_TIME)}",
            "# HELP python_info Python runtime info.",
            "# TYPE python_info gauge",
            f'python_info{{version="{v.major}.{v.minor}.{v.micro}"}} 1',
            "# HELP app_http_requests_total Total HTTP requests.",
            "# TYPE app_http_requests_total counter",
        ]
        for (method, route, status_str), cnt in _REQ_COUNTS.items():
            lines.append(f'app_http_requests_total{{method="{method}",route="{route}",status_code="{status_str}"}} {cnt}')
        lines.extend([
            "# HELP app_http_errors_total Total HTTP 5xx responses.",
            "# TYPE app_http_errors_total counter",
        ])
        for (method, route, status_str), cnt in _ERR_COUNTS.items():
            lines.append(f'app_http_errors_total{{method="{method}",route="{route}",status_code="{status_str}"}} {cnt}')
        lines.extend([
            "# HELP app_http_request_duration_seconds HTTP request duration in seconds.",
            "# TYPE app_http_request_duration_seconds histogram",
        ])
        for d_key, cnt in _DUR_COUNT.items():
            method, route = d_key
            b = _DUR_BUCKETS.get(d_key, [0] * len(LATENCY_BUCKETS))
            for idx, le in enumerate(LATENCY_BUCKETS):
                lines.append(f'app_http_request_duration_seconds_bucket{{method="{method}",route="{route}",le="{le}"}} {b[idx]}')
            lines.append(f'app_http_request_duration_seconds_bucket{{method="{method}",route="{route}",le="+Inf"}} {cnt}')
            lines.append(f'app_http_request_duration_seconds_sum{{method="{method}",route="{route}"}} {_DUR_SUM.get(d_key, 0.0):.6f}')
            lines.append(f'app_http_request_duration_seconds_count{{method="{method}",route="{route}"}} {cnt}')
        return ("\n".join(lines) + "\n").encode("utf-8")


def init_monitoring(app) -> bool:
    """Attach unified Prometheus instrumentation to a Flask or FastAPI/Starlette app."""
    if hasattr(app, "before_request") and hasattr(app, "after_request") and hasattr(app, "route"):
        from flask import Response, request

        @app.before_request
        def _umb_before_request():
            request._umb_start_time = time.perf_counter()

        @app.after_request
        def _umb_after_request(response):
            if request.path != "/metrics":
                started = getattr(request, "_umb_start_time", None)
                duration = (time.perf_counter() - started) if started is not None else 0.0
                route = request.url_rule.rule if getattr(request, "url_rule", None) else "unmatched"
                record_http_request(request.method, route, response.status_code, duration)
            return response

        if "/metrics" not in {rule.rule for rule in app.url_map.iter_rules()}:
            @app.route("/metrics")
            def _umb_metrics():
                return Response(_render_metrics(), mimetype=CONTENT_TYPE_LATEST)
        return True

    if hasattr(app, "middleware") and hasattr(app, "mount"):
        @app.middleware("http")
        async def _umb_asgi_middleware(request, call_next):
            if request.url.path == "/metrics":
                return await call_next(request)
            started = time.perf_counter()
            status_code = 500
            try:
                response = await call_next(request)
                status_code = response.status_code
                return response
            finally:
                route_obj = request.scope.get("route")
                route_template = getattr(route_obj, "path", "unmatched")
                record_http_request(request.method, route_template, status_code, time.perf_counter() - started)

        if HAS_PROM_CLIENT:
            app.mount("/metrics", make_asgi_app(registry=REGISTRY))
        else:
            from starlette.responses import Response as StarletteResponse
            @app.get("/metrics")
            async def _umb_metrics():
                return StarletteResponse(_render_metrics(), media_type=CONTENT_TYPE_LATEST)
        return True

    return False


class UmbMetricsMiddleware:
    """Django middleware (new-style). Records the app_http_* contract and serves /metrics itself.

    /metrics is answered before Django validates the Host header, so Prometheus scraping
    host.docker.internal works even when ALLOWED_HOSTS does not list it.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/metrics" and request.method in ("GET", "HEAD"):
            from django.http import HttpResponse
            return HttpResponse(_render_metrics(), content_type=CONTENT_TYPE_LATEST)
        started = time.perf_counter()
        status_code = 500
        try:
            response = self.get_response(request)
            status_code = response.status_code
            return response
        finally:
            match = getattr(request, "resolver_match", None)
            route = getattr(match, "route", None) if match is not None else None
            route = ("/" + str(route).lstrip("/")) if route is not None else "unmatched"
            record_http_request(request.method, route, status_code, time.perf_counter() - started)
