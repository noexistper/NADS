from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.database.provider_connection_repository import provider_connection_repository
from app.providers import provider_manager
from app.security.api_key import require_operator


router = APIRouter(prefix="/api/v1/provider-connections", tags=["Provider Connections"])


class ProviderConnectionRequest(BaseModel):
    model_config = {"extra": "forbid"}

    provider_name: str = Field(min_length=1, max_length=100)
    display_name: str = Field(min_length=1, max_length=200)
    protocol: str = Field(min_length=1, max_length=120)
    endpoint: str = Field(min_length=1, max_length=2048)
    authentication_env: str | None = Field(default=None, max_length=128)
    settings: dict[str, Any] = Field(default_factory=dict)


def connection_state(connection):
    provider = provider_manager.get_provider(connection["provider_name"])
    if not connection["active"]:
        state = "retired"
    elif provider is None:
        state = "adapter_missing"
    elif provider.provider_protocol != connection["protocol"]:
        state = "protocol_mismatch"
    elif provider.uses_managed_connection is not True:
        state = "adapter_connection_unsupported"
    elif connection["authentication_required"] and not connection["authentication_configured"]:
        state = "authentication_missing"
    else:
        authentication = provider.authentication_status()
        if authentication in {"required", "missing", "not_configured"}:
            state = "authentication_missing"
        elif authentication == "unknown":
            state = "authentication_unknown"
        elif authentication not in {"configured", "not_required", "optional_absent", "optional_configured"}:
            state = "authentication_unknown"
        else:
            state = "adapter_configured"
    return {
        **connection, "adapter_registered": provider is not None,
        "adapter_protocol": provider.provider_protocol if provider else None,
        "state": state, "executable": state == "adapter_configured",
    }


@router.get("/", dependencies=[Depends(require_operator)])
def list_connections():
    connections = provider_connection_repository.list_all()
    return {"connections": [connection_state(item) for item in connections]}


@router.put("/{provider_name}", dependencies=[Depends(require_operator)])
def save_connection(provider_name: str, request: ProviderConnectionRequest,
                    actor: str = Depends(require_operator)):
    if request.provider_name.casefold() != provider_name.casefold():
        raise HTTPException(status_code=422, detail="Path and body provider identities must match.")
    try:
        result = provider_connection_repository.save(
            provider_name=request.provider_name, display_name=request.display_name,
            protocol=request.protocol, endpoint=request.endpoint,
            authentication_env=request.authentication_env, settings=request.settings,
            actor_id=actor,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return connection_state(result)


@router.post("/{provider_name}/refresh", dependencies=[Depends(require_operator)])
async def refresh_connection(provider_name: str):
    connection = provider_connection_repository.get(provider_name)
    if connection is None:
        raise HTTPException(status_code=404, detail="Provider connection not found.")
    result = connection_state(connection)
    provider = provider_manager.get_provider(provider_name)
    if result["executable"] and provider is not None:
        result["connectivity"] = await provider_manager.check_provider(provider_name)
        result["executable"] = bool(result["connectivity"].get("available"))
        if not result["executable"]:
            result["state"] = "unavailable"
    else:
        result["connectivity"] = {"available": False, "state": result["state"], "probed": False}
    return result


@router.delete("/{provider_name}", dependencies=[Depends(require_operator)])
def retire_connection(provider_name: str, actor: str = Depends(require_operator)):
    result = provider_connection_repository.retire(provider_name, actor)
    if result is None:
        raise HTTPException(status_code=404, detail="Provider connection not found.")
    return connection_state(result)
