"""Offline regression checks. No provider requests."""
import unittest
from unittest.mock import patch

import app
import pipeline as p


class SupplierTests(unittest.TestCase):
    def test_exact_model(self):
        self.assertTrue(p._model_matches("Dell XPS 13", "Dell-XPS-13"))
        for other in ("Dell XPS 13 9350", "XPS 13", "Dell XPS 130", None):
            self.assertFalse(p._model_matches("Dell XPS 13", other))

    def test_filter(self):
        self.assertTrue(p._is_excluded("https://m.facebook.com/products/dell"))
        self.assertTrue(p._is_excluded("https://jaycotech.pk/blog/dell"))
        self.assertTrue(p._is_excluded("javascript:void(0)"))

    def test_partial_failure(self):
        with patch.object(p, "discover_suppliers", return_value=["https://first.test", "https://second.test"]), \
             patch.object(p, "scrape_site", side_effect=[p.OlostepError(), {"site": "second"}]):
            self.assertEqual(p.find_suppliers("Dell"), ([{"site": "second"}], 1))

    def test_simulated_comparison(self):
        replies = {"Supplier A": "SIMULATED Rs 150000 each",
                   "Supplier B": "SIMULATED Rs 140,000 per unit",
                   "Supplier C": "SIMULATED MOQ 3000"}
        result = app.counter_offer(app.Comparison(product_model="Dell XPS 13", quantity=10, replies=replies))
        self.assertEqual(result["lowest"], ["Supplier B"])
        self.assertEqual(result["prices"]["Supplier C"], p.MISSING)
        self.assertNotIn("140,000", result["counter_offers"]["Supplier A"])
        self.assertNotIn("Rs", result["counter_offers"]["Supplier C"])

    def test_ambiguous_figures(self):
        for text in ("Rs 150,000 total", "Rs 150,000 to Rs 155,000 each", "0314 4000131"):
            self.assertIsNone(app.unit_price(text))

    def test_invalid_order(self):
        for qty in ("0", "-1", "1.5"):
            with self.assertRaises(app.HTTPException):
                app.Order(quantity=qty).units()

    def test_replan_after_rejections(self):
        urls = [f"https://{i}.test/product" for i in range(10)]
        with patch.object(p, "discover_suppliers", side_effect=[urls[:5], urls[5:], []]) as search, \
             patch.object(p, "scrape_site", return_value=None) as check:
            self.assertEqual(p.find_suppliers("cotton fabric", "Worldwide"), ([], 5))
            self.assertEqual(search.call_count, 3)
            self.assertEqual(check.call_count, 5)
            self.assertEqual(check.call_args_list[2].args[0], urls[5])
            self.assertNotIn("Pakistan", search.call_args.args[1])

    def test_unmodelled_and_market(self):
        self.assertTrue(p._relevant("cotton bags", "Bag made from cotton"))
        self.assertFalse(p._relevant("cotton bags", "plastic bags"))
        self.assertFalse(p._market_match("Lahore", "https://example.pk", "Karachi"))
        self.assertTrue(p._market_match("Worldwide", "https://example.com", ""))
        self.assertFalse(p._model_matches("cotton bags", "cotton bags large"))

    def test_service_strategy(self):
        with patch.object(p, "search_links", return_value=[]) as search:
            self.assertEqual(p.find_suppliers("printing services", "Lahore"), ([], 0))
            self.assertIn("service provider", search.call_args_list[0].args[0])
            self.assertTrue(all("Lahore" in call.args[0] for call in search.call_args_list))
