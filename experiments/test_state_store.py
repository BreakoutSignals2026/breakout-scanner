import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from paper_engine import Paper
from state_store import snapshot,restore

class StateTests(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{"STATE_KEY":"synthetic-test-key-not-for-production-12345"}):
            p=Paper(":memory:")
            p.enter("overnight","TEST","long",2,100,0,99,102)
            blob=Path(d)/"state.enc"
            target=Path(d)/"restored.sqlite"
            snapshot(p.db,blob)
            restore(blob,target)
            q=Paper(str(target))
            self.assertEqual(len(q.positions("overnight")),1)
            q.db.close()
            data=blob.read_bytes()
            blob.write_bytes(data[:-1]+bytes([data[-1]^1]))
            with self.assertRaises(ValueError):
                restore(blob,Path(d)/"bad.sqlite")
            p.db.close()
