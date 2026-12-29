
import base64
import asyncio
import json
import logging
import math
import hashlib
import re
from pathlib import Path
import threading
import time
import weakref
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.providers.base import BaseProvider
from app.providers.extension_sandbox import IsolatedExtensionProvider
from app.providers.local_inference_lease import LocalInferenceLease
from app.finance.cost_accounting import calculate_execution_cost
from app.intelligence.model_registry import model_registry
from app.database.financial_policy_repository import (
    FinancialPolicyError, managed_project,
    financial_policy_repository,
)
from app.database.model_selection_policy_repository import model_selection_policy_repository
from app.schemas.execution import (
    EmbeddingResult,
    ExecutionResult,
    ExecutionUsage,
    SpeechGenerationResult,
    VideoGenerationResult,
)
from app.database.connection import SessionLocal
from app.database.trusted_extension_repository import trusted_extension_repository
from app.database.execution_history_repository import (
    ExecutionHistoryRepository,
)
from app.database.usage_metering_repository import UsageMeteringRepository
from app.security.api_key import active_principal, get_current_principal_id


logger = logging.getLogger(__name__)


class ProviderExecutionNotAuthorized(PermissionError):
    http_status_code = 403


class ProviderRateLimitExceeded(ProviderExecutionNotAuthorized):
    http_status_code = 429


class ProviderManager:
    """
    Central manager for all AI providers connected to NADS.

    Handles provider registration, discovery, availability checks,
    inference execution and optional execution-history recording.
    """

    def __init__(self):
        self._providers: dict[str, BaseProvider] = {}
        self._availability: dict[str, tuple[float, bool]] = {}
        self._availability_observed_at: dict[str, str] = {}
        self._discovery: dict[str, dict[str, Any]] = {}
        self._stream_owners = {}
        self._active_streams: dict[str, BaseProvider] = {}
        self._stream_cancel_events: dict[str, asyncio.Event] = {}
        self._model_call_lock = threading.RLock()
        self._active_model_calls: dict[tuple[str, str], int] = {}
        self._models_unloading: set[tuple[str, str]] = set()
        self._queued_model_calls: dict[tuple[str, str], int] = {}
        # Keep all local inference single-flight until a higher limit is
        # explicitly authorized and verified for the active hardware profile.
        self._local_inference_gate = asyncio.Semaphore(1)
        self._provider_rate_locks: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
        self.runtime_control = None
        self._extension_bindings: dict[str, tuple[str, str, str]] = {}

    @staticmethod
    def _model_call_key(provider_name: str, model: str) -> tuple[str, str]:
        provider = provider_name.strip().casefold()
        identity = model.strip().casefold()
        prefix = f"{provider}:"
        if identity.startswith(prefix):
            identity = identity[len(prefix):]
        return provider, identity

    def _begin_model_call(self, provider_name: str, model: str) -> tuple[str, str]:
        key = self._model_call_key(provider_name, model)
        with self._model_call_lock:
            if key in self._models_unloading:
                raise RuntimeError("Model is being unloaded; retry after the provider lifecycle action completes.")
            self._active_model_calls[key] = self._active_model_calls.get(key, 0) + 1
        return key

    def _end_model_call(self, key: tuple[str, str]) -> None:
        with self._model_call_lock:
            active = self._active_model_calls.get(key, 0)
            if active <= 1:
                self._active_model_calls.pop(key, None)
            else:
                self._active_model_calls[key] = active - 1

    def model_runtime_states(self) -> list[dict[str, Any]]:
        """Return only NADS-observed active/unloading model calls, without inferring idle state."""
        with self._model_call_lock:
            keys = set(self._active_model_calls) | self._models_unloading | set(self._queued_model_calls)
            states = []
            for provider, model in sorted(keys):
                unloading = (provider, model) in self._models_unloading
                active = self._active_model_calls.get((provider, model), 0)
                queued = self._queued_model_calls.get((provider, model), 0)
                states.append({
                    "provider": provider,
                    "model_id": model,
                    "state": "unloading" if unloading else "working" if active else "queued",
                    "active_calls": active,
                    "queued_calls": queued,
                    "observed_by": "nads_provider_manager",
                })
            return states

    async def _begin_provider_call(self, provider, provider_name: str, model: str, cancel_event=None,
                                   context_tokens=2048, scope=None, operation="generation"):
        local = getattr(provider, "execution_scope", "external") == "local"
        key = self._model_call_key(provider_name, model)
        acquired = False
        host_lease = None
        rate_lock = None
        rate_lock_acquired = False
        with self._model_call_lock:
            self._queued_model_calls[key] = self._queued_model_calls.get(key, 0) + 1
        try:
            if local:
                if cancel_event is None:
                    await self._local_inference_gate.acquire()
                else:
                    while not cancel_event.is_set():
                        try:
                            await asyncio.wait_for(self._local_inference_gate.acquire(), 0.1)
                            break
                        except asyncio.TimeoutError:
                            continue
                    else:
                        raise asyncio.CancelledError
                acquired = True
                host_lease = await self._acquire_host_inference_lease(cancel_event)
            if self.runtime_control:
                await self.runtime_control.wait(provider, model, cancel_event, context_tokens)
            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError
            if self.get_provider(provider_name) is not provider:
                raise RuntimeError("Provider registration changed while waiting for resources.")
            self._verify_extension(provider)
            selection_args = {
                "provider_name": provider_name, "model_id": model,
                "execution_scope": getattr(provider, "execution_scope", "external"),
            }
            if managed_project(scope):
                selection_args["project_id"] = scope
            if model_selection_policy_repository.permission_reason(**selection_args):
                raise ProviderExecutionNotAuthorized("Execution policy changed while waiting for resources.")
            self.authorize_scope(provider, model, scope)
            contract_method = getattr(provider, "adapter_contract", None)
            if callable(contract_method) and contract_method().get("rate_limit_reporting"):
                loop = asyncio.get_running_loop()
                locks = self._provider_rate_locks.setdefault(loop, {})
                rate_lock = locks.setdefault(provider_name.casefold(), asyncio.Lock())
                await rate_lock.acquire()
                rate_lock_acquired = True
                self._verify_extension(provider)
                if self.get_provider(provider_name) is not provider:
                    raise RuntimeError("Provider registration changed while waiting for its request limit.")
                await self._admit_provider_rate_limit(provider, operation)
                if cancel_event and cancel_event.is_set():
                    raise asyncio.CancelledError
            self._begin_model_call(provider_name, model)
            return key, acquired, host_lease, rate_lock
        except BaseException:
            if host_lease is not None:
                host_lease.release()
            if acquired:
                self._local_inference_gate.release()
            if rate_lock_acquired:
                rate_lock.release()
            raise
        finally:
            with self._model_call_lock:
                queued = self._queued_model_calls[key] - 1
                if queued:
                    self._queued_model_calls[key] = queued
                else:
                    del self._queued_model_calls[key]

    @staticmethod
    async def _acquire_host_inference_lease(cancel_event=None):
        while True:
            attempt = asyncio.create_task(asyncio.to_thread(LocalInferenceLease.try_acquire))
            try:
                lease = await asyncio.shield(attempt)
            except asyncio.CancelledError:
                lease = await attempt
                if lease is not None:
                    lease.release()
                raise
            if lease is not None:
                return lease
            if cancel_event is None:
                await asyncio.sleep(0.05)
                continue
            if cancel_event.is_set():
                raise asyncio.CancelledError
            try:
                await asyncio.wait_for(cancel_event.wait(), timeout=0.05)
            except asyncio.TimeoutError:
                continue
            raise asyncio.CancelledError

    def _end_provider_call(self, admission) -> None:
        key, acquired, host_lease, rate_lock = admission
        self._end_model_call(key)
        if acquired and self.runtime_control:
            try:
                self.runtime_control.note_finished(key)
            except Exception:
                logger.warning("Runtime activity could not be recorded. Disabling idle unload in this process.")
                self.runtime_control.unload_disabled = True
        try:
            if host_lease is not None:
                host_lease.release()
        finally:
            try:
                if acquired:
                    self._local_inference_gate.release()
            finally:
                if rate_lock is not None and rate_lock.locked():
                    rate_lock.release()

    def register(self, provider: BaseProvider, *, replace: bool = False) -> None:
        name = provider.provider_name.lower().strip()

        if not name or name in {"unknown", "errors", "github"} or ":" in name:
            raise ValueError("Provider must have a valid provider_name.")

        reviewed = trusted_extension_repository.for_provider(name)
        if any(item.get("state") in {"trusted", "pending", "revoked"}
               and item.get("kind") in {"provider", "external_agent"} for item in reviewed):
            binding = self._extension_bindings.get(name)
            valid_bound_proxy = (
                type(provider) is IsolatedExtensionProvider and binding is not None
                and binding == (provider.extension_id, provider.package_digest, str(provider.source_path))
            )
            if not valid_bound_proxy:
                raise ProviderExecutionNotAuthorized(
                    "A reviewed extension identity can only be registered through the isolated worker boundary."
                )

        current = self._providers.get(name)
        if current is provider:
            return
        if current is not None and not replace:
            raise ValueError(
                f"Provider adapter '{name}' is already registered; pass replace=True to replace it explicitly."
            )

        self._providers[name] = provider
        if not (type(provider) is IsolatedExtensionProvider
                and self._extension_bindings.get(name) == (
                    provider.extension_id, provider.package_digest, str(provider.source_path),
                )):
            self._extension_bindings.pop(name, None)
        self._availability.pop(name, None)
        self._availability_observed_at.pop(name, None)
        self._discovery.pop(name, None)

    def register_trusted_extension(self, extension_id: str, package_source_path: str) -> dict[str, Any]:
        """Register only a worker proxy; extension source is never imported here."""
        manifest = trusted_extension_repository.get(extension_id)
        if manifest is None or manifest.get("state") != "trusted":
            raise ValueError("Extension is not explicitly trusted and active.")
        if manifest.get("kind") not in {"provider", "external_agent"}:
            raise ValueError("Trusted extension kind is not executable as a provider.")
        metadata = manifest.get("metadata") or {}
        entrypoint = metadata.get("entrypoint")
        if not isinstance(entrypoint, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", entrypoint):
            raise ValueError("Trusted provider metadata must identify a Python class entrypoint.")
        try:
            candidate = Path(package_source_path)
            if candidate.is_symlink():
                raise ValueError
            source_path = Path(package_source_path).resolve(strict=True)
            if not source_path.is_file() or source_path.stat().st_size > 16_777_216:
                raise ValueError
            package_digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
        except (OSError, TypeError, ValueError, RuntimeError):
            raise ValueError("Trusted extension source could not be verified.") from None
        if manifest.get("package_sha256") != package_digest:
            raise ValueError("Loaded extension package digest does not match the trusted manifest.")
        provider_name = str(manifest.get("provider_name") or "").strip().casefold()
        if not provider_name or manifest.get("protocol") is None:
            raise ValueError("Trusted provider manifest identity is incomplete.")
        proxy = IsolatedExtensionProvider(
            extension_id=extension_id, manifest=manifest, source_path=str(source_path),
            package_digest=package_digest, trust_repository=trusted_extension_repository,
        )
        previous_binding = self._extension_bindings.get(provider_name)
        self._extension_bindings[provider_name] = (extension_id, package_digest, str(source_path))
        try:
            self.register(proxy, replace=True)
        except BaseException:
            if previous_binding is None:
                self._extension_bindings.pop(provider_name, None)
            else:
                self._extension_bindings[provider_name] = previous_binding
            raise
        return {
            "extension_id": extension_id,
            "provider": provider_name,
            "state": "active",
            "protocol": proxy.provider_protocol,
            "package_sha256": package_digest,
            "operations": proxy.adapter_contract()["operations"],
        }

    def unregister(self, provider_name: str) -> bool:
        name = provider_name.lower().strip()
        self._availability.pop(name, None)
        self._availability_observed_at.pop(name, None)
        self._discovery.pop(name, None)
        self._extension_bindings.pop(name, None)
        return self._providers.pop(name, None) is not None

    def get_provider(self, provider_name: str) -> BaseProvider | None:
        return self._providers.get(provider_name.lower().strip())

    def _verify_extension(self, provider):
        reviewed = trusted_extension_repository.for_provider(provider.provider_name.casefold())
        reviewed_identity = any(item.get("state") in {"pending", "trusted", "revoked"}
                                and item.get("kind") in {"provider", "external_agent"}
                                for item in reviewed)
        extension_binding = self._extension_bindings.get(provider.provider_name.casefold())
        bound_proxy = (
            type(provider) is IsolatedExtensionProvider and extension_binding is not None
            and extension_binding == (provider.extension_id, provider.package_digest, str(provider.source_path))
            and self._providers.get(provider.provider_name.casefold()) is provider
        )
        if reviewed_identity and not bound_proxy:
            raise ProviderExecutionNotAuthorized(
                "Trusted extension identity is registered outside the isolated worker boundary."
            )
        if extension_binding is not None:
            extension_id, package_digest, source_path_value = extension_binding
            try:
                manifest = trusted_extension_repository.get(extension_id)
                source_path = Path(source_path_value)
                source_unchanged = (
                    source_path.is_file() and not source_path.is_symlink()
                    and source_path.stat().st_size <= 16_777_216
                    and hashlib.sha256(source_path.read_bytes()).hexdigest() == package_digest
                )
                still_trusted = (
                    manifest is not None and manifest.get("state") == "trusted"
                    and manifest.get("package_sha256") == package_digest
                    and source_unchanged
                )
            except Exception:
                still_trusted = False
            if not still_trusted:
                raise ProviderExecutionNotAuthorized(
                    "Trusted extension approval is missing or revoked; provider execution is denied."
                )

    def extension_trust_status(self, provider) -> dict[str, Any]:
        """Report extension execution trust without invoking adapter code."""
        if provider is None:
            return {"state": "adapter_missing", "execution_allowed": False}
        if provider.provider_name.casefold() not in self._extension_bindings:
            return {"state": "not_an_extension", "execution_allowed": True}
        try:
            self._verify_extension(provider)
        except ProviderExecutionNotAuthorized:
            return {"state": "blocked", "execution_allowed": False,
                    "reason": "Trusted extension approval or source verification failed."}
        return {"state": "trusted", "execution_allowed": True}

    def authorize_scope(self, provider, model, scope):
        owner = get_current_principal_id()
        if not active_principal(owner):
            raise ProviderExecutionNotAuthorized("This user no longer has execution access.")
        if scope is not None and (not scope or scope != scope.strip()):
            raise ProviderExecutionNotAuthorized("Invalid budget scope.")
        if managed_project(scope):
            try:
                financial_policy_repository.authorize_project(
                    project_id=scope, user_id=owner, provider=provider.provider_name,
                    model_id=model, external=provider.execution_scope != "local",
                )
            except FinancialPolicyError as error:
                raise ProviderExecutionNotAuthorized(str(error)) from error

    def _require_execution_authorization(
        self, provider, paid_execution_authorized: bool, *, model: str = "unknown",
        operation: str = "generation", budget_scope_id: str | None = None,
    ) -> None:
        self._verify_extension(provider)
        try:
            selection_args = dict(
                provider_name=getattr(provider, "provider_name", "unknown"),
                model_id=model,
                execution_scope=getattr(provider, "execution_scope", "external"),
            )
            if managed_project(budget_scope_id):
                selection_args["project_id"] = budget_scope_id
            selection_denial = model_selection_policy_repository.permission_reason(**selection_args)
        except Exception:
            selection_denial = "Saved model-selection policy could not be read."
        if selection_denial:
            self._record_execution(
                ExecutionResult(
                    success=False,
                    provider=getattr(provider, "provider_name", "unknown"),
                    model_id=model,
                    response="",
                    metadata={"selection_policy": {"allowed": False, "operation": operation}},
                    error=selection_denial,
                ),
                prompt=f"[selection policy denied] {operation} was not started.",
            )
            raise ProviderExecutionNotAuthorized(selection_denial)
        if getattr(provider, "execution_scope", "external") != "local" and not paid_execution_authorized:
            self._record_execution(
                ExecutionResult(
                    success=False,
                    provider=getattr(provider, "provider_name", "unknown"),
                    model_id=model,
                    response="",
                    metadata={
                        "authorization": {
                            "required": True,
                            "approved": False,
                            "execution_scope": getattr(provider, "execution_scope", "external"),
                            "operation": operation,
                        }
                    },
                    error="External execution denied: explicit authorization was not supplied.",
                ),
                prompt=f"[authorization denied] {operation} was not started.",
            )
            raise ProviderExecutionNotAuthorized(
                "External provider execution requires explicit per-request paid-provider authorization."
            )

    def authorize_execution(self, provider_name: str, paid_execution_authorized: bool = False) -> None:
        """Fail before any provider work unless an external call was explicitly approved."""
        provider = self.get_provider(provider_name)
        if provider is None:
            raise ValueError(f"Provider not registered: {provider_name}")
        self._require_execution_authorization(
            provider, paid_execution_authorized, operation="provider execution preflight"
        )
        if getattr(provider, "execution_scope", "external") != "local":
            self._require_paid_policy(provider, "unknown", "provider execution preflight")

    def _deny_paid_policy(self, provider, model: str, operation: str, message: str) -> None:
        self._record_execution(
            ExecutionResult(
                success=False,
                provider=getattr(provider, "provider_name", "unknown"),
                model_id=model,
                response="",
                metadata={"authorization": {"required": True, "approved": True,
                            "execution_scope": getattr(provider, "execution_scope", "external")},
                          "financial_policy": {"allowed": False, "operation": operation}},
                error=message,
            ),
            prompt=f"[financial policy denied] {operation} was not started.",
        )
        raise ProviderExecutionNotAuthorized(message)

    def _require_paid_policy(self, provider, model: str, operation: str) -> dict[str, Any]:
        try:
            policy = financial_policy_repository.get_policy()
        except Exception as error:
            self._deny_paid_policy(
                provider, model, operation,
                "Persistent financial policy could not be read; external execution is denied.",
            )
        if not policy.get("external_execution_enabled"):
            self._deny_paid_policy(
                provider, model, operation,
                "External execution is disabled by the persistent financial policy.",
            )
        if policy.get("remaining_usd", 0) <= 0:
            self._deny_paid_policy(
                provider, model, operation,
                "No external-provider spending budget remains.",
            )
        return policy

    def _reserve_paid_execution(
        self, provider, model: str, input_text: str, max_output_tokens: int,
        *, estimate_supported: bool = True, budget_scope_id: str | None = None,
        additional_budget_scope_ids: list[str] | None = None,
    ) -> str | None:
        if getattr(provider, "execution_scope", "external") == "local":
            return None
        policy = self._require_paid_policy(provider, model, "provider execution")
        priced_model = model_registry.get(model)
        if priced_model is None and ":" in model:
            priced_model = model_registry.get(model.split(":", 1)[1])
        if priced_model is None or not estimate_supported:
            reservation_amount = policy["remaining_usd"]
        else:
            input_rate = priced_model.cost_per_million_input_tokens
            output_rate = priced_model.cost_per_million_output_tokens
            if input_rate is None or output_rate is None:
                reservation_amount = policy["remaining_usd"]
            else:
                input_tokens = max(1, (len(input_text) + 3) // 4)
                output_tokens = max(1, min(max_output_tokens, 100_000))
                estimate = (input_tokens * input_rate + output_tokens * output_rate) / 1_000_000
                reservation_amount = min(policy["remaining_usd"], estimate * 2)
        try:
            return financial_policy_repository.reserve(
                provider=provider.provider_name,
                model_id=model,
                amount_usd=reservation_amount,
                project_id=budget_scope_id,
                user_id=get_current_principal_id(),
                additional_project_ids=additional_budget_scope_ids,
            )
        except FinancialPolicyError as error:
            self._deny_paid_policy(provider, model, "provider execution", str(error))

    async def _admit_provider_rate_limit(self, provider, operation: str) -> None:
        """Fail closed when a provider advertises limits but cannot prove capacity."""
        # A rate-report method is extension code too. Recheck the active
        # manifest and bound source digest immediately before entering it.
        self._verify_extension(provider)
        contract_method = getattr(provider, "adapter_contract", None)
        if not callable(contract_method) or not contract_method().get("rate_limit_reporting"):
            return
        try:
            report = await provider.get_rate_limit_report()
        except Exception as error:
            raise ProviderRateLimitExceeded(
                "Provider rate-limit state could not be verified; execution was not started."
            ) from error
        remaining = report.get("remaining_requests") if isinstance(report, dict) else None
        if isinstance(remaining, bool) or not isinstance(remaining, int) or remaining < 0:
            raise ProviderRateLimitExceeded(
                "Provider rate-limit state is unknown; execution was not started."
            )
        if remaining == 0:
            reset = report.get("reset_after_seconds")
            suffix = (
                f" Retry after {reset} seconds."
                if isinstance(reset, (int, float)) and not isinstance(reset, bool)
                and 0 < reset <= 86_400 else ""
            )
            raise ProviderRateLimitExceeded(
                f"Provider request limit is exhausted for {operation}.{suffix}"
            )

    @staticmethod
    def _settle_paid_execution(reservation_id: str | None, result) -> None:
        if reservation_id is None:
            return
        cost = result.metadata.get("cost") or {}
        basis = cost.get("basis", "unknown")
        amount = cost.get("amount")
        try:
            state = financial_policy_repository.settle(reservation_id, amount, basis)
            result.metadata["financial_policy"] = {
                "reservation_id": reservation_id,
                "reservation_status": state.get("reservation_status", "settled"),
                "budget": state,
            }
        except Exception:
            logger.exception("Failed to settle external execution cost reservation %s", reservation_id)
            result.metadata["financial_policy"] = {
                "reservation_id": reservation_id,
                "reservation_status": "settlement_error",
            }

    async def execute_operation(
        self,
        provider_name: str,
        model: str,
        operation: str,
        input_payload: dict[str, Any],
        *,
        input_schema: dict[str, Any] | None = None,
        output_schema: dict[str, Any] | None = None,
        max_output_tokens: int = 2048,
        record_history: bool = True,
        paid_execution_authorized: bool = False,
        budget_scope_id: str | None = None,
        options: dict[str, Any] | None = None,
    ) -> ExecutionResult:
        """Run an explicitly declared provider-specific operation through central gates."""
        if (not isinstance(operation, str) or not operation.strip() or len(operation) > 100
                or any(ord(character) < 33 for character in operation)):
            raise ValueError("Operation identity must be a bounded printable label.")
        if not isinstance(input_payload, dict):
            raise ValueError("Generic provider operations require a typed JSON object input.")
        if isinstance(max_output_tokens, bool) or not isinstance(max_output_tokens, int) or not 1 <= max_output_tokens <= 12000:
            raise ValueError("Generic operation output token limit must be between 1 and 12000.")
        try:
            prompt = json.dumps(input_payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        except (TypeError, ValueError, RecursionError) as error:
            raise ValueError("Generic operation input must be finite JSON data.") from error
        if len(prompt.encode("utf-8")) > 1_000_000:
            raise ValueError("Generic operation input exceeds the 1 MB limit.")
        from app.workspaces.artifact_dispatch import ArtifactDispatchService
        ArtifactDispatchService._validate_json_schema(input_payload, input_schema, "Generic operation input")
        if options is not None:
            if not isinstance(options, dict):
                raise ValueError("Generic operation options must be a JSON object.")
            try:
                options_size = len(json.dumps(options, ensure_ascii=False, allow_nan=False).encode("utf-8"))
            except (TypeError, ValueError, RecursionError) as error:
                raise ValueError("Generic operation options must contain finite JSON data.") from error
            if options_size > 65536:
                raise ValueError("Generic operation options exceed the 64 KB limit.")

        provider = self.get_provider(provider_name)
        if provider is None:
            raise ValueError(f"Provider not registered: {provider_name}")
        self._verify_extension(provider)
        contract = provider.adapter_contract()
        if operation not in contract.get("generic_operations", []):
            raise ValueError(f"Provider does not implement declared generic operation: {operation}")
        if type(provider).execute_operation is BaseProvider.execute_operation:
            raise ValueError(f"Provider does not implement generic operation dispatch: {provider_name}")
        capability = contract.get("operation_capability_requirements", {}).get(operation)
        if capability is not None:
            model_record = model_registry.get(model)
            if (model_record is None or model_record.provider.casefold() != provider_name.casefold()
                    or model_record.capabilities.model_dump().get(capability) is not True
                    or model_record.capability_evidence_status(capability, default="unknown") not in {"declared", "verified"}):
                raise ValueError("Registered model lacks current declared evidence for the requested operation.")

        self.authorize_scope(provider, model, budget_scope_id)
        self._require_execution_authorization(
            provider, paid_execution_authorized, model=model, operation=operation,
            budget_scope_id=budget_scope_id,
        )
        if getattr(provider, "execution_scope", "external") != "local":
            self._require_paid_policy(provider, model, operation)
        await self._admit_provider_rate_limit(provider, operation)
        reservation_id = self._reserve_paid_execution(
            provider, model, prompt, max_output_tokens, budget_scope_id=budget_scope_id,
        )
        started = time.perf_counter()
        raw_result: dict[str, Any] = {}
        try:
            if not await self._probe_availability(provider):
                raise ConnectionError(f"Provider unavailable: {provider_name}")
            admission = await self._begin_provider_call(
                provider, provider_name, model,
                context_tokens=max(1, len(prompt) // 4 + max_output_tokens),
                scope=budget_scope_id, operation=operation,
            )
            try:
                raw_result = await provider.execute_operation(
                    model=model, operation=operation, input_payload=input_payload,
                    max_output_tokens=max_output_tokens, options=options,
                )
            finally:
                self._end_provider_call(admission)
            if not isinstance(raw_result, dict) or "output" not in raw_result:
                raise ValueError("Provider operation returned no typed output.")
            ArtifactDispatchService._validate_json_schema(
                raw_result["output"], output_schema, "Generic operation output",
            )
            output_json = json.dumps(
                raw_result["output"], ensure_ascii=False, allow_nan=False, separators=(",", ":"),
            )
            if len(output_json.encode("utf-8")) > 10_000_000:
                raise ValueError("Provider operation output exceeds the 10 MB limit.")
            result = ExecutionResult(
                success=True, provider=provider.provider_name,
                model_id=raw_result.get("model", model), response=output_json,
                finish_reason=self._normalize_finish_reason(raw_result),
                usage=self._normalize_usage(raw_result),
                execution_time_ms=(time.perf_counter() - started) * 1000,
                metadata={
                    "operation": operation,
                    "typed_output": raw_result["output"],
                    "provider_metadata": self._sanitize_provider_report(
                        raw_result.get("provider_metadata", {}),
                    ),
                },
            )
        except Exception as error:
            result = ExecutionResult(
                success=False, provider=provider.provider_name, model_id=model,
                response="", execution_time_ms=(time.perf_counter() - started) * 1000,
                metadata={"operation": operation}, error=str(error),
            )

        self._apply_cost_metadata(result, provider, model, raw_result, paid_execution_authorized)
        if budget_scope_id:
            result.metadata["project_id"] = budget_scope_id
        self._settle_paid_execution(reservation_id, result)
        if record_history:
            self._record_execution(result=result, prompt=f"[{operation}] {prompt}")
        else:
            self._record_minimal_usage(result, operation)
        return result

    async def stream_generate(
        self,
        provider_name: str,
        model: str,
        prompt: str,
        *,
        paid_execution_authorized: bool = False,
        budget_scope_id: str | None = None,
        record_history: bool = True,
        **kwargs: Any,
    ):
        """Yield normalized start/delta/completed events for a trusted adapter stream."""
        provider = self.get_provider(provider_name)
        if provider is None:
            raise ValueError(f"Provider not registered: {provider_name}")
        contract = provider.adapter_contract()
        if not contract.get("streaming"):
            raise ValueError(f"Provider does not implement verified streaming: {provider_name}")
        self.authorize_scope(provider, model, budget_scope_id)
        self._require_execution_authorization(
            provider, paid_execution_authorized, model=model, operation="streaming generation",
            budget_scope_id=budget_scope_id,
        )
        if getattr(provider, "execution_scope", "external") != "local":
            self._require_paid_policy(provider, model, "streaming generation")
        await self._admit_provider_rate_limit(provider, "streaming generation")
        max_output_tokens = kwargs.get("max_output_tokens", 2048)
        if not isinstance(max_output_tokens, int) or isinstance(max_output_tokens, bool):
            max_output_tokens = 2048
        reservation_id = self._reserve_paid_execution(
            provider, model, prompt + "\n" + str(kwargs.get("instructions") or ""),
            max_output_tokens, budget_scope_id=budget_scope_id,
        )
        execution_id = uuid4().hex
        started = time.perf_counter()
        output = []
        output_characters = 0
        event_count = 0
        final_event = None
        result = None
        settled = False
        history_recorded = False
        model_call_admission = None
        cancel_event = asyncio.Event()
        self._stream_owners[execution_id] = get_current_principal_id()
        self._active_streams[execution_id] = provider
        self._stream_cancel_events[execution_id] = cancel_event
        try:
            yield {"type": "started", "execution_id": execution_id,
                   "provider": provider.provider_name, "model_id": model}
            if not await self._probe_availability(provider):
                raise ConnectionError(f"Provider unavailable: {provider_name}")
            model_call_admission = await self._begin_provider_call(
                provider, provider_name, model, cancel_event,
                context_tokens=max(1, len(prompt) // 4 + max_output_tokens), scope=budget_scope_id,
                operation="streaming generation",
            )
            stream = provider.stream_generate(model=model, prompt=prompt, **kwargs)
            while True:
                next_event = asyncio.create_task(anext(stream))
                cancelled = asyncio.create_task(cancel_event.wait())
                done, _ = await asyncio.wait(
                    {next_event, cancelled}, return_when=asyncio.FIRST_COMPLETED,
                )
                if cancelled in done and cancel_event.is_set():
                    next_event.cancel()
                    try:
                        await next_event
                    except BaseException:
                        pass
                    raise asyncio.CancelledError
                cancelled.cancel()
                try:
                    await cancelled
                except BaseException:
                    pass
                try:
                    event = next_event.result()
                except StopAsyncIteration:
                    break
                event_count += 1
                if event_count > 100_000:
                    raise ValueError("Provider stream exceeded the event-count limit.")
                if not isinstance(event, dict):
                    raise ValueError("Provider stream emitted a non-object event.")
                if final_event is not None:
                    raise ValueError("Provider stream emitted events after its terminal event.")
                event_type = event.get("type")
                if event_type == "delta":
                    text = event.get("text")
                    if not isinstance(text, str):
                        raise ValueError("Provider stream delta must contain text.")
                    if len(text) > 100_000 or output_characters + len(text) > 1_000_000:
                        raise ValueError("Provider stream exceeded the bounded response size.")
                    output.append(text)
                    output_characters += len(text)
                    yield {"type": "delta", "text": text, "execution_id": execution_id}
                elif event_type == "completed":
                    final_event = event
                else:
                    raise ValueError("Provider stream emitted an unsupported event type.")
            if final_event is None:
                raise ValueError("Provider stream ended without a terminal event.")
            raw_result = {
                "model": model,
                "response": "".join(output),
                "usage": self._sanitize_provider_report(final_event.get("usage", {})),
                "finish_reason": final_event.get("finish_reason"),
                "provider_metadata": self._sanitize_provider_report(
                    final_event.get("provider_metadata", {})
                ),
                "cost_usd": final_event.get("cost_usd"),
            }
            result = ExecutionResult(
                success=True, provider=provider.provider_name, model_id=model,
                response=raw_result["response"],
                finish_reason=self._normalize_finish_reason(raw_result),
                usage=self._normalize_usage(raw_result),
                execution_time_ms=(time.perf_counter() - started) * 1000,
                metadata=self._normalize_metadata(raw_result),
            )
            stream_metadata = raw_result.get("provider_metadata")
            if isinstance(stream_metadata, dict) and stream_metadata:
                result.metadata["provider_metadata"] = stream_metadata
                for source, target in (
                    ("total_duration", "total_duration_ns"),
                    ("load_duration", "load_duration_ns"),
                    ("prompt_eval_duration", "prompt_eval_duration_ns"),
                    ("eval_duration", "eval_duration_ns"),
                ):
                    if source in stream_metadata:
                        result.metadata[target] = stream_metadata[source]
            self._apply_cost_metadata(result, provider, model, raw_result, paid_execution_authorized)
            if budget_scope_id:
                result.metadata["project_id"] = budget_scope_id
            self._settle_paid_execution(reservation_id, result)
            settled = True
            if record_history:
                self._record_execution(result, prompt)
                history_recorded = True
            else:
                self._record_minimal_usage(result, "streaming_generation")
            yield {"type": "completed", "execution_id": execution_id,
                   "result": result.model_dump(mode="json")}
        except (asyncio.CancelledError, GeneratorExit):
            if contract.get("cancellation") and not cancel_event.is_set():
                try:
                    await provider.cancel_execution(execution_id)
                except Exception:
                    logger.exception("Provider-side stream cancellation failed")
            result = ExecutionResult(
                success=False, provider=provider.provider_name, model_id=model,
                response="".join(output), execution_time_ms=(time.perf_counter() - started) * 1000,
                error="Streaming request was cancelled.",
            )
            if not settled:
                self._apply_cost_metadata(result, provider, model, {}, paid_execution_authorized)
                if budget_scope_id:
                    result.metadata["project_id"] = budget_scope_id
                self._settle_paid_execution(reservation_id, result)
                settled = True
            if record_history and not history_recorded:
                self._record_execution(result, prompt)
                history_recorded = True
            elif not record_history:
                self._record_minimal_usage(result, "streaming_generation")
            raise
        except Exception as error:
            result = ExecutionResult(
                success=False, provider=provider.provider_name, model_id=model,
                response="".join(output), execution_time_ms=(time.perf_counter() - started) * 1000,
                error=f"Provider stream failed ({type(error).__name__}).",
            )
            if not settled:
                self._apply_cost_metadata(result, provider, model, {}, paid_execution_authorized)
                if budget_scope_id:
                    result.metadata["project_id"] = budget_scope_id
                self._settle_paid_execution(reservation_id, result)
                settled = True
            if record_history and not history_recorded:
                self._record_execution(result, prompt)
                history_recorded = True
            elif not record_history:
                self._record_minimal_usage(result, "streaming_generation")
            yield {"type": "failed", "execution_id": execution_id, "error": result.error}
        finally:
            if model_call_admission is not None:
                self._end_provider_call(model_call_admission)
            self._stream_owners.pop(execution_id, None)
            self._active_streams.pop(execution_id, None)
            self._stream_cancel_events.pop(execution_id, None)

    async def cancel_stream(self, execution_id: str) -> dict[str, Any]:
        provider = self._active_streams.get(execution_id)
        if self._stream_owners.get(execution_id) != get_current_principal_id():
            provider = None
        if provider is None:
            return {"execution_id": execution_id, "state": "not_active"}
        # The manager can always stop consuming and close its adapter stream.
        # Provider-side cancellation is an optional best-effort optimization.
        self._stream_cancel_events[execution_id].set()
        if provider.adapter_contract().get("cancellation"):
            try:
                await asyncio.wait_for(provider.cancel_execution(execution_id), timeout=2.0)
            except (Exception, asyncio.TimeoutError):
                logger.info("Provider-side cancellation was unavailable; closing the local stream.")
        return {"execution_id": execution_id, "state": "cancellation_requested"}

    async def provider_report(self, provider_name: str, report_type: str) -> dict[str, Any]:
        methods = {
            "resources": ("get_resource_report", "resource_reporting"),
            "usage": ("get_usage_report", "usage_reporting"),
            "pricing": ("get_pricing_report", "pricing_reporting"),
            "rate_limits": ("get_rate_limit_report", "rate_limit_reporting"),
        }
        if report_type not in methods:
            raise ValueError("Unsupported provider report type.")
        provider = self.get_provider(provider_name)
        if provider is None:
            raise ValueError(f"Provider not registered: {provider_name}")
        self._verify_extension(provider)
        method_name, capability = methods[report_type]
        if not provider.adapter_contract().get(capability):
            return {"provider": provider.provider_name, "report_type": report_type,
                    "state": "unsupported", "report": None}
        try:
            report = await getattr(provider, method_name)()
        except Exception:
            raise ValueError("Provider report could not be collected.") from None
        if not isinstance(report, dict):
            raise ValueError("Provider report must be a JSON object.")
        report = self._sanitize_provider_report(report)
        try:
            encoded_report = json.dumps(report, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError) as error:
            raise ValueError("Provider report is not valid bounded JSON.") from error
        if len(encoded_report.encode("utf-8")) > 65_536:
            raise ValueError("Provider report exceeds the 64 KB limit.")
        return {"provider": provider.provider_name, "report_type": report_type,
                "state": "reported", "report": report}

    async def unload_model(self, provider_name: str, model: str, *, idle_only=False) -> dict[str, Any]:
        provider = self.get_provider(provider_name)
        if provider is None:
            raise ValueError(f"Provider not registered: {provider_name}")
        self._verify_extension(provider)
        if not provider.adapter_contract().get("model_unloading"):
            raise ValueError("Provider does not support model unloading.")
        if not isinstance(model, str) or not model.strip() or len(model) > 512:
            raise ValueError("A bounded model identity is required for unloading.")
        key = self._model_call_key(provider_name, model)
        with self._model_call_lock:
            if self._active_model_calls.get(key, 0) or self._queued_model_calls.get(key, 0):
                raise ValueError("Cannot unload a model while NADS has an active execution for it.")
            if key in self._models_unloading:
                raise ValueError("A model unload is already in progress.")
            self._models_unloading.add(key)
        lease = None
        try:
            if provider.execution_scope == "local":
                lease = LocalInferenceLease.try_acquire()
                if not lease:
                    raise ValueError("Cannot unload during another active execution.")
            if idle_only:
                controller = self.runtime_control
                if (not controller or controller.unload_disabled or controller.jobs.active_payloads()
                        or not controller.idle(key, model) or self._queued_model_calls):
                    return {"provider": provider_name, "result": {"state": "skipped"}}
            result = await asyncio.wait_for(provider.unload_model(model.strip()), 20)
            if self.runtime_control and isinstance(result, dict) and result.get("state") in {"unloaded", "not_resident"}:
                self.runtime_control.note_finished(key, result["state"])
        finally:
            if lease:
                lease.release()
            with self._model_call_lock:
                self._models_unloading.discard(key)
        if not isinstance(result, dict):
            raise ValueError("Provider returned an invalid model-unload result.")
        serialized = json.dumps(result, ensure_ascii=False, allow_nan=False)
        if len(serialized.encode("utf-8")) > 8_192:
            raise ValueError("Provider model-unload result exceeds the response limit.")
        return {"provider": provider.provider_name, "result": self._sanitize_provider_report(result)}

    @classmethod
    def _sanitize_provider_report(cls, value: Any, depth: int = 0) -> Any:
        if depth > 8:
            raise ValueError("Provider report nesting exceeds the safe limit.")
        if value is None or isinstance(value, (bool, int)):
            return value
        if isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError("Provider report contains a non-finite number.")
            return value
        if isinstance(value, str):
            return value[:8192]
        if isinstance(value, list):
            if len(value) > 100:
                raise ValueError("Provider report contains too many list entries.")
            return [cls._sanitize_provider_report(item, depth + 1) for item in value]
        if isinstance(value, dict):
            if len(value) > 100:
                raise ValueError("Provider report contains too many object entries.")
            sanitized = {}
            for key, item in value.items():
                if not isinstance(key, str) or len(key) > 128:
                    raise ValueError("Provider report contains an invalid key.")
                normalized = key.casefold().replace("-", "_")
                secret = (
                    any(marker in normalized for marker in (
                        "api_key", "private_key", "secret", "password", "credential", "authorization",
                        "access_token", "refresh_token",
                    ))
                    or normalized in {"token", "bearer"}
                )
                sanitized[key] = "[redacted]" if secret else cls._sanitize_provider_report(item, depth + 1)
            return sanitized
        raise ValueError("Provider report contains a non-JSON value.")

    def inventory_sources(self):
        return {
            name: (getattr(provider, "inventory_kind", None)
                   or getattr(provider, "model_provider_type", None) or "unknown",
                   bool(getattr(provider, "complete_inventory", False)))
            for name, provider in self._providers.items()
        }

    def list_providers(self) -> list[dict[str, Any]]:
        return [
            provider.get_provider_info()
            for provider in self._providers.values()
        ]

    def recent_availability(self, provider_name: str) -> bool | None:
        observation = self._availability.get(provider_name.strip().lower())
        if observation is None or time.monotonic() - observation[0] >= 60:
            return None
        return observation[1]

    def availability_details(self, provider_name: str) -> dict[str, Any]:
        name = provider_name.strip().lower()
        observation = self._availability.get(name)
        if observation is None or time.monotonic() - observation[0] >= 60:
            state = "unknown"
        else:
            state = "available" if observation[1] else "unavailable"
        return {
            "state": state,
            "observed_at": self._availability_observed_at.get(name),
            "cache_ttl_seconds": 60,
        }

    async def _probe_availability(self, provider: BaseProvider) -> bool:
        self._verify_extension(provider)
        name = provider.provider_name.strip().lower()
        try:
            available = await provider.is_available()
        except Exception:
            self._availability[name] = (time.monotonic(), False)
            self._availability_observed_at[name] = datetime.now(timezone.utc).isoformat()
            raise
        self._availability[name] = (time.monotonic(), available)
        self._availability_observed_at[name] = datetime.now(timezone.utc).isoformat()
        return available

    async def check_provider(self, provider_name: str) -> dict[str, Any]:
        provider = self.get_provider(provider_name)

        if provider is None:
            return {
                "provider": provider_name,
                "registered": False,
                "available": False,
                "error": "Provider is not registered."
            }

        try:
            authentication = provider.authentication_status()
        except Exception:
            authentication = "unknown"
        try:
            availability_scope = provider.availability_scope()
        except Exception:
            availability_scope = "unknown"

        def status_payload(available: bool, error: str | None) -> dict[str, Any]:
            if authentication == "required":
                readiness = "authentication_required"
            elif availability_scope == "configuration_only":
                readiness = "connectivity_unverified"
            elif not available:
                readiness = "provider_unavailable"
            elif authentication == "unknown":
                readiness = "authentication_unknown"
            else:
                readiness = "provider_available_model_not_tested"
            return {
                "provider": provider.provider_name,
                "registered": True,
                "execution_scope": getattr(provider, "execution_scope", "unknown"),
                "adapter_contract": (
                    provider.adapter_contract()
                    if callable(getattr(provider, "adapter_contract", None))
                    else {
                        "contract_version": "unknown",
                        "protocol": "unspecified",
                        "operations": ["generation", "discovery", "connectivity"],
                    }
                ),
                "authentication_status": authentication,
                "connectivity": {
                    "state": "available" if available else "unavailable",
                    "scope": availability_scope,
                    "observed_at": self._availability_observed_at.get(
                        provider.provider_name.lower()
                    ),
                },
                "available": available,
                "execution_readiness": readiness,
                "discovery": self._discovery.get(
                    provider.provider_name.lower(),
                    {"state": "not_run", "observed_at": None, "model_count": None},
                ),
                "error": error,
            }

        try:
            available = await self._probe_availability(provider)

            return status_payload(available, None)

        except Exception as error:
            return status_payload(False, str(error))

    async def check_all_providers(self) -> list[dict[str, Any]]:
        results = []

        for name in self._providers:
            results.append(await self.check_provider(name))

        return results

    async def discover_from_provider(
        self,
        provider_name: str
    ) -> dict[str, Any]:

        provider = self.get_provider(provider_name)

        if provider is None:
            return {
                "provider": provider_name,
                "success": False,
                "models": [],
                "error": "Provider is not registered."
            }

        try:
            available = await self._probe_availability(provider)

            if not available:
                self._discovery[provider.provider_name.lower()] = {
                    "state": "failed",
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    "model_count": None,
                    "reason": "Provider unavailable during discovery.",
                }
                return {
                    "provider": provider.provider_name,
                    "success": False,
                    "models": [],
                    "error": "Provider is unavailable."
                }

            self._verify_extension(provider)
            models = await provider.discover_models()
            self._verify_extension(provider)

            self._discovery[provider.provider_name.lower()] = {
                "state": "succeeded",
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "model_count": len(models),
            }

            return {
                "provider": provider.provider_name,
                "success": True,
                "model_count": len(models),
                "models": models,
                "error": None
            }

        except Exception as error:
            self._discovery[provider.provider_name.lower()] = {
                "state": "failed",
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "model_count": None,
                "reason": str(error),
            }
            return {
                "provider": provider.provider_name,
                "success": False,
                "models": [],
                "error": str(error)
            }

    async def discover_all(self) -> dict[str, Any]:
        results = {}
        total_models = 0

        for name in self._providers:
            result = await self.discover_from_provider(name)
            results[name] = result
            total_models += len(result.get("models", []))

        return {
            "provider_count": len(self._providers),
            "total_models": total_models,
            "providers": results
        }

    def _record_execution(
        self,
        result: ExecutionResult,
        prompt: str,
    ) -> None:
        """
        Save an execution without interrupting the inference result
        if database logging fails.
        """

        db = SessionLocal()

        try:
            repository = ExecutionHistoryRepository(db)

            repository.create(
                provider=result.provider,
                model_id=result.model_id,
                principal_id=get_current_principal_id(),
                success=result.success,
                prompt=prompt,
                response=result.response or None,
                error=result.error,
                prompt_tokens=result.usage.prompt_tokens,
                completion_tokens=result.usage.completion_tokens,
                total_tokens=result.usage.total_tokens,
                execution_time_ms=result.execution_time_ms,
                finish_reason=result.finish_reason,
                execution_metadata=result.metadata,
            )

        except Exception:
            logger.exception(
                "Failed to save execution history for %s",
                result.model_id,
            )

            db.rollback()

        finally:
            db.close()

    def _record_minimal_usage(self, result, operation: str) -> None:
        """Persist accounting without request/response content when history is disabled."""
        db = SessionLocal()
        try:
            UsageMeteringRepository(db).create(
                provider=result.provider,
                model_id=result.model_id,
                operation=operation,
                principal_id=get_current_principal_id(),
                project_id=(result.metadata or {}).get("project_id"),
                success=result.success,
                usage=getattr(result, "usage", None),
                execution_time_ms=result.execution_time_ms,
                cost=(result.metadata or {}).get("cost"),
            )
        except Exception:
            logger.exception("Failed to save content-free usage accounting for %s", result.model_id)
            db.rollback()
        finally:
            db.close()

    @staticmethod
    def _apply_cost_metadata(
        result, provider, model: str, raw_result: dict[str, Any], paid_execution_authorized: bool,
    ) -> None:
        pricing_model = model_registry.get(model)
        if pricing_model is None and ":" in model:
            pricing_model = model_registry.get(model.split(":", 1)[1])
        if pricing_model is not None:
            pricing_model = pricing_model.model_dump(mode="python")
        usage = result.usage.model_dump() if getattr(result, "usage", None) is not None else {}
        result.metadata["authorization"] = {
            "required": getattr(provider, "execution_scope", "external") != "local",
            "approved": bool(paid_execution_authorized),
            "execution_scope": getattr(provider, "execution_scope", "external"),
        }
        result.metadata["cost"] = calculate_execution_cost(
            provider=provider.provider_name,
            execution_scope=getattr(provider, "execution_scope", "external"),
            usage=usage,
            pricing_model=pricing_model,
            raw_result=raw_result,
        )

    @staticmethod
    def _normalize_usage(raw_result: dict[str, Any]) -> ExecutionUsage:
        """Translate provider-specific usage fields into NADS token counts."""

        raw_usage = raw_result.get("usage")
        if not isinstance(raw_usage, dict):
            raw_usage = {}

        prompt_tokens = raw_usage.get("input_tokens")
        if prompt_tokens is None:
            prompt_tokens = raw_usage.get("prompt_tokens")
        if prompt_tokens is None:
            prompt_tokens = raw_result.get("prompt_eval_count")
        if prompt_tokens is None:
            prompt_tokens = raw_result.get("prompt_tokens")

        completion_tokens = raw_usage.get("output_tokens")
        if completion_tokens is None:
            completion_tokens = raw_usage.get("completion_tokens")
        if completion_tokens is None:
            completion_tokens = raw_result.get("eval_count")
        if completion_tokens is None:
            completion_tokens = raw_result.get("completion_tokens")

        total_tokens = raw_usage.get("total_tokens")
        if total_tokens is None:
            total_tokens = raw_result.get("total_tokens")
        if (
            total_tokens is None
            and prompt_tokens is not None
            and completion_tokens is not None
        ):
            total_tokens = prompt_tokens + completion_tokens

        return ExecutionUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )

    @staticmethod
    def _normalize_finish_reason(raw_result: dict[str, Any]) -> str | None:
        """Extract a provider finish reason when one is available."""

        finish_reason = (
            raw_result.get("finish_reason")
            or raw_result.get("done_reason")
        )
        if finish_reason:
            return str(finish_reason)

        raw_response = raw_result.get("raw_response")
        if isinstance(raw_response, dict):
            finish_reason = raw_response.get("finish_reason")
            if finish_reason:
                return str(finish_reason)

            status = raw_response.get("status")
            if status == "completed":
                return "stop"
            if status == "incomplete":
                incomplete_details = raw_response.get("incomplete_details")
                if isinstance(incomplete_details, dict):
                    reason = incomplete_details.get("reason")
                    if reason:
                        return str(reason)
                return "incomplete"

        if raw_result.get("done") is True:
            return "stop"

        return None

    @staticmethod
    def _normalize_metadata(raw_result: dict[str, Any]) -> dict[str, Any]:
        """Keep legacy Ollama timing metadata and useful provider metadata."""

        metadata = {
            "done": raw_result.get("done"),
            "total_duration_ns": raw_result.get("total_duration"),
            "load_duration_ns": raw_result.get("load_duration"),
            "prompt_eval_duration_ns": raw_result.get(
                "prompt_eval_duration"
            ),
            "eval_duration_ns": raw_result.get("eval_duration"),
        }

        raw_usage = raw_result.get("usage")
        usage_details = {}
        if isinstance(raw_usage, dict):
            usage_details = {
                key: value
                for key, value in raw_usage.items()
                if key not in {
                    "input_tokens",
                    "output_tokens",
                    "prompt_tokens",
                    "completion_tokens",
                    "total_tokens",
                }
            }

        provider_metadata = {
            key: value
            for key, value in raw_result.items()
            if key not in {
                "model",
                "response",
                "output",
                "usage",
                "prompt_eval_count",
                "eval_count",
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "done",
                "done_reason",
                "finish_reason",
                "total_duration",
                "load_duration",
                "prompt_eval_duration",
                "eval_duration",
                "raw_response",
            }
        }

        raw_response = raw_result.get("raw_response")
        if isinstance(raw_response, dict):
            for key in (
                "id",
                "status",
                "service_tier",
                "system_fingerprint",
                "incomplete_details",
            ):
                if key in raw_response:
                    provider_metadata[key] = raw_response[key]

        if usage_details:
            provider_metadata["usage_details"] = usage_details

        if provider_metadata:
            metadata["provider_metadata"] = provider_metadata

        return metadata

    async def generate(
        self,
        provider_name: str,
        model: str,
        prompt: str,
        *,
        record_history: bool = True,
        paid_execution_authorized: bool = False,
        budget_scope_id: str | None = None,
        additional_budget_scope_ids: list[str] | None = None,
        **kwargs: Any
    ) -> ExecutionResult:

        provider = self.get_provider(provider_name)

        if provider is None:
            raise ValueError(
                f"Provider not registered: {provider_name}"
            )

        image_data_urls = kwargs.get("image_data_urls")
        if image_data_urls:
            if not provider.adapter_contract().get("image_input"):
                raise ValueError("Provider adapter does not implement image input.")
            if not isinstance(image_data_urls, list) or not 1 <= len(image_data_urls) <= 8:
                raise ValueError("Image input must contain between one and eight data URLs.")
            for data_url in image_data_urls:
                if not isinstance(data_url, str) or "," not in data_url:
                    raise ValueError("Image input must be a base64 data URL.")
                header, encoded = data_url.split(",", 1)
                if header not in {"data:image/png;base64", "data:image/jpeg;base64", "data:image/webp;base64"}:
                    raise ValueError("Image input media type is unsupported.")
                if not encoded or len(encoded) > 6_666_668:
                    raise ValueError("Each image must be between one byte and 5 MB.")
                try:
                    decoded = base64.b64decode(encoded, validate=True)
                except (ValueError, TypeError) as error:
                    raise ValueError("Image input is not valid base64.") from error
                if not 1 <= len(decoded) <= 5_000_000:
                    raise ValueError("Each image must be between one byte and 5 MB.")

        if additional_budget_scope_ids is None:
            additional_budget_scope_ids = []
        if (not isinstance(additional_budget_scope_ids, list) or len(additional_budget_scope_ids) > 16
                or any(not isinstance(scope_id, str) or not scope_id or len(scope_id) > 512
                       or scope_id != scope_id.strip() for scope_id in additional_budget_scope_ids)):
            raise ValueError("Additional financial scopes must be a bounded list of nonempty identifiers.")
        additional_budget_scope_ids = list(dict.fromkeys(additional_budget_scope_ids))
        self.authorize_scope(provider, model, budget_scope_id)
        for scope_id in additional_budget_scope_ids:
            self.authorize_scope(provider, model, scope_id)
        self._require_execution_authorization(
            provider, paid_execution_authorized, model=model, operation="generation",
            budget_scope_id=budget_scope_id,
        )
        if getattr(provider, "execution_scope", "external") != "local":
            self._require_paid_policy(provider, model, "generation")
        await self._admit_provider_rate_limit(provider, "generation")
        max_output_tokens = kwargs.get("max_output_tokens", 2048)
        if not isinstance(max_output_tokens, int) or isinstance(max_output_tokens, bool):
            max_output_tokens = 2048
        prompt_for_estimate = prompt + "\n" + str(kwargs.get("instructions") or "")
        reservation_id = self._reserve_paid_execution(
            provider, model, prompt_for_estimate, max_output_tokens,
            estimate_supported=not bool(kwargs.get("image_data_urls")),
            budget_scope_id=budget_scope_id,
            additional_budget_scope_ids=additional_budget_scope_ids,
        )

        start_time = time.perf_counter()
        raw_result = {}

        try:
            available = await self._probe_availability(provider)

            if not available:
                raise ConnectionError(
                    f"Provider unavailable: {provider_name}"
                )

            model_call_admission = await self._begin_provider_call(
                provider, provider_name, model, context_tokens=max(1, len(prompt) // 4 + max_output_tokens), scope=budget_scope_id,
                operation="generation",
            )
            try:
                raw_result = await provider.generate(model=model, prompt=prompt, **kwargs)
            finally:
                self._end_provider_call(model_call_admission)

            elapsed_ms = (
                time.perf_counter() - start_time
            ) * 1000

            usage = self._normalize_usage(raw_result)

            response_text = raw_result.get("response")
            if response_text is None:
                response_text = raw_result.get("output", "")

            if response_text is None:
                response_text = ""

            result = ExecutionResult(
                success=True,
                provider=provider.provider_name,
                model_id=raw_result.get("model", model),
                response=response_text,
                finish_reason=self._normalize_finish_reason(raw_result),
                usage=usage,
                execution_time_ms=elapsed_ms,
                metadata={
                    **self._normalize_metadata(raw_result),
                    "paid_execution_authorized": bool(paid_execution_authorized),
                },
            )

        except Exception as error:
            elapsed_ms = (
                time.perf_counter() - start_time
            ) * 1000

            result = ExecutionResult(
                success=False,
                provider=provider.provider_name,
                model_id=model,
                response="",
                execution_time_ms=elapsed_ms,
                error=str(error)
            )

        self._apply_cost_metadata(result, provider, model, raw_result, paid_execution_authorized)
        if budget_scope_id:
            result.metadata["project_id"] = budget_scope_id
        self._settle_paid_execution(reservation_id, result)

        if record_history:
            self._record_execution(
                result=result,
                prompt=prompt,
            )
        else:
            self._record_minimal_usage(result, "generation")

        return result

    async def embed(
        self,
        provider_name: str,
        model: str,
        inputs: list[str],
        *,
        record_history: bool = True,
        paid_execution_authorized: bool = False,
        budget_scope_id: str | None = None,
    ) -> EmbeddingResult:
        if (
            not isinstance(inputs, list)
            or not 1 <= len(inputs) <= 20
            or any(not isinstance(item, str) or not item.strip() for item in inputs)
            or sum(len(item) for item in inputs if isinstance(item, str)) > 200_000
        ):
            raise ValueError("Embedding requests must contain 1 to 20 bounded text inputs.")
        provider = self.get_provider(provider_name)
        if provider is None:
            raise ValueError(f"Provider not registered: {provider_name}")
        if type(provider).embed is BaseProvider.embed:
            raise ValueError(
                f"Provider does not support embeddings: {provider_name}"
            )

        self.authorize_scope(provider, model, budget_scope_id)
        self._require_execution_authorization(
            provider, paid_execution_authorized, model=model, operation="embedding",
            budget_scope_id=budget_scope_id,
        )
        if getattr(provider, "execution_scope", "external") != "local":
            self._require_paid_policy(provider, model, "embedding")
        await self._admit_provider_rate_limit(provider, "embedding")
        reservation_id = self._reserve_paid_execution(
            provider, model, " ".join(inputs), 0, budget_scope_id=budget_scope_id,
        )

        start_time = time.perf_counter()
        raw_result = {}
        try:
            if not await self._probe_availability(provider):
                raise ConnectionError(f"Provider unavailable: {provider_name}")

            model_call_admission = await self._begin_provider_call(
                provider, provider_name, model, scope=budget_scope_id, operation="embedding",
            )
            try:
                raw_result = await provider.embed(model=model, inputs=inputs)
            finally:
                self._end_provider_call(model_call_admission)
            vectors = self._normalize_embeddings(raw_result.get("embeddings"))
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            usage = self._normalize_usage(raw_result)
            metadata = {
                "embedding_count": len(vectors),
                "authorization": {
                    "required": getattr(provider, "execution_scope", "external") != "local",
                    "approved": bool(paid_execution_authorized),
                    "execution_scope": getattr(provider, "execution_scope", "external"),
                },
                "provider_metadata": (
                    raw_result.get("provider_metadata")
                    if isinstance(raw_result.get("provider_metadata"), dict)
                    else {}
                ),
            }
            result = EmbeddingResult(
                success=True,
                provider=provider.provider_name,
                model_id=raw_result.get("model", model),
                embeddings=vectors,
                dimensions=len(vectors[0]),
                usage=usage,
                execution_time_ms=elapsed_ms,
                metadata=metadata,
            )
        except Exception as error:
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            result = EmbeddingResult(
                success=False,
                provider=provider.provider_name,
                model_id=model,
                execution_time_ms=elapsed_ms,
                error=str(error),
            )

        self._apply_cost_metadata(result, provider, model, raw_result, paid_execution_authorized)
        if budget_scope_id:
            result.metadata["project_id"] = budget_scope_id
        self._settle_paid_execution(reservation_id, result)

        if record_history:
            summary = ExecutionResult(
                success=result.success,
                provider=result.provider,
                model_id=result.model_id,
                response=(
                    f"Generated {len(result.embeddings)} embedding(s) with "
                    f"dimension {result.dimensions}."
                    if result.success else ""
                ),
                usage=result.usage,
                execution_time_ms=result.execution_time_ms,
                metadata=result.metadata,
                error=result.error,
            )
            self._record_execution(
                result=summary,
                prompt=f"Embedding request with {len(inputs)} input(s).",
            )
        else:
            self._record_minimal_usage(result, "embedding")
        return result

    async def transcribe_audio(
        self,
        provider_name: str,
        model: str,
        audio: bytes,
        mime_type: str,
        *,
        language: str | None = None,
        record_history: bool = True,
        paid_execution_authorized: bool = False,
        budget_scope_id: str | None = None,
    ) -> ExecutionResult:
        supported_mime_types = {
            "audio/flac",
            "audio/mp4",
            "audio/mpeg",
            "audio/ogg",
            "audio/wav",
            "audio/webm",
        }
        if not isinstance(audio, bytes) or not 1 <= len(audio) <= 5_000_000:
            raise ValueError("Audio data must be between 1 byte and 5 MB.")
        if mime_type not in supported_mime_types:
            raise ValueError("Unsupported audio MIME type.")

        provider = self.get_provider(provider_name)
        if provider is None:
            raise ValueError(f"Provider not registered: {provider_name}")
        if type(provider).transcribe_audio is BaseProvider.transcribe_audio:
            raise ValueError(
                f"Provider does not support audio transcription: {provider_name}"
            )

        self.authorize_scope(provider, model, budget_scope_id)
        self._require_execution_authorization(
            provider, paid_execution_authorized, model=model, operation="audio transcription",
            budget_scope_id=budget_scope_id,
        )
        if getattr(provider, "execution_scope", "external") != "local":
            self._require_paid_policy(provider, model, "audio transcription")
        await self._admit_provider_rate_limit(provider, "audio transcription")
        reservation_id = self._reserve_paid_execution(
            provider, model, "", 0, estimate_supported=False, budget_scope_id=budget_scope_id,
        )

        start_time = time.perf_counter()
        raw_result = {}
        try:
            if not await self._probe_availability(provider):
                raise ConnectionError(f"Provider unavailable: {provider_name}")

            model_call_admission = await self._begin_provider_call(
                provider, provider_name, model, scope=budget_scope_id, operation="audio transcription",
            )
            try:
                raw_result = await provider.transcribe_audio(
                    model=model,
                    audio=audio,
                    mime_type=mime_type,
                    language=language,
                )
            finally:
                self._end_provider_call(model_call_admission)
            response_text = raw_result.get("response", raw_result.get("output", ""))
            if not isinstance(response_text, str):
                raise ValueError("Provider returned an invalid transcription.")
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            result = ExecutionResult(
                success=True,
                provider=provider.provider_name,
                model_id=raw_result.get("model", model),
                response=response_text,
                finish_reason=self._normalize_finish_reason(raw_result),
                usage=self._normalize_usage(raw_result),
                execution_time_ms=elapsed_ms,
                metadata={
                    **self._normalize_metadata(raw_result),
                    "authorization": {
                        "required": getattr(provider, "execution_scope", "external") != "local",
                        "approved": bool(paid_execution_authorized),
                        "execution_scope": getattr(provider, "execution_scope", "external"),
                    },
                },
            )
        except Exception as error:
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            result = ExecutionResult(
                success=False,
                provider=provider.provider_name,
                model_id=model,
                response="",
                execution_time_ms=elapsed_ms,
                error=str(error),
            )

        self._apply_cost_metadata(result, provider, model, raw_result, paid_execution_authorized)
        if budget_scope_id:
            result.metadata["project_id"] = budget_scope_id
        self._settle_paid_execution(reservation_id, result)

        if record_history:
            self._record_execution(
                result=result,
                prompt=(
                    f"Audio transcription request ({mime_type}, "
                    f"{len(audio)} bytes)."
                ),
            )
        else:
            self._record_minimal_usage(result, "audio_transcription")
        return result

    async def synthesize_speech(
        self,
        provider_name: str,
        model: str,
        text: str,
        voice: str,
        response_format: str = "mp3",
        *,
        record_history: bool = True,
        paid_execution_authorized: bool = False,
        budget_scope_id: str | None = None,
    ) -> SpeechGenerationResult:
        supported_formats = {"aac", "flac", "mp3", "opus", "pcm", "wav"}
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 10_000:
            raise ValueError("Speech text must contain 1 to 10,000 characters.")
        if not isinstance(voice, str) or not 1 <= len(voice.strip()) <= 128:
            raise ValueError("Voice must contain 1 to 128 characters.")
        if response_format not in supported_formats:
            raise ValueError("Unsupported speech response format.")

        provider = self.get_provider(provider_name)
        if provider is None:
            raise ValueError(f"Provider not registered: {provider_name}")
        if type(provider).synthesize_speech is BaseProvider.synthesize_speech:
            raise ValueError(
                f"Provider does not support speech generation: {provider_name}"
            )

        self.authorize_scope(provider, model, budget_scope_id)
        self._require_execution_authorization(
            provider, paid_execution_authorized, model=model, operation="speech generation",
            budget_scope_id=budget_scope_id,
        )
        if getattr(provider, "execution_scope", "external") != "local":
            self._require_paid_policy(provider, model, "speech generation")
        await self._admit_provider_rate_limit(provider, "speech generation")
        reservation_id = self._reserve_paid_execution(
            provider, model, text, 0, estimate_supported=False, budget_scope_id=budget_scope_id,
        )

        start_time = time.perf_counter()
        raw_result = {}
        try:
            if not await self._probe_availability(provider):
                raise ConnectionError(f"Provider unavailable: {provider_name}")

            model_call_admission = await self._begin_provider_call(
                provider, provider_name, model, scope=budget_scope_id, operation="speech generation",
            )
            try:
                raw_result = await provider.synthesize_speech(
                    model=model,
                    text=text,
                    voice=voice,
                    response_format=response_format,
                )
            finally:
                self._end_provider_call(model_call_admission)
            audio = raw_result.get("audio")
            mime_type = raw_result.get("mime_type")
            if not isinstance(audio, bytes) or not 1 <= len(audio) <= 10_000_000:
                raise ValueError("Provider returned invalid or oversized audio data.")
            if not isinstance(mime_type, str) or not mime_type.startswith("audio/"):
                raise ValueError("Provider returned an invalid audio MIME type.")
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            result = SpeechGenerationResult(
                success=True, usage=self._normalize_usage(raw_result),
                provider=provider.provider_name,
                model_id=raw_result.get("model", model),
                audio_base64=base64.b64encode(audio).decode("ascii"),
                mime_type=mime_type,
                audio_bytes=len(audio),
                execution_time_ms=elapsed_ms,
                metadata={
                    "authorization": {
                        "required": getattr(provider, "execution_scope", "external") != "local",
                        "approved": bool(paid_execution_authorized),
                        "execution_scope": getattr(provider, "execution_scope", "external"),
                    },
                    "provider_metadata": (
                        raw_result.get("provider_metadata")
                        if isinstance(raw_result.get("provider_metadata"), dict)
                        else {}
                    ),
                },
            )
        except Exception as error:
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            result = SpeechGenerationResult(
                success=False,
                provider=provider.provider_name,
                model_id=model,
                execution_time_ms=elapsed_ms,
                error=str(error),
            )

        self._apply_cost_metadata(result, provider, model, raw_result, paid_execution_authorized)
        if budget_scope_id:
            result.metadata["project_id"] = budget_scope_id
        self._settle_paid_execution(reservation_id, result)

        if record_history:
            summary = ExecutionResult(
                success=result.success,
                provider=result.provider,
                model_id=result.model_id,
                usage=result.usage,
                response=(
                    f"Generated speech audio ({result.mime_type}, "
                    f"{result.audio_bytes} bytes)."
                    if result.success else ""
                ),
                execution_time_ms=result.execution_time_ms,
                metadata=result.metadata,
                error=result.error,
            )
            self._record_execution(result=summary, prompt=text)
        else:
            self._record_minimal_usage(result, "speech_generation")
        return result

    async def generate_video(
        self,
        provider_name: str,
        model: str,
        prompt: str,
        *,
        negative_prompt: list[str] | None = None,
        num_frames: int = 17,
        num_inference_steps: int = 30,
        guidance_scale: float = 5.0,
        seed: int | None = None,
        record_history: bool = True,
        paid_execution_authorized: bool = False,
        budget_scope_id: str | None = None,
    ) -> VideoGenerationResult:
        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 10_000:
            raise ValueError("Video prompt must contain 1 to 10,000 characters.")
        if (
            not isinstance(num_frames, int)
            or isinstance(num_frames, bool)
            or not 1 <= num_frames <= 81
        ):
            raise ValueError("num_frames must be between 1 and 81.")
        if (
            not isinstance(num_inference_steps, int)
            or isinstance(num_inference_steps, bool)
            or not 1 <= num_inference_steps <= 50
        ):
            raise ValueError("num_inference_steps must be between 1 and 50.")
        if (
            isinstance(guidance_scale, bool)
            or not isinstance(guidance_scale, (int, float))
            or not math.isfinite(guidance_scale)
            or not 0 <= guidance_scale <= 20
        ):
            raise ValueError("guidance_scale must be between 0 and 20.")
        if seed is not None and (
            not isinstance(seed, int)
            or isinstance(seed, bool)
            or not 0 <= seed <= 2_147_483_647
        ):
            raise ValueError("seed must be between 0 and 2147483647.")
        if negative_prompt is not None and (
            not isinstance(negative_prompt, list)
            or len(negative_prompt) > 5
            or any(
                not isinstance(item, str)
                or not 1 <= len(item.strip()) <= 1000
                for item in negative_prompt
            )
        ):
            raise ValueError("negative_prompt must contain up to five bounded strings.")

        provider = self.get_provider(provider_name)
        if provider is None:
            raise ValueError(f"Provider not registered: {provider_name}")
        self.authorize_scope(provider, model, budget_scope_id)
        self._require_execution_authorization(
            provider, paid_execution_authorized, model=model, operation="video generation",
            budget_scope_id=budget_scope_id,
        )
        if type(provider).generate_video is BaseProvider.generate_video:
            raise ValueError(f"Provider does not support video generation: {provider_name}")
        if getattr(provider, "execution_scope", "external") != "local":
            self._require_paid_policy(provider, model, "video generation")
        await self._admit_provider_rate_limit(provider, "video generation")
        reservation_id = self._reserve_paid_execution(
            provider, model, prompt, 0, estimate_supported=False, budget_scope_id=budget_scope_id,
        )

        start_time = time.perf_counter()
        raw_result = {}
        try:
            if not await self._probe_availability(provider):
                raise ConnectionError(f"Provider unavailable: {provider_name}")

            model_call_admission = await self._begin_provider_call(
                provider, provider_name, model, scope=budget_scope_id, operation="video generation",
            )
            try:
                raw_result = await provider.generate_video(
                    model=model,
                    prompt=prompt,
                    negative_prompt=negative_prompt,
                    num_frames=num_frames,
                    num_inference_steps=num_inference_steps,
                    guidance_scale=guidance_scale,
                    seed=seed,
                )
            finally:
                self._end_provider_call(model_call_admission)
            video = raw_result.get("video")
            mime_type = raw_result.get("mime_type")
            if not isinstance(video, bytes) or not 1 <= len(video) <= 20_000_000:
                raise ValueError("Provider returned invalid or oversized video data.")
            if not isinstance(mime_type, str) or not mime_type.startswith("video/"):
                raise ValueError("Provider returned an invalid video MIME type.")
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            result = VideoGenerationResult(
                success=True, usage=self._normalize_usage(raw_result),
                provider=provider.provider_name,
                model_id=raw_result.get("model", model),
                video_base64=base64.b64encode(video).decode("ascii"),
                mime_type=mime_type,
                video_bytes=len(video),
                execution_time_ms=elapsed_ms,
                metadata={
                    "authorization": {
                        "required": getattr(provider, "execution_scope", "external") != "local",
                        "approved": bool(paid_execution_authorized),
                        "execution_scope": getattr(provider, "execution_scope", "external"),
                    },
                    "provider_metadata": (
                        raw_result.get("provider_metadata")
                        if isinstance(raw_result.get("provider_metadata"), dict)
                        else {}
                    ),
                },
            )
        except Exception as error:
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            result = VideoGenerationResult(
                success=False,
                provider=provider.provider_name,
                model_id=model,
                execution_time_ms=elapsed_ms,
                error=str(error),
            )

        self._apply_cost_metadata(result, provider, model, raw_result, paid_execution_authorized)
        if budget_scope_id:
            result.metadata["project_id"] = budget_scope_id
        self._settle_paid_execution(reservation_id, result)

        if record_history:
            summary = ExecutionResult(
                success=result.success,
                provider=result.provider,
                model_id=result.model_id,
                usage=result.usage,
                response=(
                    f"Generated video ({result.mime_type}, "
                    f"{result.video_bytes} bytes)."
                    if result.success else ""
                ),
                execution_time_ms=result.execution_time_ms,
                metadata=result.metadata,
                error=result.error,
            )
            self._record_execution(result=summary, prompt=prompt)
        else:
            self._record_minimal_usage(result, "video_generation")
        return result

    @staticmethod
    def _normalize_embeddings(raw_embeddings: Any) -> list[list[float]]:
        if not isinstance(raw_embeddings, list) or not 1 <= len(raw_embeddings) <= 20:
            raise ValueError("Provider returned an invalid embedding count.")
        vectors: list[list[float]] = []
        dimensions = None
        for vector in raw_embeddings:
            if not isinstance(vector, list) or not 1 <= len(vector) <= 8192:
                raise ValueError("Provider returned an invalid embedding vector.")
            if dimensions is None:
                dimensions = len(vector)
            elif len(vector) != dimensions:
                raise ValueError("Provider returned inconsistent embedding dimensions.")

            normalized = []
            for value in vector:
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                ):
                    raise ValueError("Provider returned a non-numeric embedding value.")
                normalized.append(float(value))
            vectors.append(normalized)
        return vectors


provider_manager = ProviderManager()
