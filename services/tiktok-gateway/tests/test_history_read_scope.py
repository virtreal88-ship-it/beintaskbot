"""The history scope is local to the exact SQLite thread and account generation."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from journal import Journal


class HistoryReadScope(unittest.TestCase):
    def test_exact_scope_matches_the_independent_confirmation(self):
        with TemporaryDirectory() as root:
            journal = Journal(Path(root) / 'journal.sqlite')
            actor = str(uuid4()), str(uuid4())
            journal.configure(*actor, 60)
            message = {'id': '1', 'text': 'synthetic secret', 'sender': 'peer', 'outgoing': False}
            journal.page(*actor, 'thread', [message], previous=None)
            rows, proof = journal.history(*actor, 'thread', include_scope=True)
            self.assertEqual(len(rows), 1)
            self.assertIsNone(proof)
            journal.bind_peer(*actor, 'thread', 'peer')
            rows, proof = journal.history(*actor, 'thread', include_scope=True)
            self.assertEqual(proof, journal.thread_proof(*actor, 'thread'))
            self.assertEqual(set(proof), {'thread', 'peer', 'generation'})
            self.assertEqual(rows, journal.history(*actor, 'thread'))
            self.assertEqual(journal.history(*actor, 'unknown', include_scope=True), ([], None))
