from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from services.central.database import local_db, migrate, query


@pytest.fixture(scope="session")
def phase3():
    Path(".local/tests").mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=".local/tests") as tmp, local_db(tmp) as url:
        db = migrate(url)
        try:
            yield db
        finally:
            db.dispose()


@pytest.fixture
def engine(phase3):
    with phase3.begin() as c:
        query(c, "TRUNCATE farmers,weather_locations,receipts,worker_receipts CASCADE")
    return phase3
