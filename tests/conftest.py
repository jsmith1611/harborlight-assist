"""Shared fixtures."""

import pytest

from rag.ingest import ingest


@pytest.fixture(scope="session")
def index_path(tmp_path_factory):
    """A real index (real corpus, chunker and embedding model) built once into a temporary
    folder for the whole test run (~12 s). The project's own index/ folder is never touched."""
    path = tmp_path_factory.mktemp("index")
    ingest(path=path, name="test")
    return path
