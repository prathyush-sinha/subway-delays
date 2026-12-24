"""Record the live MTA feeds once each minute."""

import logging
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg

from subway_delays.db import connect
from subway_delays.feeds import FEEDS, Snapshot, fetch
from subway_delays.store import create_tables, save

INTERVAL_SECONDS = 60
log = logging.getLogger("recorder")


def save_all(conn: psycopg.Connection, snapshots: list[Snapshot]) -> None:
    """Save each feed on its own, so one bad feed does not stop the others."""
    for snapshot in snapshots:
        if snapshot.error:
            log.warning("%s failed: %s", snapshot.feed, snapshot.error)
        try:
            save(conn, snapshot)
        except psycopg.OperationalError:
            raise  # The connection is lost. The main loop connects again.
        except psycopg.Error as error:
            log.error("Could not save %s: %s", snapshot.feed, error)
            failed = Snapshot(snapshot.feed, snapshot.polled_at, error=f"Not saved: {error}"[:500])
            save(conn, failed)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    conn = None
    with ThreadPoolExecutor(len(FEEDS)) as pool:
        while True:
            try:
                if conn is None or conn.closed:
                    conn = connect()
                    conn.autocommit = True
                    create_tables(conn)
                    log.info("Connected. Recording %d feeds.", len(FEEDS))
                snapshots = list(pool.map(fetch, FEEDS))
                save_all(conn, snapshots)
                good = sum(s.error is None for s in snapshots)
                log.info("%d of %d feeds, %d rows", good, len(FEEDS), sum(len(s.rows) for s in snapshots))
            except psycopg.OperationalError as error:
                log.error("Database problem, will try again: %s", error)
                if conn is not None:
                    conn.close()
            time.sleep(INTERVAL_SECONDS - time.time() % INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
