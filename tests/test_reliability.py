"""Tests for the reliability pass: cadence gates, anomaly holds, Census
margins, and diversified desk questions."""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ctsignal import angles, anomaly, cadence, questions, run  # noqa: E402
from ctsignal import cards as card_builder  # noqa: E402
from ctsignal.sources import census1yr, socrata  # noqa: E402


class TestCadence(unittest.TestCase):
    def test_due_and_mark_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "cadence.json"
            with mock.patch.object(cadence, "PATH", path):
                now = dt.datetime(2026, 12, 25, 12, 0, tzinfo=dt.timezone.utc)
                self.assertTrue(cadence.due("fred", now))
                cadence.mark("fred", now)
                self.assertFalse(cadence.due("fred", now + dt.timedelta(hours=5)))
                self.assertTrue(cadence.due("fred", now + dt.timedelta(hours=6)))
                self.assertTrue(cadence.due("socrata", now + dt.timedelta(hours=23)))
                cadence.mark("socrata", now)
                self.assertFalse(cadence.due("socrata", now + dt.timedelta(hours=23)))
                self.assertTrue(cadence.due("socrata", now + dt.timedelta(hours=24)))


class TestAnomaly(unittest.TestCase):
    def _card(self, values: list[float]) -> dict:
        return {
            "indicator": "ct_unemployment",
            "answer_values": {"value": values[-1], "rank": 2},
            "chart": {"data": {"values": [
                {"date": f"2026-{i:02d}", "value": v}
                for i, v in enumerate(values, start=1)
            ]}},
        }

    def test_mad_outlier_is_flagged(self):
        values = [5.0 + (i % 2) * 0.1 for i in range(20)] + [9.0]
        flag = anomaly.detect(self._card(values))
        self.assertIsNotNone(flag)
        self.assertEqual(flag["kind"], "trend")

    def test_normal_value_is_not_flagged(self):
        values = [5.0 + (i % 3) * 0.1 for i in range(30)]
        self.assertIsNone(anomaly.detect(self._card(values)))

    def test_rank_move_of_three_is_flagged(self):
        old = {"indicator": "unemployment", "answer_values": {"rank": 5}}
        new = {"indicator": "unemployment", "answer_values": {"rank": 2}}
        flag = anomaly.detect(new, old)
        self.assertEqual(flag["kind"], "rank")

    def test_second_probe_confirms_and_clears(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "pending.json"
            with mock.patch.object(anomaly, "PENDING_PATH", path):
                flag = {"kind": "weather", "value": 7.1, "detail": "x"}
                self.assertFalse(anomaly.confirmed("abc", flag))
                anomaly.hold("abc", flag)
                self.assertTrue(anomaly.confirmed("abc", flag))
                self.assertFalse(anomaly.confirmed(
                    "abc", {"kind": "weather", "value": 9.0}))
                anomaly.clear("abc")
                self.assertFalse(anomaly.confirmed("abc", flag))


class TestRevisionKind(unittest.TestCase):
    def test_margin_only_change(self):
        old = {"answer_values": {"date": "2025", "value": 1679}}
        new = {"answer_values": {"date": "2025", "value": 1679, "moe": 26}}
        self.assertEqual(run._revision_kind(old, new), "margin")

    def test_value_change(self):
        old = {"answer_values": {"date": "2024", "value": 1550}}
        new = {"answer_values": {"date": "2025", "value": 1679}}
        self.assertEqual(run._revision_kind(old, new), "value")


class TestCensusMargins(unittest.TestCase):
    def test_direct_margin_is_parsed(self):
        rows = [
            ["NAME", "B25113_001E", "B25113_001M", "state"],
            ["Connecticut", "1679", "26", "09"],
        ]
        spec = {"value": "B25113_001E", "margin": "B25113_001M"}
        values, margins = census1yr._values(rows, spec)
        self.assertEqual(values["09"], 1679.0)
        self.assertEqual(margins["09"], 26.0)

    def test_ratio_margin_is_computed(self):
        rows = [
            ["NAME", "B17020_002E", "B17020_001E", "B17020_002M",
             "B17020_001M", "state"],
            ["Connecticut", "326434", "3585734", "21610", "2172", "09"],
        ]
        spec = {"num": "B17020_002E", "den": "B17020_001E", "per": 100,
                "num_margin": "B17020_002M", "den_margin": "B17020_001M"}
        values, margins = census1yr._values(rows, spec)
        self.assertAlmostEqual(values["09"], 9.10, places=2)
        self.assertGreater(margins["09"], 0.5)
        self.assertLess(margins["09"], 0.8)


class TestDeskQuestionTypes(unittest.TestCase):
    def test_current_feed_has_diverse_types(self):
        feed = json.loads((ROOT / "output" / "cards.json").read_text())
        qs = angles.desk_questions(feed["cards"])
        types = {q.get("type") for q in qs}
        self.assertIn("claim_check", types)
        self.assertIn("streak", types)
        self.assertIn("anomaly", types)

    def test_attention_breaks_ties_within_type(self):
        feed = json.loads((ROOT / "output" / "cards.json").read_text())
        cards = feed["cards"]
        h = next(c for c in cards if c.get("indicator") == "housing_permits")
        scores = [{"id": h["id"], "score": 9.0, "votes": 1, "sees": 1}]
        with mock.patch.object(questions, "reader_attention", return_value=scores):
            qs = angles.desk_questions(cards)
        followups = [q for q in qs if q.get("type") == "followup"]
        self.assertTrue(followups)
        self.assertEqual(followups[0]["story_id"], h["id"])
        self.assertEqual(followups[0]["attention"], 9.0)


class TestFiscalMetricScaling(unittest.TestCase):
    """OPM stores 'Tax exempt property as a percent of total' as a 0-1
    fraction; rounding before scaling made the card read 0% statewide."""

    def test_scale_and_precision(self):
        fx = json.loads((ROOT / "fixtures" / "fiscal_metric_pct.json").read_text())
        cfg = {"id": "tax_exempt_share", "socrata_id": "xgef-f6jp",
               "metric": "Tax exempt property as a percent of total",
               "scale": 100, "precision": 1, "suffix": "%",
               "unit": "percent", "topic": "local-finance",
               "question": "Where is the largest share of Connecticut property tax-exempt?",
               "answer": "{top_town} had {value} of its total property assessment "
                         "listed as tax-exempt in {latest_year}, the highest of "
                         "{n} Connecticut towns (statewide median: {state})."}
        res = socrata.fiscal_metric(cfg, fixture=fx)
        self.assertEqual(res["n"], 3)
        self.assertEqual(res["top"], {"town": "Mansfield", "value": 60.1})
        self.assertEqual(res["state_value"], 33.5)
        card = card_builder.from_local_rank(cfg, {"question_override": cfg["question"]}, res)
        self.assertIn("Mansfield had 60.1%", card["answer_text"])
        self.assertIn("statewide median: 33.5%", card["answer_text"])

    def test_debt_per_capita_divides_and_filters_sub_entities(self):
        fx = json.loads((ROOT / "fixtures" / "ej6f_y2wf_debt.json").read_text())
        cfg = {"id": "municipal_debt_per_capita", "socrata_id": "ej6f-y2wf",
               "unit": "USD", "prefix": "$",
               "debt_column": "bonded_long_term_debt",
               "population_column": "population_state_dept_of_public_health",
               "topic": "local-finance",
               "question": "Which Connecticut towns carry the most bonded debt per resident?",
               "answer": "At the end of fiscal {latest_year}, {top_town} carried ${value} "
                         "in bonded long-term debt per resident, the highest of {n} "
                         "Connecticut towns (statewide town median: ${state})."}
        res = socrata.debt_per_capita(cfg, fixture=fx)
        self.assertEqual(res["n"], 3)
        self.assertEqual(res["top"], {"town": "West Hartford", "value": 7028})
        self.assertEqual(res["state_value"], 2655)
        card = card_builder.from_local_rank(
            cfg, {"question_override": cfg["question"]}, res)
        self.assertIn("West Hartford carried $7,028", card["answer_text"])
        self.assertIn("statewide town median: $2,655", card["answer_text"])


if __name__ == "__main__":
    unittest.main()
