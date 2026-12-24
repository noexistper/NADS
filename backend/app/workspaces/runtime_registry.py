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
    manifest_files: tuple[str, ...] = ()
    test_command: tuple[str, ...] = ()
    memory_mb: int = 256
    timeout_seconds: int = 30
    scratch_mb: int = 32


class RuntimeRegistry:
    """Resolve runtimes only to operator-configured local image digests."""

    def __init__(
        self, environment: dict[str, str] | None = None,
        trusted_extensions: list[dict] | None = None,
    ):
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
                manifest_files=("package.json", "package-lock.json", "npm-shrinkwrap.json"),
            ),
            "typescript": RuntimeSpec(
                "typescript", "NADS_WORKSPACE_NODE_IMAGE", (".ts", ".mts", ".cts"),
                (".test.ts", ".spec.ts", ".test.mts", ".spec.mts"),
                image("NADS_WORKSPACE_NODE_IMAGE"),
                manifest_files=("package.json", "package-lock.json", "npm-shrinkwrap.json"),
            ),
            "rust": RuntimeSpec(
                "rust", "NADS_WORKSPACE_RUST_IMAGE", (".rs",), (".rs",),
                image("NADS_WORKSPACE_RUST_IMAGE"),
                manifest_files=("Cargo.toml", "Cargo.lock"),
            ),
        }
        extensions = trusted_extensions or []
        for extension in extensions:
            if extension.get("kind") != "runtime" or extension.get("state") != "trusted":
                continue
            metadata = extension.get("metadata") or {}
            name = metadata.get("language")
            image_id = metadata.get("image")
            source_suffixes = metadata.get("source_suffixes")
            test_suffixes = metadata.get("test_suffixes")
            command = metadata.get("test_command")
            manifest_files = metadata.get("manifest_files", [])
            memory_mb = metadata.get("memory_mb", 256)
            timeout_seconds = metadata.get("timeout_seconds", 30)
            scratch_mb = metadata.get("scratch_mb", 32)
            if (
                not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name)
                or name in self._runtimes or not isinstance(image_id, str) or not IMAGE_ID.fullmatch(image_id)
                or not isinstance(source_suffixes, list) or not source_suffixes
                or any(not isinstance(value, str) or not re.fullmatch(r"\.[a-zA-Z0-9]{1,12}", value) for value in source_suffixes)
                or not isinstance(test_suffixes, list) or not test_suffixes
                or any(not isinstance(value, str) or not re.fullmatch(r"\.[a-zA-Z0-9.*_-]{1,24}", value) for value in test_suffixes)
                or not isinstance(command, list) or not command
                or any(not isinstance(value, str) or not value or len(value) > 128 or "\x00" in value for value in command)
                or not isinstance(manifest_files, list)
                or any(not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", value) for value in manifest_files)
                or isinstance(memory_mb, bool) or not isinstance(memory_mb, int) or not 128 <= memory_mb <= 2048
                or isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or not 15 <= timeout_seconds <= 300
                or isinstance(scratch_mb, bool) or not isinstance(scratch_mb, int) or not 16 <= scratch_mb <= 512
            ):
                continue
            self._runtimes[name] = RuntimeSpec(
                name=name, image_environment=f"trusted-extension:{extension['extension_id']}",
                source_suffixes=tuple(source_suffixes), test_suffixes=tuple(test_suffixes),
                image=image_id, manifest_files=tuple(manifest_files), test_command=tuple(command),
                memory_mb=memory_mb, timeout_seconds=timeout_seconds, scratch_mb=scratch_mb,
            )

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

    def definition(self, language: str) -> RuntimeSpec | None:
        """Return registered metadata without claiming a configured image is usable."""
        return self._runtimes.get(language.casefold())

    def names(self) -> tuple[str, ...]:
        return tuple(self._runtimes)
