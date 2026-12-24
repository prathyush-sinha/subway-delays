from subway_delays.db import connect


def test_database_finds_the_nearest_vector():
    """The database answers, and pgvector can search by distance."""
    with connect() as conn:
        nearest = conn.execute(
            """
            SELECT name
            FROM (VALUES ('near', '[1,1]'::vector), ('far', '[9,9]'::vector)) AS t (name, v)
            ORDER BY v <-> '[0,0]'::vector
            LIMIT 1
            """
        ).fetchone()

    assert nearest == ("near",)
