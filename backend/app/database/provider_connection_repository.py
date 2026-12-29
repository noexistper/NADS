import os
import re
import json

from sqlalchemy import select

from app.database.connection import SessionLocal, create_database
from app.database.models.provider_connection import ProviderConnection
from app.security.custom_endpoint import validate_custom_api_endpoint


class ProviderConnectionRepository:
    def __init__(self, sessions=SessionLocal, initializer=create_database):
        self.sessions = sessions
        self.initializer = initializer
        self._initialized = False

    def _ensure(self):
        if not self._initialized:
            self.initializer()
            self._initialized = True

    @staticmethod
    def _validate(provider_name, protocol, authentication_env, settings):
        if not isinstance(provider_name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}", provider_name):
            raise ValueError("Provider identity must be a bounded protocol-neutral label.")
        if not isinstance(protocol, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:/+-]{0,119}", protocol):
            raise ValueError("Provider protocol must be a bounded identifier.")
        if authentication_env is not None and (
            not isinstance(authentication_env, str)
            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", authentication_env)
        ):
            raise ValueError("Authentication must reference a valid environment variable name.")
        if not isinstance(settings, dict):
            raise ValueError("Provider settings must be a JSON object.")
        try:
            encoded_settings = json.dumps(settings, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError, RecursionError) as error:
            raise ValueError("Provider settings must contain finite JSON values.") from error
        if len(encoded_settings) > 65536:
            raise ValueError("Provider settings exceed the 64 KB limit.")
        def reject_credentials(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    normalized = str(key).casefold().replace("-", "_")
                    if normalized in {"api_key", "apikey", "access_token", "auth_token", "authorization", "credential", "password", "secret", "token"}:
                        raise ValueError("Credential values must be referenced through a process environment variable.")
                    reject_credentials(item)
            elif isinstance(value, list):
                for item in value:
                    reject_credentials(item)
        reject_credentials(settings)

    @staticmethod
    def _serialize(row):
        return {
            "provider_name": row.provider_name, "display_name": row.display_name,
            "protocol": row.protocol, "endpoint": row.endpoint,
            "authentication_env": row.authentication_env,
            "authentication_configured": bool(row.authentication_env and os.getenv(row.authentication_env)),
            "authentication_required": bool(row.authentication_env),
            "settings": row.settings, "active": row.active,
            "updated_by": row.updated_by, "updated_at": row.updated_at.isoformat(),
        }

    def save(self, *, provider_name, display_name, protocol, endpoint, authentication_env=None,
             settings=None, actor_id):
        self._validate(provider_name, protocol, authentication_env, settings or {})
        if not isinstance(display_name, str) or not display_name.strip() or len(display_name) > 200:
            raise ValueError("Provider display name must contain 1 to 200 characters.")
        endpoint = validate_custom_api_endpoint(endpoint)
        self._ensure()
        with self.sessions() as db:
            row = db.get(ProviderConnection, provider_name.casefold())
            if row is None:
                row = ProviderConnection(provider_name=provider_name.casefold())
                db.add(row)
            row.display_name = display_name.strip()
            row.protocol = protocol
            row.endpoint = endpoint
            row.authentication_env = authentication_env
            row.settings = settings or {}
            row.active = True
            row.updated_by = actor_id
            db.commit()
            db.refresh(row)
            return self._serialize(row)

    def get(self, provider_name):
        self._ensure()
        with self.sessions() as db:
            row = db.get(ProviderConnection, provider_name.casefold())
            return self._serialize(row) if row else None

    def resolve(self, provider_name):
        """Internal adapter settings, including only the referenced process credential."""
        self._ensure()
        with self.sessions() as db:
            row = db.get(ProviderConnection, provider_name.casefold())
            if row is None or not row.active:
                return None
            return {
                "provider_name": row.provider_name, "protocol": row.protocol,
                "endpoint": row.endpoint, "settings": row.settings,
                "authentication_required": bool(row.authentication_env),
                "credential": os.getenv(row.authentication_env) if row.authentication_env else None,
            }

    def list_all(self, include_inactive=True):
        self._ensure()
        with self.sessions() as db:
            statement = select(ProviderConnection).order_by(ProviderConnection.provider_name)
            if not include_inactive:
                statement = statement.where(ProviderConnection.active.is_(True))
            return [self._serialize(row) for row in db.scalars(statement).all()]

    def retire(self, provider_name, actor_id):
        self._ensure()
        with self.sessions() as db:
            row = db.get(ProviderConnection, provider_name.casefold())
            if row is None:
                return None
            row.active = False
            row.updated_by = actor_id
            db.commit()
            db.refresh(row)
            return self._serialize(row)


provider_connection_repository = ProviderConnectionRepository()
