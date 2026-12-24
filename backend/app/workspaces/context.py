"""Bounded, local retrieval of workspace files relevant to a development task."""

import re

from app.workspaces.service import WorkspaceNotFoundError, WorkspaceService


WORD = re.compile(r"[a-zA-Z0-9_]{3,}")
PREFERRED_PATHS = {"readme.md", "pyproject.toml", "requirements.txt", "package.json", "go.mod", "cargo.toml"}


class WorkspaceContextRetriever:
    def __init__(self, max_files: int = 8, max_file_chars: int = 1200):
        self.max_files = max(1, min(max_files, 12))
        self.max_file_chars = max(200, min(max_file_chars, 2000))

    def retrieve(self, service: WorkspaceService, workspace_id: str, query: str,
                 exclude_paths: set[str] | None = None, max_chars: int = 6000) -> dict:
        terms = {word.casefold() for word in WORD.findall(query.replace("_", " "))}
        excluded = {path.casefold() for path in (exclude_paths or set())}
        try:
            files = service.list_files(workspace_id)
        except WorkspaceNotFoundError:
            raise
        candidates = []
        for item in files:
            path = item["path"]
            folded = path.casefold()
            if folded in excluded or not item.get("readable_as_text") or item.get("size_bytes", 0) > 200_000:
                continue
            path_terms = {word.casefold() for word in WORD.findall(path.replace("_", " "))}
            score = len(terms & path_terms) * 5
            basename = folded.rsplit("/", 1)[-1]
            if basename in PREFERRED_PATHS:
                score += 2
            if path.startswith("tests/"):
                score -= 2
            if score > 0:
                candidates.append((score, path.casefold(), item))
        candidates.sort(key=lambda row: (-row[0], row[1]))
        selected = []
        used = 0
        for _, _, metadata in candidates[:self.max_files]:
            remaining = max_chars - used
            if remaining < 200:
                break
            file = service.read_file(workspace_id, metadata["path"])
            limit = min(self.max_file_chars, remaining)
            content = file["content"][:limit]
            if len(file["content"]) > len(content):
                marker = "\n[excerpt truncated]"
                content = content[:max(0, limit - len(marker))] + marker
            selected.append({"path": file["path"], "sha256": file["sha256"], "excerpt": content})
            used += len(content)
        return {"query": query[:1000], "files": selected, "characters": used}
