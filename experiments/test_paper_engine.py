import unittest
import tempfile
from pathlib import Path
from paper_engine import Paper

class PaperTests(unittest.TestCase):
    def test_execution(self):
        with tempfile.TemporaryDirectory() as d:
            path=str(Path(d)/"paper.sqlite")
            p=Paper(path)
            self.assertTrue(p.enter("overnight","AAPL","long",5,100,0,99,102))
            self.assertFalse(p.enter("overnight","AMD","long",5,100,0,99,102))
            ident=p.positions("overnight")[0]["id"]
            p.db.close()
            p=Paper(path)
            self.assertEqual(len(p.positions("overnight")),1)
            p.close(ident,102)
            p.close(ident,90)
            self.assertEqual(p.summary(),[["overnight",1,10.0]])
            p.db.close()
    def test_prediction_fee(self):
        p=Paper(":memory:")
        self.assertTrue(p.enter("prediction","TEST","yes",10,.4,.02,0,1))
        self.assertFalse(p.enter("prediction","TEST","yes",10,.4,.02,0,1))
        p.close(p.positions("prediction")[0]["id"],1)
        self.assertAlmostEqual(p.summary()[0][2],5.8)
        p.db.close()
