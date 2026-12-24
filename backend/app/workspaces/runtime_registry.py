"""Digest-pinned isolated runtimes supported by workspace validation."""

from dataclasses import dataclass
import json
import os
import re
from pathlib import Path


IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")


@dataclass(frozen=True)
class RuntimeSpec:
    name: str
    image_environment: str
    source_suffixes: tuple[str, ...]
    test_suffixes: tuple[str, ...]
    image: str | None = None


class RuntimeRegistry:
    """Resolve runtimes only to operator-configured local image digests."""

    def __init__(self, environment: dict[str, str] | None = None):
        env = os.environ if environment is None else environment
        configured = {}
        if environment is None:
            local_config = Path(__file__).resolve().parents[2] / "runtime-images.local.json"
            if local_config.exists():
                try:
                    loaded = json.loads(local_config.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        configured = loaded
                except (OSError, json.JSONDecodeError):
                    configured = {}

        def image(variable: str) -> str | None:
            return env.get(variable) or configured.get(variable)

        self._runtimes = {
            "python": RuntimeSpec(
                "python", "NADS_WORKSPACE_TEST_IMAGE", (".py",), (".py",),
                image("NADS_WORKSPACE_TEST_IMAGE"),
            ),
            "javascript": RuntimeSpec(
                "javascript", "NADS_WORKSPACE_NODE_IMAGE", (".js", ".mjs", ".cjs"),
                (".test.js", ".spec.js", ".test.mjs", ".spec.mjs"),
                image("NADS_WORKSPACE_NODE_IMAGE"),
            ),
            "typescript": RuntimeSpec(
                "typescript", "NADS_WORKSPACE_NODE_IMAGE", (".ts", ".mts", ".cts"),
                (".test.ts", ".spec.ts", ".test.mts", ".spec.mts"),
                image("NADS_WORKSPACE_NODE_IMAGE"),
            ),
            "rust": RuntimeSpec(
                "rust", "NADS_WORKSPACE_RUST_IMAGE", (".rs",), (".rs",),
                image("NADS_WORKSPACE_RUST_IMAGE"),
            ),
        }

    def resolve(self, language: str) -> RuntimeSpec:
        runtime = self._runtimes.get(language.casefold())
        if runtime is None:
            raise ValueError("Unsupported isolated workspace runtime.")
        if not runtime.image or not IMAGE_ID.fullmatch(runtime.image):
            raise RuntimeError(
                f"Configure a preloaded digest-pinned image with {runtime.image_environment} "
                "to enable this isolated runtime."
            )
        return runtime

    def names(self) -> tuple[str, ...]:
        return tuple(self._runtimes)
