import sqlite3
import unittest

from news_agent.analysis import analyze_article
from news_agent.db import init_db


def make_conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_db(conn)
    return conn


class AnalysisTest(unittest.TestCase):
    def test_finance_classification_for_fed_news(self):
        conn = make_conn()
        result = analyze_article(
            conn,
            "Fed signals rates may stay higher as inflation remains sticky",
            "Treasury yields rose and stocks slipped after the comments.",
            {"stocks": [], "crypto": []},
        )
        self.assertEqual(result.category, "finance")
        self.assertIn("rates", result.assets)
        self.assertGreaterEqual(result.impact_score, 50)

    def test_politics_classification_for_sanctions_news(self):
        conn = make_conn()
        result = analyze_article(
            conn,
            "US Senate approves new sanctions package",
            "The government targets energy exports after geopolitical escalation.",
            {"stocks": [], "crypto": []},
        )
        self.assertEqual(result.category, "politics")
        self.assertGreaterEqual(result.impact_score, 40)


if __name__ == "__main__":
    unittest.main()
