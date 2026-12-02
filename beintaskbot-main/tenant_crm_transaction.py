"""Explicit borrowed transaction for composing existing CRM writers atomically."""
class BorrowedConnection:
    def __init__(self, connection): self.connection = connection
    def __getattr__(self, key): return getattr(self.connection, key)
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def commit(self): pass  # The composing service commits after relations/audit.
    def close(self): pass


def transaction_connection(factory, connection=None):
    return factory() if connection is None else BorrowedConnection(connection)
