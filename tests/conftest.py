import pytest

from subway_delays.db import connect
from subway_delays.store import create_tables


@pytest.fixture
def conn():
    """Give a test its own empty tables. The rollback removes them, so live data is safe."""
    with connect() as connection:
        connection.execute("CREATE SCHEMA recorder_test")
        connection.execute("SET LOCAL search_path TO recorder_test")
        create_tables(connection)
        yield connection
        connection.rollback()
