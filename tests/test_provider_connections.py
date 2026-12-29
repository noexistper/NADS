from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import provider_connections as connections_api
from app.database.connection import Base
from app.database.provider_connection_repository import ProviderConnectionRepository
from app.providers.base import BaseProvider


def make_client(monkeypatch, repository):
    monkeypatch.setenv("NADS_API_KEY", "provider-connection-admin")
    monkeypatch.delenv("PRIVATE_ROUTE_TOKEN", raising=False)
    monkeypatch.setattr(connections_api, "provider_connection_repository", repository)
    app = FastAPI()
    app.include_router(connections_api.router)
    return TestClient(app)


class SyntheticProvider(BaseProvider):
    provider_name = "private-route-engine"
    provider_protocol = "route-wire-v7"
    uses_managed_connection = True

    def authentication_status(self):
        return "not_required"

    async def is_available(self):
        return True

    async def discover_models(self):
        return []

    async def generate(self, model, prompt, **kwargs):
        return {"response": prompt}


def test_unknown_provider_connection_round_trips_without_becoming_executable(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(f"sqlite:///{(tmp_path / 'connections.db').as_posix()}")
    Base.metadata.create_all(engine)
    repository = ProviderConnectionRepository(sessionmaker(bind=engine), lambda: None)
    client = make_client(monkeypatch, repository)
    headers = {"Authorization": "Bearer provider-connection-admin"}
    saved = client.put("/api/v1/provider-connections/unknown-route", headers=headers, json={
        "provider_name": "unknown-route", "display_name": "Private Route Service",
        "protocol": "route-wire-v7", "endpoint": "https://route.example/v7",
        "authentication_env": "PRIVATE_ROUTE_TOKEN", "settings": {"region": "test"},
    })

    assert saved.status_code == 200
    assert saved.json()["state"] == "adapter_missing"
    assert saved.json()["executable"] is False
    assert saved.json()["authentication_configured"] is False
    assert "credential" not in saved.json()
    assert repository.resolve("unknown-route")["credential"] is None
    assert client.get("/api/v1/provider-connections/", headers=headers).json()["connections"][0]["endpoint"] == "https://route.example/v7"


def test_connection_requires_exact_registered_protocol_and_adapter_auth(monkeypatch, tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(f"sqlite:///{(tmp_path / 'connection-state.db').as_posix()}")
    Base.metadata.create_all(engine)
    repository = ProviderConnectionRepository(sessionmaker(bind=engine), lambda: None)
    adapter = SyntheticProvider()
    monkeypatch.setattr(connections_api.provider_manager, "get_provider", lambda name: adapter if name == adapter.provider_name else None)
    client = make_client(monkeypatch, repository)
    headers = {"Authorization": "Bearer provider-connection-admin"}
    payload = {
        "provider_name": adapter.provider_name, "display_name": "Route Engine",
        "protocol": "different-wire-v2", "endpoint": "https://route.example/api",
    }
    mismatched = client.put(f"/api/v1/provider-connections/{adapter.provider_name}", headers=headers, json=payload)
    assert mismatched.json()["state"] == "protocol_mismatch"
    assert mismatched.json()["executable"] is False

    payload["protocol"] = adapter.provider_protocol
    configured = client.put(f"/api/v1/provider-connections/{adapter.provider_name}", headers=headers, json=payload)
    assert configured.json()["state"] == "adapter_configured"
    assert configured.json()["executable"] is True


def test_managed_adapter_resolves_saved_connection_without_api_exposure(monkeypatch, tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import app.database.provider_connection_repository as connection_module

    engine = create_engine(f"sqlite:///{(tmp_path / 'connection-resolve.db').as_posix()}")
    Base.metadata.create_all(engine)
    repository = ProviderConnectionRepository(sessionmaker(bind=engine), lambda: None)
    monkeypatch.setattr(connections_api, "provider_connection_repository", repository)
    monkeypatch.setattr(connection_module, "provider_connection_repository", repository)
    monkeypatch.setenv("PRIVATE_ROUTE_TOKEN", "private-route-secret")
    repository.save(
        provider_name="private-route-engine", display_name="Route Engine",
        protocol="route-wire-v7", endpoint="https://route.example/v7",
        authentication_env="PRIVATE_ROUTE_TOKEN", settings={"tenant": "alpha"}, actor_id="operator",
    )
    config = SyntheticProvider().connection_configuration()
    assert config == {
        "provider_name": "private-route-engine", "protocol": "route-wire-v7",
        "endpoint": "https://route.example/v7", "settings": {"tenant": "alpha"},
        "authentication_required": True,
        "credential": "private-route-secret",
    }
    client = make_client(monkeypatch, repository)
    response = client.get("/api/v1/provider-connections/", headers={
        "Authorization": "Bearer provider-connection-admin",
    })
    assert response.status_code == 200
    assert "private-route-secret" not in response.text


def test_connection_edit_retire_and_reactivate_preserve_safe_settings(monkeypatch, tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(f"sqlite:///{(tmp_path / 'connection-life.db').as_posix()}")
    Base.metadata.create_all(engine)
    repository = ProviderConnectionRepository(sessionmaker(bind=engine), lambda: None)
    monkeypatch.setattr(connections_api.provider_manager, "get_provider", lambda name: None)
    client = make_client(monkeypatch, repository)
    headers = {"Authorization": "Bearer provider-connection-admin"}
    path = "/api/v1/provider-connections/uninstalled-protocol"
    original = {
        "provider_name": "uninstalled-protocol", "display_name": "Uninstalled Protocol",
        "protocol": "new-wire-v2", "endpoint": "https://one.example/api",
        "settings": {"tenant": "alpha"},
    }
    assert client.put(path, headers=headers, json=original).status_code == 200
    retired = client.delete(path, headers=headers)
    assert retired.json()["state"] == "retired"
    edited = {**original, "display_name": "Updated Protocol", "endpoint": "https://two.example/api"}
    reactivated = client.put(path, headers=headers, json=edited)
    assert reactivated.json()["state"] == "adapter_missing"
    assert reactivated.json()["active"] is True
    assert reactivated.json()["endpoint"] == "https://two.example/api"
    assert repository.get("uninstalled-protocol")["settings"] == {"tenant": "alpha"}


def test_connection_rejects_remote_http_and_unbounded_or_non_json_settings(monkeypatch, tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(f"sqlite:///{(tmp_path / 'connection-validation.db').as_posix()}")
    Base.metadata.create_all(engine)
    repository = ProviderConnectionRepository(sessionmaker(bind=engine), lambda: None)
    with __import__("pytest").raises(ValueError, match="Remote custom API endpoints"):
        repository.save(provider_name="private", display_name="Private", protocol="v1",
                        endpoint="http://provider.example/api", actor_id="operator")
    with __import__("pytest").raises(ValueError, match="finite JSON"):
        repository.save(provider_name="private", display_name="Private", protocol="v1",
                        endpoint="https://provider.example/api", settings={"bad": float("nan")},
                        actor_id="operator")
    with __import__("pytest").raises(ValueError, match="Credential values must be referenced"):
        repository.save(provider_name="private", display_name="Private", protocol="v1",
                        endpoint="https://provider.example/api", settings={"api_key": "secret"},
                        actor_id="operator")


def test_provider_connection_mutations_are_operator_gated(monkeypatch, tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(f"sqlite:///{(tmp_path / 'connection-authz.db').as_posix()}")
    Base.metadata.create_all(engine)
    repository = ProviderConnectionRepository(sessionmaker(bind=engine), lambda: None)
    client = make_client(monkeypatch, repository)
    monkeypatch.setenv("NADS_READONLY_API_KEY", "provider-connection-reader")
    response = client.put("/api/v1/provider-connections/private", headers={
        "Authorization": "Bearer provider-connection-reader",
    }, json={
        "provider_name": "private", "display_name": "Private", "protocol": "wire-v1",
        "endpoint": "https://private.example/api",
    })
    assert response.status_code == 403
    assert repository.get("private") is None
