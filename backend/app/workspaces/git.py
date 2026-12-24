"""Operator-controlled, local-only Git operations for initialized workspaces."""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.workspaces.service import WorkspaceService, WorkspaceNotFoundError


COMMIT_PATTERN = re.compile(r"^[0-9a-f]{7,40}$")
MESSAGE_PATTERN = re.compile(r"[^\r\n\x00-\x1f]+")


class WorkspaceGitService:
    def __init__(self, workspaces: WorkspaceService, executable: str | None = None):
        self.workspaces = workspaces
        self.executable = executable or shutil.which("git")

    def _root(self, workspace_id: str) -> Path:
        if not self.executable:
            raise RuntimeError("Git is not installed or is unavailable on PATH.")
        return self.workspaces._workspace_directory(workspace_id)

    @staticmethod
    def _safe_path(path: str) -> bool:
        folded = path.casefold()
        parts = folded.split("/")
        sensitive_names = {"credentials", "secrets", "id_rsa", "id_ed25519", "token", "apikey", "api_key"}
        sensitive_suffixes = {".pem", ".key", ".p12", ".pfx", ".crt", ".cer"}
        return (not WorkspaceService._is_secret_path(path)
                and not any(part in sensitive_names or part == ".ssh" for part in parts)
                and not any(folded.endswith(suffix) for suffix in sensitive_suffixes))

    @staticmethod
    def _environment(hooks_path: str | None = None) -> dict[str, str]:
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0",
                    "GIT_PAGER": "cat", "GIT_EDITOR": "true", "GIT_CONFIG_COUNT": "1",
                    "GIT_CONFIG_KEY_0": "core.fsmonitor", "GIT_CONFIG_VALUE_0": "false"})
        if hooks_path is not None:
            env["GIT_CONFIG_COUNT"] = "2"
            env["GIT_CONFIG_KEY_1"] = "core.hooksPath"
            env["GIT_CONFIG_VALUE_1"] = hooks_path
            env["GIT_TEMPLATE_DIR"] = hooks_path
        return env

    def _run(self, root: Path, args: list[str], timeout: int = 10, hooks_path: str | None = None) -> str:
        result = subprocess.run(
            [self.executable, "--no-pager", "-C", str(root), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, check=False, env=self._environment(hooks_path),
        )
        if result.returncode != 0:
            message = result.stderr.strip()[:500] or "Git operation failed."
            raise ValueError(message)
        return result.stdout

    def _is_repository(self, root: Path) -> bool:
        result = subprocess.run(
            [self.executable, "--no-pager", "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=5, check=False, env=self._environment(),
        )
        if result.returncode != 0:
            return False
        try:
            return Path(result.stdout.strip()).resolve() == root.resolve()
        except OSError:
            return False

    def _has_head(self, root: Path) -> bool:
        result = subprocess.run(
            [self.executable, "--no-pager", "-C", str(root), "rev-parse", "--verify", "HEAD"],
            capture_output=True, text=True, timeout=5, check=False, env=self._environment(),
        )
        return result.returncode == 0

    def initialize(self, workspace_id: str) -> dict:
        root = self._root(workspace_id)
        if self._is_repository(root):
            raise ValueError("Workspace already contains a Git repository.")
        with tempfile.TemporaryDirectory(prefix="nads-git-hooks-") as hooks:
            self._run(root, ["init", "--initial-branch=main"], hooks_path=hooks)
        info = root / ".git" / "info"
        info.mkdir(parents=True, exist_ok=True)
        exclude = info / "exclude"
        existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        protected_patterns = [".nads/", ".env", ".env.*"]
        missing = [pattern for pattern in protected_patterns if pattern not in existing.splitlines()]
        if missing:
            exclude.write_text(existing + ("\n" if existing and not existing.endswith("\n") else "")
                               + "\n".join(missing) + "\n", encoding="utf-8", newline="\n")
        return self.status(workspace_id)

    def status(self, workspace_id: str) -> dict:
        root = self._root(workspace_id)
        if not self._is_repository(root):
            return {"initialized": False, "branch": None, "changes": []}
        lines = self._run(root, ["status", "--porcelain=v1", "--branch"]).splitlines()
        branch = lines[0].removeprefix("## ") if lines and lines[0].startswith("## ") else None
        changes = []
        for line in lines[1:201]:
            if len(line) < 4:
                continue
            path = line[3:].split(" -> ")[-1]
            if not self._safe_path(path):
                continue
            changes.append({"state": line[:2], "path": path[:500]})
        return {"initialized": True, "branch": branch, "changes": changes,
                "change_count": len(changes)}

    def diff(self, workspace_id: str) -> dict:
        root = self._root(workspace_id)
        if not self._is_repository(root):
            return {"initialized": False, "paths": [], "diff": ""}
        if not self._has_head(root):
            return {"initialized": True, "paths": [], "diff": ""}
        names = self._run(root, ["diff", "--name-only", "HEAD"], timeout=15).splitlines()
        safe_names = [name for name in names if self._safe_path(name)][:100]
        diff = self._run(root, ["diff", "--no-ext-diff", "--no-color", "--no-textconv", "HEAD", "--", *safe_names],
                         timeout=15) if safe_names else ""
        return {"initialized": True, "paths": safe_names, "diff": diff[:100_000],
                "truncated": len(diff) > 100_000}

    def checkpoint(self, workspace_id: str, message: str) -> dict:
        clean_message = message.strip()
        if not 1 <= len(clean_message) <= 120 or not MESSAGE_PATTERN.fullmatch(clean_message):
            raise ValueError("Checkpoint message must be one printable line of at most 120 characters.")
        root = self._root(workspace_id)
        if not self._is_repository(root):
            raise ValueError("Initialize Git for this workspace before creating a checkpoint.")
        with tempfile.TemporaryDirectory(prefix="nads-git-hooks-") as hooks:
            filters = self._run(root, ["config", "--local", "--get-regexp", r"^filter\..*\.(clean|smudge|process)$"],
                                hooks_path=hooks) if self._has_filters(root, hooks) else ""
            if filters:
                raise ValueError("Git clean/smudge filters are not allowed for workspace checkpoints.")
            files = [item["path"] for item in self.workspaces.list_files(workspace_id)
                     if self._safe_path(item["path"])
                     and item.get("readable_as_text") and item.get("sha256")]
            if self._has_head(root):
                deletions = self._run(root, ["diff", "--name-only", "HEAD"]).splitlines()
                files.extend(path for path in deletions if self._safe_path(path) and path not in files)
            if not files:
                raise ValueError("No safe readable workspace files are available to checkpoint.")
            self._run(root, ["add", "-A", "--", *files], timeout=20, hooks_path=hooks)
            self._run(root, ["-c", "user.name=NADS Operator", "-c", "user.email=nads@localhost",
                             "commit", "--no-verify", "-m", clean_message], timeout=30, hooks_path=hooks)
        return self.history(workspace_id, 1)[0]

    def _has_filters(self, root: Path, hooks: str) -> bool:
        result = subprocess.run(
            [self.executable, "--no-pager", "-C", str(root), "config", "--local", "--get-regexp",
             r"^filter\..*\.(clean|smudge|process)$"],
            capture_output=True, text=True, timeout=5, check=False, env=self._environment(hooks),
        )
        if result.returncode not in {0, 1}:
            raise ValueError("Unable to inspect Git filter configuration safely.")
        return result.returncode == 0

    def history(self, workspace_id: str, limit: int = 20) -> list[dict]:
        root = self._root(workspace_id)
        if not self._is_repository(root) or not self._has_head(root):
            return []
        output = self._run(root, ["log", f"-n{max(1, min(limit, 100))}",
                                  "--format=%H%x1f%h%x1f%aI%x1f%s"], timeout=10)
        entries = []
        for line in output.splitlines():
            fields = line.split("\x1f", 3)
            if len(fields) == 4:
                entries.append({"commit": fields[0], "short_commit": fields[1],
                                "created_at": fields[2], "message": fields[3][:200]})
        return entries

    def rollback(self, workspace_id: str, commit: str) -> dict:
        if not COMMIT_PATTERN.fullmatch(commit):
            raise ValueError("Commit ID is invalid.")
        root = self._root(workspace_id)
        if not self._is_repository(root):
            raise ValueError("Workspace does not contain a Git repository.")
        status = self._run(root, ["status", "--porcelain=v1"])
        if status.strip():
            raise ValueError("Commit a clean workspace checkpoint before creating a rollback.")
        full = self._run(root, ["rev-parse", "--verify", f"{commit}^{{commit}}"] ).strip()
        if not full.startswith(commit):
            raise ValueError("Commit ID does not match a local workspace commit.")
        parents = self._run(root, ["rev-list", "--parents", "-n", "1", full]).split()
        if len(parents) != 2:
            raise ValueError("Only non-merge commits with one parent can be reverted.")
        changed_paths = self._run(root, ["diff-tree", "--no-commit-id", "--name-only", "-r", full]).splitlines()
        if any(not self._safe_path(path) for path in changed_paths):
            raise ValueError("Rollback includes a protected or sensitive workspace path.")
        with tempfile.TemporaryDirectory(prefix="nads-git-hooks-") as hooks:
            if self._has_filters(root, hooks):
                raise ValueError("Git clean/smudge filters are not allowed for workspace rollback.")
            self._run(root, ["-c", "user.name=NADS Operator", "-c", "user.email=nads@localhost",
                             "revert", "--no-edit", full], timeout=30, hooks_path=hooks)
        return self.history(workspace_id, 1)[0]
