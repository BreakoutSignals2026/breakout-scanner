import unittest
from datetime import datetime, timezone
from research import prediction, breakout, overnight_session

class ResearchTests(unittest.TestCase):
    def test_prediction(self):
        self.assertEqual(prediction(.8,.5,.5)["side"],"yes")
        self.assertIsNone(prediction(.5,.5,.5))
        self.assertEqual(prediction(.2,.5,.5)["side"],"no")
    def test_breakout(self):
        self.assertTrue(breakout([100]*12,100.2,100.3))
        self.assertFalse(breakout([100]*12,100.2,101))
    def test_session(self):
        self.assertTrue(overnight_session(datetime(2026,12,7,3,tzinfo=timezone.utc)))
        self.assertFalse(overnight_session(datetime(2026,12,5,3,tzinfo=timezone.utc)))

if __name__ == "__main__":
    unittest.main()
