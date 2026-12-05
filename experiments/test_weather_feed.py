import unittest
from weather_feed import probability

class WeatherTests(unittest.TestCase):
    def test_probability(self):
        daily={"time":["2026-12-06"]}
        daily.update({f"temperature_2m_max_member{i:02}":[70 if i<15 else 80] for i in range(30)})
        self.assertAlmostEqual(probability(daily,"2026-12-06",75,None),.5)
    def test_insufficient_members(self):
        with self.assertRaises(ValueError):
            probability({"time":["2026-12-06"]},"2026-12-06",70,None)

if __name__=="__main__":
    unittest.main()
