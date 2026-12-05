import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch
from discover_weather import verify
from weather_feed import record
from prediction_runner import tick
from paper_engine import Paper

class Integration(unittest.TestCase):
    def test_pipeline(self):
        templates=json.loads(Path("experiments/weather_templates.json").read_text())
        t=templates[0]
        day=(datetime.now(ZoneInfo(t["timezone"]))+timedelta(days=1)).date()
        date=day.strftime("%b %d, %Y")
        m=dict(ticker="TEST-WEATHER",status="active",title=f"Will the maximum temperature be >59° on {date}?",rules_primary=t["rules_template"].format(date=date,lower=59),rules_secondary=t["rules_secondary"],yes_ask_dollars="0.20",no_ask_dollars="0.82")
        c=verify(m,t)
        self.assertIsNotNone(c)
        self.assertEqual(c["lower"],60)
        self.assertIsNone(verify(dict(m,rules_secondary="changed"),t))
        daily={"time":[day.isoformat()]}
        daily.update({f"temperature_2m_max_member{i:02}":[65] for i in range(30)})
        with patch("weather_feed.fetch",side_effect=[{"market":m},{"daily":daily}]):
            forecast=record(c)
        self.assertGreater(forecast["probability"],.9)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"forecasts.json"
            p=Paper(":memory:")
            path.write_text(json.dumps([forecast]))
            tick(p,str(path))
            tick(p,str(path))
            positions=p.positions("prediction")
            self.assertEqual(len(positions),1)
            self.assertEqual(positions[0]["side"],"yes")
            with patch("weather_feed.fetch",return_value={"market":dict(m,status="settled",result="yes")}):
                settlement=record(c)
            path.write_text(json.dumps([settlement]))
            tick(p,str(path))
            self.assertEqual(len(p.positions("prediction")),0)
            self.assertGreater(p.summary()[0][2],0)
            path.write_text(json.dumps([forecast]))
            tick(p,str(path))
            self.assertEqual(len(p.positions("prediction")),0)
            p.db.close()
