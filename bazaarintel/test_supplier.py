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
        with patch.object(p, "discover_suppliers", return_value=["first", "second"]), \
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
