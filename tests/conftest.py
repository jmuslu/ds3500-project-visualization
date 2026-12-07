import pytest
from fastapi.testclient import TestClient

import main
from src import DatasetStorage


@pytest.fixture
def test_storage(tmp_path):
    return DatasetStorage(tmp_path / "test_datasets.db")


@pytest.fixture
def client():
    with TestClient(main.app) as test_client:
        yield test_client
