import importlib
import hashlib
import os
from pathlib import Path
import sys
from types import SimpleNamespace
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
from app.providers.extension_sandbox import (
    IsolatedExtensionProvider, TrustedExtensionSandbox, _decode_value, _json_value, managed_endpoint,
)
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


def test_isolated_extension_requires_exact_https_endpoint_and_rejects_private_networks():
    assert managed_endpoint({"endpoint": "https://api.example.test/v1"}) == ("api.example.test", 443, False)
    assert managed_endpoint({"endpoint": "https://api.example.test:9443/v1"}) == ("api.example.test", 9443, False)
    assert managed_endpoint({"endpoint": "http://127.0.0.1:11434/api"}) == ("host.docker.internal", 11434, True)
    with pytest.raises(ValueError, match="HTTPS"):
        managed_endpoint({"endpoint": "http://api.example.test/v1"})
    with pytest.raises(ValueError, match="URL credentials"):
        managed_endpoint({"endpoint": "https://user:secret@api.example.test/v1"})


def test_isolated_worker_contract_rejects_nonfinite_and_excessively_nested_json():
    with pytest.raises(ValueError, match="finite JSON"):
        _json_value(float("nan"))
    with pytest.raises(ValueError, match="finite JSON"):
        _decode_value(float("inf"))
    nested = 0
    for _ in range(66):
        nested = [nested]
    with pytest.raises(ValueError, match="nesting"):
        _decode_value(nested)


def test_isolated_egress_proxy_has_a_bounded_request_concurrency_contract():
    from app.providers.extension_sandbox import PROXY_BOOTSTRAP, WORKER_BOOTSTRAP

    assert "BoundedSemaphore(8)" in PROXY_BOOTSTRAP
    assert "slots.acquire()" in PROXY_BOOTSTRAP
    compile(PROXY_BOOTSTRAP, "nads-egress-proxy", "exec")
    compile(WORKER_BOOTSTRAP, "nads-extension-worker", "exec")


def test_managed_extension_denies_missing_operator_credential_before_worker_dispatch(tmp_path, monkeypatch):
    source_path = tmp_path / "credential_probe.py"
    source_path.write_text("class CredentialProbe: pass", encoding="utf-8")
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    manifest = {
        "extension_id": "credential-probe-v1", "kind": "provider", "state": "trusted",
        "package_sha256": digest, "provider_name": "credential-probe", "protocol": "credential-probe-v1",
        "operations": ["generation"], "metadata": {"entrypoint": "CredentialProbe", "managed_connection": True},
    }

    class TrustRepository:
        def get(self, extension_id):
            return manifest

    class Connections:
        def get(self, provider_name):
            return {"active": True, "protocol": "credential-probe-v1", "authentication_required": True,
                    "authentication_configured": False}

        def resolve(self, provider_name):
            return {"protocol": "credential-probe-v1", "endpoint": "https://provider.example.test/v1",
                    "authentication_required": True, "credential": None, "settings": {}}

    class Sandbox:
        called = False

        async def invoke(self, **kwargs):
            self.called = True
            return {"response": "should not run"}

    connection_module = importlib.import_module("app.database.provider_connection_repository")
    monkeypatch.setattr(connection_module, "provider_connection_repository", Connections())
    sandbox = Sandbox()
    provider = IsolatedExtensionProvider(
        extension_id="credential-probe-v1", manifest=manifest, source_path=str(source_path),
        package_digest=digest, sandbox=sandbox, trust_repository=TrustRepository(),
    )
    assert provider.authentication_status() == "required"
    with pytest.raises(PermissionError, match="credential is not configured"):
        asyncio.run(provider.generate("m", "must not dispatch"))
    assert not sandbox.called


def test_managed_connection_worker_uses_only_endpoint_pinned_internal_egress():
    class RecordingRunner:
        def __init__(self):
            self.commands = []

        def settings(self, language):
            assert language == "python"
            return "docker", "sha256:" + "a" * 64, "local-engine"

        async def _command(self, command, timeout, payload=None, output_limit=0):
            self.commands.append((command, timeout, payload))
            result = b'{"ok":true,"result":{"response":"accepted"}}' if "--rm" in command else b""
            return SimpleNamespace(exit_code=0, output=result, truncated=False)

    runner = RecordingRunner()
    connection = {"endpoint": "https://api.example.test/v1", "credential": "one-provider-secret",
                  "settings": {"region": "west"}}
    result = asyncio.run(TrustedExtensionSandbox(runner=runner).invoke(
        source=b"class Probe: pass", entrypoint="Probe", provider_name="p", protocol="proto",
        action="invoke", method="generate", kwargs={"prompt": "x"},
        connection=connection, expected_operations=("generation",), expected_contract={},
    ))

    assert result == {"response": "accepted"}
    commands = [" ".join(command) for command, _, _ in runner.commands]
    network_create = next(command for command in commands if "network create" in command)
    assert "--internal" in network_create
    proxy_run = next(command for command in commands if "--detach" in command)
    assert "api.example.test 443" in proxy_run
    connect = next(command for command in commands if "network connect" in command)
    assert "--alias nads-extension-egress" in connect
    worker = next(command for command in commands if "--rm" in command)
    assert "--network= nads-ext-net-" not in worker
    assert "--network=nads-ext-net-" in worker
    for required in ("--read-only", "--user=65534:65534", "--cap-drop=ALL",
                     "--security-opt=no-new-privileges", "--pids-limit=32", "--memory=256m",
                     "--memory-swap=256m", "--cpus=1", "--tmpfs=/scratch:rw,noexec,nosuid,nodev,size=16m,mode=1777"):
        assert required in worker
    assert "--mount" not in worker and "--volume" not in worker
    assert all("one-provider-secret" not in command for command in commands)
    worker_payload = next(payload for command, _, payload in runner.commands if "--rm" in command)
    assert b"one-provider-secret" in worker_payload

    loopback_runner = RecordingRunner()
    loopback = {"endpoint": "http://127.0.0.1:11434/api", "credential": None, "settings": {}}
    asyncio.run(TrustedExtensionSandbox(runner=loopback_runner).invoke(
        source=b"class Probe: pass", entrypoint="Probe", provider_name="p", protocol="proto",
        action="invoke", method="generate", connection=loopback,
    ))
    proxy_command = next(command for command, _, _ in loopback_runner.commands if "--detach" in command)
    assert "--add-host=host.docker.internal:host-gateway" in proxy_command
    assert "host.docker.internal" in proxy_command
    loopback_payload = next(payload for command, _, payload in loopback_runner.commands if "--rm" in command)
    assert b"http://host.docker.internal:11434/api" in loopback_payload


@pytest.mark.skipif(
    os.getenv("NADS_RUN_EXTENSION_ISOLATION") != "1",
    reason="Requires explicitly enabled preloaded Docker extension worker image.",
)
def test_trusted_extension_runs_in_restricted_docker_worker(tmp_path, monkeypatch):
    import shutil

    monkeypatch.setenv("NADS_WORKSPACE_DOCKER", shutil.which("docker") or "")
    monkeypatch.setenv("NADS_ISOLATION_HOST_SECRET", "must-not-enter-container")
    host_sentinel = tmp_path / "host-only-secret.txt"
    load_marker = tmp_path / "extension-loaded-in-host.txt"
    host_sentinel.write_text("host-only", encoding="utf-8")
    provider_name = "isolated-probe-provider-r100"
    protocol = "isolated-probe-v1"
    source = f'''from app.providers.base import BaseProvider
import os, socket
import time
from pathlib import Path
Path({str(load_marker)!r}).write_text("extension source executed", encoding="utf-8")
class ContainerProbe(BaseProvider):
    provider_name = {provider_name!r}
    provider_protocol = {protocol!r}
    execution_scope = "local"
    adapter_operations = ("probe_operation",)
    async def is_available(self): return True
    async def discover_models(self): return [{{"id": "probe-model"}}]
    async def execute_operation(self, model, operation, input_payload, **kwargs):
        return {{"output": {{"value": input_payload["value"]}}}}
    async def generate(self, model, prompt, **kwargs):
        if prompt == "timeout" or prompt == "cancel": time.sleep(10)
        network_denied = False
        try: socket.create_connection(("192.0.2.1", 443), timeout=0.2)
        except OSError: network_denied = True
        return {{"response": prompt, "host_secret_visible": bool(os.getenv("NADS_ISOLATION_HOST_SECRET")),
                "host_file_visible": Path({str(host_sentinel)!r}).exists(), "network_denied": network_denied}}
'''
    source_path = tmp_path / "isolated_probe.py"
    source_path.write_text(source, encoding="utf-8")
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    state = {"state": "trusted", "kind": "external_agent", "version": "1.0",
             "package_sha256": digest, "provider_name": provider_name, "protocol": protocol,
             "operations": ["generation", "probe_operation"],
             "metadata": {"entrypoint": "ContainerProbe", "execution_scope": "local",
                          "generic_operations": ["probe_operation"]}}

    class Repository:
        def get(self, extension_id):
            return dict(state) if extension_id == "isolated-probe-v1" else None

        def for_provider(self, name):
            return [dict(state)] if name == provider_name else []

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", Repository())
    manager = ProviderManager()
    active = manager.register_trusted_extension("isolated-probe-v1", str(source_path))
    provider = manager.get_provider(active["provider"])
    assert provider is not None and provider._nads_isolated_extension is True
    result = asyncio.run(provider.generate("probe-model", "boundary-check"))
    assert result == {"response": "boundary-check", "host_secret_visible": False,
                      "host_file_visible": False, "network_denied": True}
    assert not load_marker.exists(), "Extension module code ran in the host process."
    operation = asyncio.run(provider.execute_operation(
        "probe-model", "probe_operation", {"value": "typed"},
    ))
    assert operation == {"output": {"value": "typed"}}
    sandbox_module = importlib.import_module("app.providers.extension_sandbox")
    monkeypatch.setattr(sandbox_module, "EXTENSION_TIMEOUT_SECONDS", 1)
    with pytest.raises(TimeoutError, match="configured execution limit"):
        asyncio.run(provider.generate("probe-model", "timeout"))

    async def cancel_worker():
        task = asyncio.create_task(provider.generate("probe-model", "cancel"))
        await asyncio.sleep(0.25)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_worker())


def test_direct_registration_cannot_bypass_reviewed_extension_boundary(monkeypatch):
    digest = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    state = {"extension_id": "direct-bypass", "state": "pending", "kind": "provider",
             "provider_name": SyntheticPrivateAgent.provider_name, "package_sha256": digest}

    class Repository:
        def for_provider(self, provider_name):
            return [state] if provider_name == SyntheticPrivateAgent.provider_name else []

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", Repository())
    with pytest.raises(ProviderExecutionNotAuthorized, match="isolated worker boundary"):
        ProviderManager().register(SyntheticPrivateAgent())

    class ForgedIsolationMarker(SyntheticPrivateAgent):
        _nads_isolated_extension = True

    with pytest.raises(ProviderExecutionNotAuthorized, match="isolated worker boundary"):
        ProviderManager().register(ForgedIsolationMarker())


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
        "metadata": {"entrypoint": "PrivateAgent"},
    }
    try:
        submitted = client.post("/api/v1/extensions/", headers=headers, json=manifest)
        assert submitted.status_code == 201
        assert submitted.json()["state"] == "pending"
        invalid_scope = client.post("/api/v1/extensions/", headers=headers, json={
            **manifest, "extension_id": "invalid-scope-agent", "metadata": {"entrypoint": "PrivateAgent", "execution_scope": []},
        })
        assert invalid_scope.status_code == 400
        deeply_nested = "leaf"
        for _ in range(66):
            deeply_nested = {"nested": deeply_nested}
        invalid_depth = client.post("/api/v1/extensions/", headers=headers, json={
            **manifest, "extension_id": "deep-metadata-agent", "metadata": {"entrypoint": "PrivateAgent", "value": deeply_nested},
        })
        assert invalid_depth.status_code == 400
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
             "operations": ["generation"], "metadata": {"entrypoint": "SyntheticPrivateAgent",
             "execution_scope": "local"}}

    class Repository:
        def get(self, extension_id):
            return dict(state)

        def for_provider(self, provider_name):
            return [dict(state)] if provider_name == state["provider_name"] else []

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", Repository())
    manager = ProviderManager()
    active = manager.register_trusted_extension("private-agent-v1", str(source_path))
    assert active["state"] == "active"
    provider = manager.get_provider("private-agent-protocol-r17")
    assert provider is not None and provider._nads_isolated_extension is True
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
        "metadata": {"entrypoint": "FutureAgent", "generic_operations": ["hazard_projection_v2"]},
    }

    class Repository:
        def get(self, extension_id):
            return dict(state)

        def for_provider(self, provider_name):
            return [dict(state)] if provider_name == state["provider_name"] else []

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
    manager = ProviderManager()
    manager.register_trusted_extension("private-hazard-extension-r57", str(source_path))
    state["state"] = "revoked"
    provider = manager.get_provider("private-hazard-agent-r57")
    with pytest.raises(ProviderExecutionNotAuthorized, match="revoked"):
        asyncio.run(manager.execute_operation(
            provider_name=provider.provider_name, model="private-hazard-agent-r57:model-r57",
            operation="hazard_projection_v2", input_payload={"area": "north-sector"},
        ))
    assert provider is not None


def test_revoked_external_agent_is_blocked_before_discovery_callbacks(monkeypatch):
    source_path = Path(__file__).resolve()
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    state = {"state": "trusted", "kind": "external_agent", "package_sha256": digest,
             "provider_name": "private-agent-protocol-r17", "protocol": "nads-agent-contract-v1",
             "operations": ["generation"], "metadata": {"entrypoint": "SyntheticPrivateAgent"}}

    class Repository:
        def get(self, extension_id):
            return dict(state)

        def for_provider(self, provider_name):
            return [dict(state)] if provider_name == state["provider_name"] else []

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", Repository())
    manager = ProviderManager()
    active = manager.register_trusted_extension("private-agent-v1", str(source_path))
    provider = manager.get_provider(active["provider"])
    state["state"] = "revoked"
    result = asyncio.run(manager.discover_from_provider(provider.provider_name))
    assert result["success"] is False
    assert provider._nads_isolated_extension is True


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
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    state = {"state": "trusted", "kind": "external_agent", "package_sha256": digest,
             "provider_name": "tamper-resistant-private-agent", "protocol": "private-protocol-r4",
             "operations": ["generation"], "metadata": {"entrypoint": "PrivateAgent"}}

    class Repository:
        def get(self, extension_id):
            return dict(state)

        def for_provider(self, provider_name):
            return [dict(state)] if provider_name == state["provider_name"] else []

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", Repository())
    manager = ProviderManager()
    manager.register_trusted_extension("tamper-resistant-agent", str(source_path))
    source_path.write_text(source + "# changed after review\n", encoding="utf-8")
    result = asyncio.run(manager.discover_from_provider(state["provider_name"]))
    assert result["success"] is False


def test_revocation_during_quota_report_blocks_modality_callbacks(monkeypatch):
    source_path = Path(__file__).resolve()
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    state = {"state": "trusted", "kind": "external_agent", "package_sha256": digest,
             "provider_name": "private-agent-protocol-r17", "protocol": "nads-agent-contract-v1",
             "operations": ["embeddings", "get_rate_limit_report"],
             "metadata": {"entrypoint": "RevokingAgent"}}

    class Repository:
        def get(self, extension_id):
            return dict(state)

        def for_provider(self, provider_name):
            return [dict(state)] if provider_name == state["provider_name"] else []

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", Repository())
    manager = ProviderManager()
    manager._record_minimal_usage = lambda *args: None
    active = manager.register_trusted_extension("private-agent-v1", str(source_path))
    provider = manager.get_provider(active["provider"])
    state["state"] = "revoked"

    with pytest.raises(ProviderExecutionNotAuthorized, match="revoked"):
        asyncio.run(manager.embed(
            provider.provider_name, "unknown-model-r55", ["input"], record_history=False,
        ))
    assert provider.provider_name == state["provider_name"]


def test_provider_activation_rejects_untrusted_or_mismatched_adapter(monkeypatch):
    digest = hashlib.sha256(Path(__file__).resolve().read_bytes()).hexdigest()

    class Repository:
        def get(self, extension_id):
            return {"state": "pending", "kind": "external_agent", "package_sha256": digest,
                    "provider_name": "private-agent-protocol-r17", "protocol": "nads-agent-contract-v1",
                    "operations": ["generation"], "metadata": {"entrypoint": "SyntheticPrivateAgent"}}

        def for_provider(self, provider_name):
            return []

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", Repository())
    manager = ProviderManager()
    try:
        manager.register_trusted_extension("pending-agent", str(Path(__file__).resolve()))
    except ValueError as error:
        assert "explicitly trusted" in str(error)
    else:
        raise AssertionError("Pending extensions must not activate.")

    class TrustedRepository(Repository):
        def get(self, extension_id):
            return {"state": "trusted", "kind": "external_agent", "package_sha256": digest,
                    "provider_name": "private-agent-protocol-r17", "protocol": "nads-agent-contract-v1",
                    "operations": ["generation"], "metadata": {}}

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", TrustedRepository())
    try:
        manager.register_trusted_extension("mismatch", str(Path(__file__).resolve()))
    except ValueError as error:
        assert "entrypoint" in str(error)
    else:
        raise AssertionError("An extension without an approved entrypoint must not activate.")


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
