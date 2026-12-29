import json
import hashlib
import difflib
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4


WORKSPACE_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$", re.IGNORECASE)
WINDOWS_RESERVED_NAME_PATTERN = re.compile(
    r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?$",
    re.IGNORECASE,
)
MAX_WORKSPACE_FILE_BYTES = 1_000_000
MAX_CHECKPOINT_FILES = 100
MAX_CHECKPOINT_BYTES = 5_000_000


class WorkspaceNotFoundError(LookupError):
    pass


class WorkspaceConflictError(RuntimeError):
    pass


class WorkspaceService:
    """Create and inspect isolated local project workspace directories."""

    def __init__(self, root: Path | str | None = None):
        configured_root = os.getenv("NADS_WORKSPACE_ROOT", "").strip()
        self.root = Path(root) if root is not None else (
            Path(configured_root).expanduser()
            if configured_root else Path(__file__).resolve().parents[2] / "workspaces"
        )
        self.root = self.root.resolve()
        self._lock = RLock()

    def create(
        self, name: str, description: str = "", *, owner_id: str | None = None,
    ) -> dict[str, Any]:
        normalized_name = name.strip()
        if not normalized_name:
            raise ValueError("Workspace name must not be empty.")

        self.root.mkdir(parents=True, exist_ok=True)
        workspace_id = uuid4().hex
        destination = self.root / workspace_id
        created_at = datetime.now(timezone.utc).isoformat()
        metadata = {
            "workspace_id": workspace_id,
            "name": normalized_name,
            "description": description.strip(),
            "status": "initialized",
            "created_at": created_at,
            "owner_id": owner_id,
        }

        with tempfile.TemporaryDirectory(
            prefix=".creating-",
            dir=self.root,
        ) as temporary_directory:
            staging_directory = Path(temporary_directory)
            metadata_directory = staging_directory / ".nads"
            metadata_directory.mkdir()

            readme = (
                f"# {normalized_name}\n\n"
                f"{description.strip()}\n\n"
                "## Workspace status\n\n"
                "Initialized by NADS. No project code has been generated yet.\n"
            )
            (staging_directory / "README.md").write_text(
                readme,
                encoding="utf-8",
                newline="\n",
            )
            (metadata_directory / "workspace.json").write_text(
                json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            staging_directory.rename(destination)

        return self.get(workspace_id)

    def create_project_proposal(
        self,
        name: str,
        description: str,
        plan: str,
        files: list[tuple[str, str]],
        provider: str,
        model: str,
        owner_id: str | None = None,
    ) -> dict[str, Any]:
        """Publish a new workspace only after its plan and proposals are saved."""
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".generating-", dir=self.root) as staging:
            draft = WorkspaceService(staging)
            workspace = draft.create(name, description, owner_id=owner_id)
            workspace_id = workspace["workspace_id"]
            project_path = draft._workspace_directory(workspace_id)
            seen = {("readme.md",)}
            for path, _ in files:
                normalized = draft._safe_file_path(project_path, path)
                parts = tuple(part.casefold() for part in normalized.relative_to(project_path).parts)
                if any(
                    parts[:len(previous)] == previous or previous[:len(parts)] == parts
                    for previous in seen
                ):
                    raise ValueError("Project proposal contains conflicting paths or uses README.md.")
                seen.add(parts)

            saved_plan = draft.save_plan(workspace_id, plan, provider, model)
            proposals = [
                draft.propose_file_change(
                    workspace_id, path, content,
                    generator={"provider": provider, "model": model},
                )
                for path, content in files
            ]
            project_path.rename(self.root / workspace_id)
        return {
            "workspace": self.get(workspace_id),
            "plan": saved_plan,
            "proposals": proposals,
        }

    def list_all(self) -> list[dict[str, Any]]:
        if not self.root.exists():
            return []

        workspaces = []
        for candidate in self.root.iterdir():
            if not WORKSPACE_ID_PATTERN.fullmatch(candidate.name):
                continue
            try:
                workspaces.append(self.get(candidate.name))
            except (OSError, TypeError, ValueError, WorkspaceNotFoundError):
                continue

        return sorted(
            workspaces,
            key=lambda workspace: workspace["created_at"],
            reverse=True,
        )

    def owner_id(self, workspace_id: str) -> str | None:
        """Return the private owner key without exposing it in workspace responses."""
        workspace_path = self._workspace_directory(workspace_id)
        metadata_path = workspace_path / ".nads" / "workspace.json"
        if metadata_path.is_symlink() or not metadata_path.is_file():
            raise WorkspaceNotFoundError(workspace_id)
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not isinstance(metadata, dict) or metadata.get("workspace_id") != workspace_id:
            raise ValueError("Workspace metadata ID does not match its directory.")
        owner_id = metadata.get("owner_id")
        return owner_id if isinstance(owner_id, str) else None

    def list_for_owner(self, owner_id: str | None) -> list[dict[str, Any]]:
        """List only workspaces with an exact owner; admins handle ownerless recovery."""
        return [
            workspace for workspace in self.list_all()
            if owner_id is not None and self.owner_id(workspace["workspace_id"]) == owner_id
        ]

    def get(self, workspace_id: str) -> dict[str, Any]:
        if not WORKSPACE_ID_PATTERN.fullmatch(workspace_id):
            raise WorkspaceNotFoundError(workspace_id)

        workspace_path = self._workspace_directory(workspace_id)
        metadata_path = workspace_path / ".nads" / "workspace.json"
        if metadata_path.is_symlink() or not metadata_path.is_file():
            raise WorkspaceNotFoundError(workspace_id)

        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if (
            not isinstance(metadata, dict)
            or metadata.get("workspace_id") != workspace_id
            or not isinstance(metadata.get("name"), str)
            or not isinstance(metadata.get("created_at"), str)
        ):
            raise ValueError("Workspace metadata ID does not match its directory.")

        return self._serialize(metadata, self._list_plans(workspace_path))

    def save_plan(
        self,
        workspace_id: str,
        contents: str,
        provider: str,
        model: str,
    ) -> dict[str, Any]:
        if not contents.strip():
            raise ValueError("Architecture plan must not be empty.")

        workspace_path = self._workspace_directory(workspace_id)
        metadata_directory = workspace_path / ".nads"
        plans_directory = metadata_directory / "plans"
        if metadata_directory.is_symlink() or not metadata_directory.is_dir():
            raise WorkspaceNotFoundError(workspace_id)
        if plans_directory.is_symlink():
            raise ValueError("Workspace plan directory must not be a symlink.")
        plans_directory.mkdir(exist_ok=True)

        plan_id = uuid4().hex
        created_at = datetime.now(timezone.utc).isoformat()
        plan_path = plans_directory / f"{plan_id}.md"
        document = (
            "# Architecture Plan\n\n"
            f"- Created: {created_at}\n"
            f"- Provider: {provider}\n"
            f"- Model: {model}\n\n"
            "---\n\n"
            f"{contents.rstrip()}\n"
        )
        with plan_path.open("x", encoding="utf-8", newline="\n") as file:
            file.write(document)

        return {
            "plan_id": plan_id,
            "workspace_id": workspace_id,
            "provider": provider,
            "model": model,
            "created_at": created_at,
            "path": f"{workspace_id}/.nads/plans/{plan_id}.md",
        }

    def get_plan(self, workspace_id: str, plan_id: str) -> dict[str, Any]:
        if not WORKSPACE_ID_PATTERN.fullmatch(plan_id):
            raise WorkspaceNotFoundError(plan_id)

        workspace_path = self._workspace_directory(workspace_id)
        plan_path = workspace_path / ".nads" / "plans" / f"{plan_id}.md"
        if plan_path.is_symlink() or not plan_path.is_file():
            raise WorkspaceNotFoundError(plan_id)

        resolved_plan_path = plan_path.resolve()
        if not resolved_plan_path.is_relative_to(workspace_path):
            raise WorkspaceNotFoundError(plan_id)

        return {
            "plan_id": plan_id,
            "workspace_id": workspace_id,
            "path": f"{workspace_id}/.nads/plans/{plan_id}.md",
            "contents": resolved_plan_path.read_text(encoding="utf-8"),
        }

    def list_files(self, workspace_id: str) -> list[dict[str, Any]]:
        workspace_path = self._workspace_directory(workspace_id)
        files = []

        for current_root, directories, names in os.walk(
            workspace_path,
            followlinks=False,
        ):
            current_path = Path(current_root)
            directories[:] = [
                name
                for name in directories
                if name not in {".nads", ".git"}
                and not (current_path / name).is_symlink()
            ]

            for name in names:
                target = current_path / name
                relative_path = target.relative_to(workspace_path).as_posix()
                if target.is_symlink() or self._is_secret_path(relative_path):
                    continue

                try:
                    size = target.stat().st_size
                    if size > MAX_WORKSPACE_FILE_BYTES:
                        files.append({
                            "path": relative_path,
                            "size_bytes": size,
                            "sha256": None,
                            "readable_as_text": False,
                        })
                        continue
                    contents = target.read_bytes()
                except OSError:
                    continue

                try:
                    contents.decode("utf-8")
                    readable_as_text = True
                except UnicodeDecodeError:
                    readable_as_text = False

                files.append({
                    "path": relative_path,
                    "size_bytes": size,
                    "sha256": hashlib.sha256(contents).hexdigest(),
                    "readable_as_text": readable_as_text,
                })

        return sorted(files, key=lambda item: item["path"].casefold())

    def read_file(self, workspace_id: str, relative_path: str) -> dict[str, Any]:
        workspace_path = self._workspace_directory(workspace_id)
        target = self._safe_file_path(workspace_path, relative_path)
        if target.is_symlink() or not target.is_file():
            raise WorkspaceNotFoundError(relative_path)

        with target.open("rb") as file:
            contents = file.read(MAX_WORKSPACE_FILE_BYTES + 1)
        if len(contents) > MAX_WORKSPACE_FILE_BYTES:
            raise ValueError("Workspace file exceeds the read limit.")
        try:
            text = contents.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("Workspace file is not UTF-8 text.") from error

        return {
            "path": target.relative_to(workspace_path).as_posix(),
            "content": text,
            "sha256": hashlib.sha256(contents).hexdigest(),
            "size_bytes": len(contents),
        }

    def write_file(
        self,
        workspace_id: str,
        relative_path: str,
        content: str,
        expected_sha256: str | None = None,
    ) -> dict[str, Any]:
        workspace_path = self._workspace_directory(workspace_id)
        target = self._safe_file_path(workspace_path, relative_path)
        encoded_content = content.encode("utf-8")
        if len(encoded_content) > MAX_WORKSPACE_FILE_BYTES:
            raise ValueError("Workspace file exceeds the write limit.")

        if expected_sha256 is not None and not SHA256_PATTERN.fullmatch(
            expected_sha256
        ):
            raise ValueError("expected_sha256 must be a 64-character SHA-256 hash.")

        with self._lock:
            target = self._safe_file_path(workspace_path, relative_path)
            existed = target.exists()
            previous_hash = None
            backup_path = None

            if existed:
                if target.is_symlink() or not target.is_file():
                    raise ValueError("Workspace path is not a regular file.")
                if expected_sha256 is None:
                    raise WorkspaceConflictError(
                        "Updating an existing file requires expected_sha256."
                    )

                previous_content = target.read_bytes()
                if len(previous_content) > MAX_WORKSPACE_FILE_BYTES:
                    raise ValueError("Existing workspace file exceeds the update limit.")
                previous_hash = hashlib.sha256(previous_content).hexdigest()
                if previous_hash.casefold() != expected_sha256.casefold():
                    raise WorkspaceConflictError(
                        "Workspace file changed since it was read. Fetch it again before updating."
                    )
                try:
                    previous_text = previous_content.decode("utf-8")
                except UnicodeDecodeError as error:
                    raise ValueError("Workspace file is not UTF-8 text.") from error

                backup_directory = workspace_path / ".nads" / "backups"
                metadata_directory = workspace_path / ".nads"
                if metadata_directory.is_symlink() or backup_directory.is_symlink():
                    raise ValueError("Workspace backup directory must not be a symlink.")
                backup_directory.mkdir(exist_ok=True)
                backup_id = uuid4().hex
                backup_file = backup_directory / f"{backup_id}.json"
                backup_document = {
                    "path": target.relative_to(workspace_path).as_posix(),
                    "sha256": previous_hash,
                    "content": previous_text,
                }
                with backup_file.open(
                    "x",
                    encoding="utf-8",
                    newline="\n",
                ) as file:
                    file.write(json.dumps(backup_document, ensure_ascii=False))
                backup_path = (
                    f"{workspace_id}/.nads/backups/{backup_id}.json"
                )
            elif expected_sha256 is not None:
                raise WorkspaceConflictError(
                    "Workspace file no longer exists. Fetch the workspace before updating."
                )

            target.parent.mkdir(parents=True, exist_ok=True)
            target = self._safe_file_path(workspace_path, relative_path)

            if existed:
                temporary_path = target.parent / f".{uuid4().hex}.tmp"
                try:
                    with temporary_path.open(
                        "x",
                        encoding="utf-8",
                        newline="\n",
                    ) as file:
                        file.write(content)

                    latest_content = target.read_bytes()
                    if hashlib.sha256(latest_content).hexdigest().casefold() != (
                        expected_sha256.casefold()
                    ):
                        raise WorkspaceConflictError(
                            "Workspace file changed while the update was being prepared."
                        )
                    os.replace(temporary_path, target)
                finally:
                    if temporary_path.exists():
                        temporary_path.unlink()
            else:
                with target.open(
                    "x",
                    encoding="utf-8",
                    newline="\n",
                ) as file:
                    file.write(content)

            updated_hash = hashlib.sha256(encoded_content).hexdigest()
            return {
                "workspace_id": workspace_id,
                "path": target.relative_to(workspace_path).as_posix(),
                "created": not existed,
                "updated": existed,
                "sha256": updated_hash,
                "previous_sha256": previous_hash,
                "backup_path": backup_path,
            }

    def propose_file_change(
        self,
        workspace_id: str,
        relative_path: str,
        content: str,
        expected_sha256: str | None = None,
        generator: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        workspace_path = self._workspace_directory(workspace_id)
        target = self._safe_file_path(workspace_path, relative_path)
        encoded_content = content.encode("utf-8")
        if len(encoded_content) > MAX_WORKSPACE_FILE_BYTES:
            raise ValueError("Workspace file exceeds the proposal limit.")
        if expected_sha256 is not None and not SHA256_PATTERN.fullmatch(
            expected_sha256
        ):
            raise ValueError("expected_sha256 must be a 64-character SHA-256 hash.")

        with self._lock:
            target = self._safe_file_path(workspace_path, relative_path)
            if target.exists():
                if target.is_symlink() or not target.is_file():
                    raise ValueError("Workspace path is not a regular file.")
                if expected_sha256 is None:
                    raise WorkspaceConflictError(
                        "A change to an existing file requires expected_sha256."
                    )
                previous_content = target.read_bytes()
                if len(previous_content) > MAX_WORKSPACE_FILE_BYTES:
                    raise ValueError("Existing workspace file exceeds the proposal limit.")
                base_sha256 = hashlib.sha256(previous_content).hexdigest()
                if base_sha256.casefold() != expected_sha256.casefold():
                    raise WorkspaceConflictError(
                        "Workspace file changed since it was read. Fetch it again before proposing a change."
                    )
                try:
                    previous_text = previous_content.decode("utf-8")
                except UnicodeDecodeError as error:
                    raise ValueError("Workspace file is not UTF-8 text.") from error
            else:
                if expected_sha256 is not None:
                    raise WorkspaceConflictError(
                        "Workspace file no longer exists. Fetch the workspace before proposing a change."
                    )
                previous_text = ""
                base_sha256 = None

            proposal_id = uuid4().hex
            created_at = datetime.now(timezone.utc).isoformat()
            diff_lines = list(difflib.unified_diff(
                previous_text.splitlines(keepends=True),
                content.splitlines(keepends=True),
                fromfile=f"a/{relative_path}",
                tofile=f"b/{relative_path}",
            ))
            diff = "".join(diff_lines)
            diff_limit = 20_000
            proposal = {
                "proposal_id": proposal_id,
                "workspace_id": workspace_id,
                "path": target.relative_to(workspace_path).as_posix(),
                "status": "proposed",
                "created_at": created_at,
                "base_sha256": base_sha256,
                "content_sha256": hashlib.sha256(encoded_content).hexdigest(),
                "content": content,
                "diff": diff[:diff_limit],
                "diff_truncated": len(diff) > diff_limit,
            }
            if generator is not None:
                proposal["generator"] = {
                    "provider": generator.get("provider", ""),
                    "model": generator.get("model", ""),
                }

            metadata_directory = workspace_path / ".nads"
            proposals_directory = metadata_directory / "proposals"
            if metadata_directory.is_symlink() or not metadata_directory.is_dir():
                raise WorkspaceNotFoundError(workspace_id)
            if proposals_directory.is_symlink():
                raise ValueError("Workspace proposal directory must not be a symlink.")
            proposals_directory.mkdir(exist_ok=True)
            proposal_path = proposals_directory / f"{proposal_id}.json"
            with proposal_path.open("x", encoding="utf-8", newline="\n") as file:
                json.dump(proposal, file, ensure_ascii=False, indent=2)
                file.write("\n")

        return self._serialize_proposal(proposal)

    def get_file_change_proposal(
        self,
        workspace_id: str,
        proposal_id: str,
    ) -> dict[str, Any]:
        with self._lock:
            proposal = self._load_file_change_proposal(workspace_id, proposal_id)
            return self._serialize_proposal(proposal, include_content=True)

    def list_file_change_proposals(self, workspace_id: str, limit: int) -> list[dict]:
        workspace = self._workspace_directory(workspace_id)
        metadata = workspace / ".nads"
        directory = metadata / "proposals"
        if metadata.is_symlink() or directory.is_symlink() or not directory.is_dir():
            return []

        with self._lock:
            candidates = sorted(directory.glob("*.json"), key=lambda path: path.name)
            summaries = []
            for candidate in candidates:
                try:
                    proposal = self._load_file_change_proposal(workspace_id, candidate.stem)
                except (OSError, ValueError, WorkspaceNotFoundError):
                    continue
                summaries.append({
                    key: proposal[key]
                    for key in ("proposal_id", "path", "status", "created_at")
                    if key in proposal
                })
            summaries.sort(key=lambda item: item.get("created_at", ""), reverse=True)
            return summaries[:limit]

    def create_checkpoint(
        self, workspace_id: str, paths: list[str], label: str,
    ) -> dict[str, Any]:
        normalized_label = label.strip()
        if not normalized_label or len(normalized_label) > 120:
            raise ValueError("Checkpoint label must contain 1 to 120 characters.")
        if not paths or len(paths) > MAX_CHECKPOINT_FILES:
            raise ValueError("Select between 1 and 100 workspace files for a checkpoint.")
        if len({path.casefold() for path in paths}) != len(paths):
            raise ValueError("Checkpoint file paths must be distinct.")

        files = []
        total_bytes = 0
        for path in paths:
            item = self.read_file(workspace_id, path)
            content = item["content"]
            total_bytes += len(content.encode("utf-8"))
            if total_bytes > MAX_CHECKPOINT_BYTES:
                raise ValueError("Checkpoint snapshot exceeds 5 MB.")
            files.append({"path": item["path"], "sha256": item["sha256"], "content": content})

        checkpoint_id = uuid4().hex
        checkpoint = {
            "checkpoint_id": checkpoint_id,
            "workspace_id": workspace_id,
            "label": normalized_label,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "files": files,
        }
        workspace_path = self._workspace_directory(workspace_id)
        metadata_directory = workspace_path / ".nads"
        checkpoint_directory = metadata_directory / "checkpoints"
        if metadata_directory.is_symlink() or not metadata_directory.is_dir():
            raise WorkspaceNotFoundError(workspace_id)
        if checkpoint_directory.is_symlink():
            raise ValueError("Workspace checkpoint directory must not be a symlink.")
        checkpoint_directory.mkdir(exist_ok=True)
        destination = checkpoint_directory / f"{checkpoint_id}.json"
        with self._lock, destination.open("x", encoding="utf-8", newline="\n") as file:
            json.dump(checkpoint, file, ensure_ascii=False, indent=2)
            file.write("\n")
        return self._serialize_checkpoint(checkpoint)

    def list_checkpoints(self, workspace_id: str, limit: int = 50) -> list[dict]:
        workspace_path = self._workspace_directory(workspace_id)
        metadata_directory = workspace_path / ".nads"
        directory = metadata_directory / "checkpoints"
        if metadata_directory.is_symlink() or directory.is_symlink() or not directory.is_dir():
            return []
        checkpoints = []
        for candidate in directory.glob("*.json"):
            if candidate.is_symlink() or not candidate.is_file():
                continue
            try:
                checkpoint = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(checkpoint, dict) and checkpoint.get("workspace_id") == workspace_id:
                    checkpoints.append(self._serialize_checkpoint(checkpoint))
            except (AttributeError, KeyError, OSError, TypeError, ValueError):
                continue
        checkpoints.sort(key=lambda item: item["created_at"], reverse=True)
        return checkpoints[:max(1, min(limit, 100))]

    def get_checkpoint(self, workspace_id: str, checkpoint_id: str) -> dict[str, Any]:
        if not WORKSPACE_ID_PATTERN.fullmatch(checkpoint_id):
            raise WorkspaceNotFoundError(checkpoint_id)
        workspace_path = self._workspace_directory(workspace_id)
        directory = workspace_path / ".nads" / "checkpoints"
        checkpoint_path = directory / f"{checkpoint_id}.json"
        if directory.is_symlink() or checkpoint_path.is_symlink() or not checkpoint_path.is_file():
            raise WorkspaceNotFoundError(checkpoint_id)
        if checkpoint_path.stat().st_size > MAX_CHECKPOINT_BYTES + 100_000:
            raise ValueError("Workspace checkpoint exceeds its size limit.")
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if (
            not isinstance(checkpoint, dict)
            or checkpoint.get("checkpoint_id") != checkpoint_id
            or checkpoint.get("workspace_id") != workspace_id
            or not isinstance(checkpoint.get("files"), list)
        ):
            raise ValueError("Checkpoint metadata does not match its workspace.")
        files = checkpoint["files"]
        if not 1 <= len(files) <= MAX_CHECKPOINT_FILES:
            raise ValueError("Workspace checkpoint file list is invalid.")
        paths = set()
        total_bytes = 0
        for item in files:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("path"), str)
                or not isinstance(item.get("content"), str)
                or not isinstance(item.get("sha256"), str)
            ):
                raise ValueError("Workspace checkpoint contains an invalid file record.")
            path = item["path"]
            if path.casefold() in paths:
                raise ValueError("Workspace checkpoint contains duplicate paths.")
            paths.add(path.casefold())
            content = item["content"]
            total_bytes += len(content.encode("utf-8"))
            if (
                total_bytes > MAX_CHECKPOINT_BYTES
                or hashlib.sha256(content.encode("utf-8")).hexdigest() != item["sha256"]
            ):
                raise ValueError("Workspace checkpoint content failed integrity checks.")
        return checkpoint

    def get_checkpoint_summary(self, workspace_id: str, checkpoint_id: str) -> dict[str, Any]:
        return self._serialize_checkpoint(self.get_checkpoint(workspace_id, checkpoint_id))

    def propose_checkpoint_restore(
        self, workspace_id: str, checkpoint_id: str,
    ) -> dict[str, Any]:
        checkpoint = self.get_checkpoint(workspace_id, checkpoint_id)
        proposals = []
        for item in checkpoint["files"]:
            try:
                current = self.read_file(workspace_id, item["path"])
                if current["content"] == item["content"]:
                    continue
                expected_sha256 = current["sha256"]
            except WorkspaceNotFoundError:
                expected_sha256 = None
            proposals.append(self.propose_file_change(
                workspace_id,
                item["path"],
                item["content"],
                expected_sha256=expected_sha256,
                generator={"provider": "workspace_checkpoint", "model": checkpoint_id},
            ))
        return {
            "checkpoint_id": checkpoint_id,
            "workspace_id": workspace_id,
            "proposal_count": len(proposals),
            "proposals": proposals,
        }

    @staticmethod
    def _serialize_checkpoint(checkpoint: dict[str, Any]) -> dict[str, Any]:
        files = checkpoint.get("files", [])
        return {
            "checkpoint_id": checkpoint["checkpoint_id"],
            "workspace_id": checkpoint["workspace_id"],
            "label": checkpoint["label"],
            "created_at": checkpoint["created_at"],
            "file_count": len(files),
            "paths": [item["path"] for item in files],
        }

    def apply_file_change_proposal(
        self,
        workspace_id: str,
        proposal_id: str,
    ) -> dict[str, Any]:
        with self._lock:
            proposal = self._load_file_change_proposal(workspace_id, proposal_id)
            if proposal.get("status") == "applied":
                raise WorkspaceConflictError("Workspace change proposal was already applied.")
            if proposal.get("status") != "proposed":
                raise ValueError("Workspace change proposal has an invalid status.")

            current = None
            try:
                current = self.read_file(workspace_id, proposal["path"])
            except WorkspaceNotFoundError:
                pass

            if current is not None and current["sha256"] == proposal["content_sha256"]:
                result = {
                    "workspace_id": workspace_id,
                    "path": proposal["path"],
                    "created": proposal["base_sha256"] is None,
                    "updated": proposal["base_sha256"] is not None,
                    "sha256": proposal["content_sha256"],
                    "previous_sha256": proposal["base_sha256"],
                    "backup_path": None,
                }
            else:
                expected_sha256 = proposal["base_sha256"]
                if current is not None and expected_sha256 is None:
                    raise WorkspaceConflictError(
                        "A file was created after this proposal. Fetch it and create a new proposal."
                    )
                result = self.write_file(
                    workspace_id=workspace_id,
                    relative_path=proposal["path"],
                    content=proposal["content"],
                    expected_sha256=expected_sha256,
                )

            proposal["status"] = "applied"
            proposal["applied_at"] = datetime.now(timezone.utc).isoformat()
            proposal["apply_result"] = result
            self._store_file_change_proposal(workspace_id, proposal)
            return {
                **self._serialize_proposal(proposal),
                "apply_result": result,
            }

    def _workspace_directory(self, workspace_id: str) -> Path:
        if not WORKSPACE_ID_PATTERN.fullmatch(workspace_id):
            raise WorkspaceNotFoundError(workspace_id)

        workspace_path = self.root / workspace_id
        if workspace_path.is_symlink() or not workspace_path.is_dir():
            raise WorkspaceNotFoundError(workspace_id)

        resolved_path = workspace_path.resolve()
        if not resolved_path.is_relative_to(self.root):
            raise WorkspaceNotFoundError(workspace_id)

        return resolved_path

    def _load_file_change_proposal(
        self,
        workspace_id: str,
        proposal_id: str,
    ) -> dict[str, Any]:
        if not WORKSPACE_ID_PATTERN.fullmatch(proposal_id):
            raise WorkspaceNotFoundError(proposal_id)
        workspace_path = self._workspace_directory(workspace_id)
        proposals_directory = workspace_path / ".nads" / "proposals"
        proposal_path = proposals_directory / f"{proposal_id}.json"
        if (
            proposals_directory.is_symlink()
            or proposal_path.is_symlink()
            or not proposal_path.is_file()
        ):
            raise WorkspaceNotFoundError(proposal_id)
        try:
            proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ValueError("Workspace change proposal is invalid.") from error
        if (
            not isinstance(proposal, dict)
            or proposal.get("proposal_id") != proposal_id
            or proposal.get("workspace_id") != workspace_id
            or not isinstance(proposal.get("path"), str)
            or not isinstance(proposal.get("content"), str)
            or not isinstance(proposal.get("content_sha256"), str)
            or hashlib.sha256(proposal["content"].encode("utf-8")).hexdigest()
            != proposal["content_sha256"]
            or (
                proposal.get("base_sha256") is not None
                and (
                    not isinstance(proposal.get("base_sha256"), str)
                    or not SHA256_PATTERN.fullmatch(proposal["base_sha256"])
                )
            )
        ):
            raise ValueError("Workspace change proposal is invalid.")
        self._safe_file_path(workspace_path, proposal["path"])
        return proposal

    def _store_file_change_proposal(
        self,
        workspace_id: str,
        proposal: dict[str, Any],
    ) -> None:
        workspace_path = self._workspace_directory(workspace_id)
        proposal_path = (
            workspace_path
            / ".nads"
            / "proposals"
            / f"{proposal['proposal_id']}.json"
        )
        if (
            proposal_path.parent.is_symlink()
            or proposal_path.is_symlink()
            or not proposal_path.is_file()
        ):
            raise WorkspaceNotFoundError(proposal["proposal_id"])
        temporary_path = proposal_path.with_name(f".{uuid4().hex}.tmp")
        try:
            with temporary_path.open("x", encoding="utf-8", newline="\n") as file:
                json.dump(proposal, file, ensure_ascii=False, indent=2)
                file.write("\n")
            os.replace(temporary_path, proposal_path)
        finally:
            if temporary_path.exists():
                temporary_path.unlink()

    @staticmethod
    def _serialize_proposal(
        proposal: dict[str, Any],
        include_content: bool = False,
    ) -> dict[str, Any]:
        fields = (
            "proposal_id",
            "workspace_id",
            "path",
            "status",
            "created_at",
            "applied_at",
            "base_sha256",
            "content_sha256",
            "diff",
            "diff_truncated",
            "generator",
        )
        result = {field: proposal[field] for field in fields if field in proposal}
        if include_content:
            result["content"] = proposal["content"]
        return result

    @staticmethod
    def _is_secret_path(relative_path: str) -> bool:
        return any(
            part.casefold() == ".env" or part.casefold().startswith(".env.")
            for part in relative_path.split("/")
        )

    @classmethod
    def _safe_file_path(cls, workspace_path: Path, relative_path: str) -> Path:
        if (
            not relative_path
            or "\\" in relative_path
            or relative_path.startswith("/")
            or ":" in relative_path
        ):
            raise ValueError("Workspace file path must be a relative POSIX path.")

        components = relative_path.split("/")
        if any(component in {"", ".", ".."} for component in components):
            raise ValueError("Workspace file path contains an invalid component.")
        if any(
            component.endswith((".", " "))
            or WINDOWS_RESERVED_NAME_PATTERN.fullmatch(component)
            or any(
                character in '<>:"|?*' or ord(character) < 32
                for character in component
            )
            for component in components
        ):
            raise ValueError("Workspace file path contains an unsupported name.")
        if any(component.casefold() == ".nads" for component in components):
            raise ValueError("Workspace metadata paths are reserved.")
        if cls._is_secret_path(relative_path):
            raise ValueError("Environment files are not accessible through workspace APIs.")

        target = workspace_path.joinpath(*components)
        current = workspace_path
        for component in components[:-1]:
            current = current / component
            if current.is_symlink():
                raise ValueError("Workspace file paths cannot traverse symlinks.")
            if current.exists() and not current.is_dir():
                raise ValueError("Workspace path component is not a directory.")

        if target.is_symlink():
            raise ValueError("Workspace file paths cannot target symlinks.")
        if not target.parent.resolve().is_relative_to(workspace_path):
            raise ValueError("Workspace file path leaves its workspace.")
        return target

    @staticmethod
    def _list_plans(workspace_path: Path) -> list[dict[str, str]]:
        plans_directory = workspace_path / ".nads" / "plans"
        if not plans_directory.exists():
            return []
        if plans_directory.is_symlink() or not plans_directory.is_dir():
            raise ValueError("Workspace plan directory is invalid.")

        plans = []
        for plan_path in plans_directory.glob("*.md"):
            if (
                plan_path.is_symlink()
                or not plan_path.is_file()
                or not WORKSPACE_ID_PATTERN.fullmatch(plan_path.stem)
            ):
                continue
            created_at = datetime.fromtimestamp(
                plan_path.stat().st_mtime,
                tz=timezone.utc,
            ).isoformat()
            plans.append({
                "plan_id": plan_path.stem,
                "path": (
                    f"{workspace_path.name}/.nads/plans/{plan_path.name}"
                ),
                "created_at": created_at,
            })
        return sorted(plans, key=lambda plan: plan["created_at"], reverse=True)

    @staticmethod
    def _serialize(
        metadata: dict[str, Any],
        plans: list[dict[str, str]],
    ) -> dict[str, Any]:
        workspace_id = metadata["workspace_id"]
        return {
            "workspace_id": workspace_id,
            "name": metadata["name"],
            "description": metadata.get("description", ""),
            "status": metadata.get("status", "initialized"),
            "created_at": metadata["created_at"],
            "path": workspace_id,
            "readme_path": f"{workspace_id}/README.md",
            "plan_count": len(plans),
            "plans": plans,
        }


workspace_service = WorkspaceService()
