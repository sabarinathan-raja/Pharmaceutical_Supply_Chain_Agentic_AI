
import os

from psycopg_pool import ConnectionPool
from psycopg.rows import dict_row
from langgraph.checkpoint.postgres import PostgresSaver


class CheckpointManager:

    def __init__(self):

        self.pool = None
        self.checkpointer = None

    def initialize(self):

        database_url = os.getenv(
            "LANGGRAPH_CHECKPOINT_URI"
        )

        if not database_url:
            raise RuntimeError(
                "LANGGRAPH_CHECKPOINT_URI is not configured"
            )

        self.pool = ConnectionPool(
            conninfo=database_url,
            min_size=1,
            max_size=10,
            kwargs={
                "autocommit": True,
                "row_factory": dict_row
            },
            open=False
        )

        self.pool.open()

        self.checkpointer = PostgresSaver(
            self.pool
        )

        # Creates LangGraph checkpoint tables
        # and applies checkpoint migrations.
        self.checkpointer.setup()

        return self.checkpointer

    def close(self):

        if self.pool is not None:
            self.pool.close()

            self.pool = None
            self.checkpointer = None


checkpoint_manager = CheckpointManager()
