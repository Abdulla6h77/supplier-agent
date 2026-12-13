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


class ResearchTests(unittest.TestCase):
    """Simulated transport responses only, with reserved test domains."""

    def row(self, host):
        return dict(site="https://" + host + "/item", email=p.MISSING, phone=p.MISSING,
                    source_urls={}, published_prices=p.MISSING)

    def test_answer_citations_require_verification(self):
        with patch.object(p, "discover_suppliers", return_value=[]), \
             patch.object(p.tools, "answer_sources", return_value=[
                 "https://facebook.com/item", "https://sample.test/item"]) as answer, \
             patch.object(p, "scrape_site", return_value=None) as verify:
            self.assertEqual(p.find_suppliers("cotton"), ([], 0))
            answer.assert_not_called()
            self.assertEqual(p.find_suppliers("cotton", deep=True), ([], 1))
            answer.assert_called_once()
            verify.assert_called_once_with("https://sample.test/item", "cotton", "Pakistan")

    def test_map_batch_and_budget(self):
        rows = [self.row(host) for host in ("a.test", "b.test", "c.test")]
        urls = ["https://a.test/contact", "https://b.test/contact"]
        pages = [(url, {"markdown_content": "office@" + p._domain(url)}) for url in reversed(urls)]
        with patch.object(p.tools, "_load_cache", return_value=None), \
             patch.object(p.tools, "map_urls", side_effect=[[u] for u in urls]), \
             patch.object(p.tools, "batch_contacts", return_value=pages) as batch, \
             patch.object(p, "discover_suppliers", return_value=[
                 r["site"] for r in rows] + ["https://d.test/product"]), \
             patch.object(p, "scrape_site", side_effect=rows) as check:
            result, _ = p.find_suppliers("cotton", deep=True)
            self.assertEqual(check.call_count, 3)
            batch.assert_called_once_with(urls)
            self.assertEqual(result[0]["email"], "office@a.test")
            self.assertEqual(result[1]["source_urls"]["email"], urls[1])
            self.assertEqual(result[0]["published_prices"], p.MISSING)

    def test_crawl_only_same_host(self):
        row = self.row("a.test")
        pages = [("https://b.test/contact", {"markdown_content": "other@b.test"}),
                 ("https://a.test/contact", {"markdown_content": "office@a.test"})]
        with patch.object(p.tools, "map_urls", return_value=[]), \
             patch.object(p.tools, "crawl_contacts", return_value=pages) as crawl:
            self.assertEqual(p._research_contacts([row], 2, []), 2)
            crawl.assert_called_once_with("https://a.test", 2)
            self.assertEqual(row["email"], "office@a.test")

    def test_map_outage(self):
        row = self.row("a.test")
        with patch.object(p.tools, "map_urls", side_effect=p.OlostepError()):
            self.assertEqual(p._research_contacts([row], 2, []), 0)
            self.assertEqual(row["email"], p.MISSING)

    def test_resume_and_replay(self):
        import tempfile
        from pathlib import Path
        urls = ["https://a.test/contact", "https://b.test/contact"]
        responses = [{"id": "test", "status": "in_progress"},
                     {"status": "completed"},
                     {"items": [{"url": urls[0], "retrieve_id": "test1"}]},
                     {"markdown_content": "office@a.test"}]
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(p.tools, "CACHE_DIR", Path(directory)), \
             patch.object(p.tools, "_optional_request", side_effect=responses) as request, \
             patch.object(p.tools.time, "sleep"):
            with patch.object(p.tools.time, "monotonic", side_effect=[0, 16]):
                with self.assertRaises(p.tools.OlostepTimeoutError):
                    list(p.tools.batch_contacts(urls))
            result = list(p.tools.batch_contacts(urls))
            self.assertEqual(result[0][0], urls[0])
            self.assertEqual(list(p.tools.batch_contacts(urls)), result)
            self.assertEqual(request.call_count, 4)
