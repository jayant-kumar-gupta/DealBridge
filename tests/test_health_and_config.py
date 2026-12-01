from app.core.config import settings


def test_health_endpoint(client):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "healthy"
    assert body["service"] == settings.PROJECT_NAME
    assert body["version"] == settings.VERSION


def test_cors_allows_trusted_origin_and_blocks_unknown_origin(client):
    trusted = client.options(
        "/api/v1/products/",
        headers={
            "Origin": "https://dealbridge-9aa9.onrender.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert trusted.headers.get("access-control-allow-origin") == "https://dealbridge-9aa9.onrender.com"

    untrusted = client.options(
        "/api/v1/products/",
        headers={
            "Origin": "https://evil-attacker.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert untrusted.headers.get("access-control-allow-origin") is None


def test_cache_headers_differentiate_api_and_static_assets(client):
    api_res = client.get("/api/v1/categories/")
    assert api_res.status_code == 200
    assert api_res.headers.get("cache-control") == "no-store"

    img_res = client.get("/assets/images/logo.jpg")
    if img_res.status_code == 200:
        assert "max-age=" in img_res.headers.get("cache-control", "")

    html_res = client.get("/index.html")
    if html_res.status_code == 200:
        assert html_res.headers.get("cache-control") == "no-cache"


def test_alembic_migrations_apply_cleanly(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect
    import app.core.database as db_module

    db_file = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setattr(db_module, "engine", None)

    alembic_cfg = Config("alembic.ini")
    command.upgrade(alembic_cfg, "head")

    inspector = inspect(db_module.get_engine())
    tables = set(inspector.get_table_names())
    assert {"category", "product", "partnerprice", "order", "user", "otpverification"}.issubset(tables)
    db_module.get_engine().dispose()
    monkeypatch.setattr(db_module, "engine", None)
