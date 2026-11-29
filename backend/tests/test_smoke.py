"""Phase 0 smoke tests: the app boots, config loads, health answers."""

from __future__ import annotations

from app import __version__


def test_health_endpoint_at_root(client) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["version"] == __version__


def test_health_endpoint_under_api_prefix(client, settings) -> None:
    resp = client.get(f"{settings.api_prefix}/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_openapi_schema_builds(client) -> None:
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    assert "/health" in resp.json()["paths"]


def test_readiness_reports_without_raising(client) -> None:
    """Readiness must degrade gracefully, not 500, when datastores are absent."""
    resp = client.get("/health/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in {"ready", "degraded"}
    assert set(body["checks"]) == {"postgres", "redis"}


def test_settings_defaults(settings) -> None:
    assert settings.default_currency == "AED"
    assert settings.default_timezone == "Asia/Dubai"
    assert settings.llm_model
    assert settings.cors_origin_list


def test_worker_settings_importable() -> None:
    from app.workers.worker import WorkerSettings

    assert WorkerSettings.functions
    assert WorkerSettings.redis_settings is not None
