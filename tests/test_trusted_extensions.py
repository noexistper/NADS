import importlib
import hashlib
from pathlib import Path
import sys
import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient
import asyncio
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.api.extensions as extension_api
from app.database.connection import Base
from app.database.trusted_extension_repository import TrustedExtensionRepository
from app.providers.base import BaseProvider
from app.providers.provider_manager import ProviderExecutionNotAuthorized, ProviderManager
from app.workspaces.runtime_registry import RuntimeRegistry
from app.workspaces.artifact_dispatch import ArtifactDispatchError, ArtifactDispatchService

provider_manager_module = importlib.import_module("app.providers.provider_manager")


class SyntheticPrivateAgent(BaseProvider):
    provider_name = "private-agent-protocol-r17"
    provider_protocol = "nads-agent-contract-v1"
    execution_scope = "local"

    async def is_available(self):
        return True

    async def discover_models(self):
        return [{"id": "unknown-weights-17"}]

    async def generate(self, model, prompt, **kwargs):
        return {"response": prompt, "usage": {"input_tokens": 1, "output_tokens": 1}}


def _repository(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'trusted-extensions.sqlite'}")
    Base.metadata.create_all(engine)
    repository = TrustedExtensionRepository(
        session_factory=sessionmaker(bind=engine), initializer=lambda: None,
    )
    return engine, repository


def test_extension_requires_operator_review_exact_digest_and_can_be_revoked(tmp_path, monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "extension-admin-key")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "extension-readonly-key")
    engine, repository = _repository(tmp_path)
    monkeypatch.setattr(extension_api, "trusted_extension_repository", repository)
    app = FastAPI()
    app.include_router(extension_api.router)
    client = TestClient(app)
    headers = {"Authorization": "Bearer extension-admin-key"}
    digest = "a" * 64
    manifest = {
        "extension_id": "private-agent-v1", "kind": "external_agent", "version": "1.0",
        "package_sha256": digest, "provider_name": "private-agent-protocol-r17",
        "protocol": "nads-agent-contract-v1", "operations": ["generation"],
    }
    try:
        submitted = client.post("/api/v1/extensions/", headers=headers, json=manifest)
        assert submitted.status_code == 201
        assert submitted.json()["state"] == "pending"
        read_only_denial = client.post(
            "/api/v1/extensions/", headers={"Authorization": "Bearer extension-readonly-key"},
            json={**manifest, "extension_id": "read-only-agent"},
        )
        assert read_only_denial.status_code == 403
        bad_digest = client.post(
            "/api/v1/extensions/private-agent-v1/trust", headers=headers,
            json={"package_sha256": "b" * 64},
        )
        assert bad_digest.status_code == 409
        trusted = client.post(
            "/api/v1/extensions/private-agent-v1/trust", headers=headers,
            json={"package_sha256": digest},
        )
        assert trusted.status_code == 200
        assert trusted.json()["state"] == "trusted"
        assert client.get("/api/v1/extensions/", headers=headers).json()["extensions"][0]["reviewed_by"]
        revoked = client.post(
            "/api/v1/extensions/private-agent-v1/revoke", headers=headers,
            json={"package_sha256": digest},
        )
        assert revoked.status_code == 200
        assert revoked.json()["state"] == "revoked"
        history = client.get("/api/v1/extensions/private-agent-v1/history", headers=headers)
        assert [event["action"] for event in reversed(history.json()["events"])] == [
            "submitted", "trusted", "revoked",
        ]
    finally:
        engine.dispose()


def test_provider_activation_matches_trusted_manifest_and_live_approval(monkeypatch):
    source_path = Path(__file__).resolve()
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    state = {"state": "trusted", "kind": "external_agent", "package_sha256": digest,
             "provider_name": "private-agent-protocol-r17", "protocol": "nads-agent-contract-v1",
             "operations": ["generation"]}

    class Repository:
        def get(self, extension_id):
            return dict(state)

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", Repository())
    manager = ProviderManager()
    provider = SyntheticPrivateAgent()
    active = manager.register_trusted_extension("private-agent-v1", provider, str(source_path))
    assert active["state"] == "active"
    assert manager.get_provider(provider.provider_name) is provider
    manager._require_execution_authorization(provider, False)

    state["state"] = "revoked"
    try:
        manager._require_execution_authorization(provider, False)
    except ProviderExecutionNotAuthorized as error:
        assert "revoked" in str(error)
    else:
        raise AssertionError("Revocation must fail closed before provider dispatch.")


def test_trusted_generic_protocol_operation_requires_exact_manifest_and_revocation(monkeypatch):
    source_path = Path(__file__).resolve()
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    state = {
        "state": "trusted", "kind": "external_agent", "package_sha256": digest,
        "provider_name": "private-hazard-agent-r57", "protocol": "hazard-wire-r57",
        "operations": ["generation", "hazard_projection_v2"],
    }

    class Repository:
        def get(self, extension_id):
            return dict(state)

    class FutureAgent(BaseProvider):
        provider_name = "private-hazard-agent-r57"
        provider_protocol = "hazard-wire-r57"
        adapter_operations = ("hazard_projection_v2",)

        def __init__(self):
            self.calls = []

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": prompt}

        async def execute_operation(self, model, operation, input_payload, **kwargs):
            self.calls.append(operation)
            return {"output": {"zones": [input_payload["area"]]}}

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", Repository())
    provider = FutureAgent()
    manager = ProviderManager()
    state["operations"] = ["generation"]
    try:
        manager.register_trusted_extension("private-hazard-extension-r57", provider, str(source_path))
    except ValueError as error:
        assert "operations do not match" in str(error)
    else:
        raise AssertionError("The trusted manifest must describe every executable operation exactly.")

    state["operations"] = ["generation", "hazard_projection_v2"]
    manager.register_trusted_extension("private-hazard-extension-r57", provider, str(source_path))
    state["state"] = "revoked"
    with pytest.raises(ProviderExecutionNotAuthorized, match="revoked"):
        asyncio.run(manager.execute_operation(
            provider_name=provider.provider_name, model="private-hazard-agent-r57:model-r57",
            operation="hazard_projection_v2", input_payload={"area": "north-sector"},
        ))
    assert provider.calls == []


def test_revoked_external_agent_is_blocked_before_discovery_callbacks(monkeypatch):
    source_path = Path(__file__).resolve()
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    state = {"state": "trusted", "kind": "external_agent", "package_sha256": digest,
             "provider_name": "private-agent-protocol-r17", "protocol": "nads-agent-contract-v1",
             "operations": ["generation"]}

    class Repository:
        def get(self, extension_id):
            return dict(state)

    class ObservedAgent(SyntheticPrivateAgent):
        def __init__(self):
            self.availability_calls = 0

        async def is_available(self):
            self.availability_calls += 1
            return True

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", Repository())
    manager = ProviderManager()
    provider = ObservedAgent()
    manager.register_trusted_extension("private-agent-v1", provider, str(source_path))
    state["state"] = "revoked"
    result = asyncio.run(manager.discover_from_provider(provider.provider_name))
    assert result["success"] is False
    assert provider.availability_calls == 0


def test_changed_extension_source_is_blocked_before_provider_dispatch(tmp_path, monkeypatch):
    source_path = tmp_path / "private_agent.py"
    source = (
        "from app.providers.base import BaseProvider\n"
        "class PrivateAgent(BaseProvider):\n"
        "    provider_name = 'tamper-resistant-private-agent'\n"
        "    provider_protocol = 'private-protocol-r4'\n"
        "    execution_scope = 'local'\n"
        "    def __init__(self): self.availability_calls = 0\n"
        "    async def is_available(self):\n"
        "        self.availability_calls += 1\n"
        "        return True\n"
        "    async def discover_models(self): return []\n"
        "    async def generate(self, model, prompt, **kwargs): return {'response': prompt}\n"
    )
    source_path.write_text(source, encoding="utf-8")
    module_name = "nads_private_agent_test_module"
    spec = importlib.util.spec_from_file_location(module_name, source_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    provider = module.PrivateAgent()
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    state = {"state": "trusted", "kind": "external_agent", "package_sha256": digest,
             "provider_name": provider.provider_name, "protocol": provider.provider_protocol,
             "operations": ["generation"]}

    class Repository:
        def get(self, extension_id):
            return dict(state)

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", Repository())
    manager = ProviderManager()
    manager.register_trusted_extension("tamper-resistant-agent", provider, str(source_path))
    source_path.write_text(source + "# changed after review\n", encoding="utf-8")
    result = asyncio.run(manager.discover_from_provider(provider.provider_name))
    assert result["success"] is False
    assert provider.availability_calls == 0


def test_revocation_during_quota_report_blocks_modality_callbacks(monkeypatch):
    source_path = Path(__file__).resolve()
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    state = {"state": "trusted", "kind": "external_agent", "package_sha256": digest,
             "provider_name": "private-agent-protocol-r17", "protocol": "nads-agent-contract-v1",
             "operations": ["embeddings", "get_rate_limit_report"]}

    class Repository:
        def get(self, extension_id):
            return dict(state)

    class RevokingAgent(SyntheticPrivateAgent):
        supports_rate_limit_reporting = True

        def __init__(self):
            self.availability_calls = 0
            self.embedding_calls = 0

        async def is_available(self):
            self.availability_calls += 1
            return True

        async def get_rate_limit_report(self):
            state["state"] = "revoked"
            return {"remaining_requests": 1}

        async def embed(self, model, inputs, **kwargs):
            self.embedding_calls += 1
            return {"embeddings": [[0.1, 0.2]]}

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", Repository())
    manager = ProviderManager()
    manager._record_minimal_usage = lambda *args: None
    provider = RevokingAgent()
    state["operations"] = provider.adapter_contract()["operations"]
    manager.register_trusted_extension("private-agent-v1", provider, str(source_path))

    result = asyncio.run(manager.embed(
        provider.provider_name, "unknown-model-r55", ["input"], record_history=False,
    ))
    assert result.success is False
    assert "revoked" in result.error
    assert provider.availability_calls == 0
    assert provider.embedding_calls == 0


def test_provider_activation_rejects_untrusted_or_mismatched_adapter(monkeypatch):
    digest = hashlib.sha256(Path(__file__).resolve().read_bytes()).hexdigest()

    class Repository:
        def get(self, extension_id):
            return {"state": "pending", "kind": "external_agent", "package_sha256": digest,
                    "provider_name": "private-agent-protocol-r17", "protocol": "nads-agent-contract-v1",
                    "operations": ["generation"]}

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", Repository())
    manager = ProviderManager()
    try:
        manager.register_trusted_extension("pending-agent", SyntheticPrivateAgent(), str(Path(__file__).resolve()))
    except ValueError as error:
        assert "explicitly trusted" in str(error)
    else:
        raise AssertionError("Pending extensions must not activate.")

    class Mismatched(SyntheticPrivateAgent):
        provider_protocol = "unexpected-protocol"

    class TrustedRepository(Repository):
        def get(self, extension_id):
            return {"state": "trusted", "kind": "external_agent", "package_sha256": digest,
                    "provider_name": "private-agent-protocol-r17", "protocol": "nads-agent-contract-v1",
                    "operations": ["generation"]}

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", TrustedRepository())
    try:
        manager.register_trusted_extension("mismatch", Mismatched(), str(Path(__file__).resolve()))
    except ValueError as error:
        assert "protocol does not match" in str(error)
    else:
        raise AssertionError("A mismatched protocol must not activate.")


def test_operator_trust_enables_unknown_runtime_only_from_digest_pinned_manifest(tmp_path, monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "extension-runtime-admin")
    engine, repository = _repository(tmp_path)
    monkeypatch.setattr(extension_api, "trusted_extension_repository", repository)
    app = FastAPI()
    app.include_router(extension_api.router)
    client = TestClient(app)
    headers = {"Authorization": "Bearer extension-runtime-admin"}
    manifest = {
        "extension_id": "runtime-private-17", "kind": "runtime", "version": "1.0",
        "package_sha256": "f" * 64, "protocol": "nads-container-runtime-v1",
        "operations": ["isolated-test"],
        "metadata": {
            "language": "private-lang", "image": "sha256:" + "9" * 64,
            "source_suffixes": [".plx"], "test_suffixes": [".spec.plx"],
            "manifest_files": ["Project.plx"], "test_command": ["plx-test", "--offline"],
            "memory_mb": 384, "timeout_seconds": 75, "scratch_mb": 48,
        },
    }
    try:
        submitted = client.post("/api/v1/extensions/", headers=headers, json=manifest)
        assert submitted.status_code == 201
        assert "private-lang" not in RuntimeRegistry({}).names()
        trusted = client.post(
            "/api/v1/extensions/runtime-private-17/trust", headers=headers,
            json={"package_sha256": manifest["package_sha256"]},
        )
        assert trusted.status_code == 200
        registry = RuntimeRegistry({}, trusted_extensions=repository.list_all())
        assert registry.resolve("private-lang").image == manifest["metadata"]["image"]

        invalid = client.post(
            "/api/v1/extensions/", headers=headers,
            json={**manifest, "extension_id": "runtime-unpinned", "metadata": {**manifest["metadata"], "image": "node:latest"}},
        )
        assert invalid.status_code == 400
    finally:
        engine.dispose()


def test_trusted_artifact_adapter_activation_checks_formats_digest_and_revocation(monkeypatch):
    source_path = Path(__file__).resolve()
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    state = {"kind": "artifact_adapter", "state": "trusted", "package_sha256": digest,
             "metadata": {"content_kind": "private_tensor", "format": "application/x-private-tensor",
                          "media_type": "application/x-private-tensor"}}

    class Repository:
        def get(self, extension_id):
            return dict(state)

    repository_module = importlib.import_module("app.database.trusted_extension_repository")
    monkeypatch.setattr(repository_module, "trusted_extension_repository", Repository())

    class Adapter:
        content_kind = "private_tensor"
        format = "application/x-private-tensor"
        media_type = "application/x-private-tensor"

        def resolve_input(self, service, workspace_id, part, contract, data_sharing_authorized):
            return "opaque tensor reference"

        def validate_contract(self, service, contract, label):
            return None

        def serialize_output(self, service, response, contract):
            return response.encode()

    dispatcher = ArtifactDispatchService(object(), object(), adapters=[])
    active = dispatcher.register_trusted_extension("tensor-adapter-v1", Adapter(), str(source_path))
    assert active["state"] == "active"
    assert dispatcher._adapter_for("private_tensor", "application/x-private-tensor").media_type == "application/x-private-tensor"
    state["state"] = "revoked"
    try:
        dispatcher._adapter_for("private_tensor", "application/x-private-tensor")
    except ArtifactDispatchError as error:
        assert "revoked" in str(error)
    else:
        raise AssertionError("Revoked artifact adapter must fail closed.")
