import unittest
from unittest.mock import patch
from datetime import datetime, timezone, timedelta
from paper_engine import Paper
from overnight_runner import tick

class OvernightTests(unittest.TestCase):
    def test_exit(self):
        for bid in (98,103):
            with self.subTest(bid=bid):
                p=Paper(":memory:")
                p.enter("overnight","AAPL","long",5,100,0,99,102)
                q={"quotes":{"AAPL":{"bid":bid,"ask":bid+.01,"timestamp":datetime.now(timezone.utc).isoformat()}}}
                with patch("overnight_runner.collect",return_value=q):
                    tick(p)
                    tick(p)
                self.assertEqual(p.positions("overnight"),[])
                self.assertAlmostEqual(p.summary()[0][2],5*(bid-100))
                p.db.close()
