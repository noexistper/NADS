import hashlib

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.database.artifact_repository as artifact_repo_module
from app.database.connection import Base
from app.database.models.stored_artifact import StoredArtifact


@pytest.fixture
def artifact_db(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(artifact_repo_module, "SessionLocal", sessions)
    monkeypatch.setattr(artifact_repo_module, "create_database", lambda: None)
    yield sessions
    engine.dispose()


def test_artifact_repository_scopes_reads_and_verifies_hashes(artifact_db):
    repository = artifact_repo_module.ArtifactRepository()
    content = b"immutable synthetic artifact"
    reference = repository.create(
        "workspace-001",
        content,
        "application/octet-stream",
        "custom:binary/v1",
        {"source": "deterministic-test"},
    )

    assert reference.sha256 == hashlib.sha256(content).hexdigest()
    stored = repository.get("workspace-001", reference.artifact_id)
    assert stored["content"] == content
    assert stored["provenance"]["source"] == "deterministic-test"
    assert repository.get("workspace-002", reference.artifact_id) is None
    assert repository.list_for_workspace("workspace-002") == []

    with artifact_db() as db:
        row = db.scalar(
            select(StoredArtifact).where(StoredArtifact.artifact_id == reference.artifact_id)
        )
        row.content = b"tampered"
        db.commit()

    with pytest.raises(artifact_repo_module.ArtifactIntegrityError):
        repository.get("workspace-001", reference.artifact_id)


def test_artifact_repository_bounds_provenance_metadata(artifact_db):
    repository = artifact_repo_module.ArtifactRepository()
    with pytest.raises(ValueError, match="provenance"):
        repository.create(
            "workspace-001", b"x", "application/octet-stream", "raw/v1",
            {"large": "x" * artifact_repo_module.MAX_PROVENANCE_BYTES},
        )
