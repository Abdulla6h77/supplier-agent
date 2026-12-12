"""BazaarIntel Supplier Finder — Build step 2.

Usage:
    python pipeline.py "<product model>" <quantity>

Example:
    python pipeline.py "Dell XPS 13" 10

Flow per supplier site:
  1. Scrape the bulk-order page (Olostep /v1/scrapes with llm_extract).
  2. If contact fields are missing, scrape the contact page too.
  3. Max 3 pages per site. Missing data shows as "not listed".
  4. Draft one quote request per supplier via the LLM (OpenRouter,
     OpenAI-compatible /chat/completions), all in one call.
  5. Print a comparison table, save results as JSON, report Olostep + LLM credits.

Never prints API keys. LLM failures fall back to a simple template and never
break the run.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

# Make `import olostep_client` work when run as `python pipeline.py`.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import olostep_client
from olostep_client import scrape_safe, scrape_json, OlostepError, search_links

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

SITES = [
    "https://htsofficial.com",
    "https://nnlaptops.com",
    "https://apexcomputings.com",
    "https://nbkcomputers.com",
    "https://primetraders.pk",
]

MAX_PAGES_PER_SITE = 3

EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "supplier_name": {"type": "string"},
        "model": {"type": "string"},
        "phone": {"type": "string"},
        "whatsapp": {"type": "string"},
        "email": {"type": "string"},
        "city": {"type": "string"},
        "published_prices": {"type": "string"},
        "minimum_order": {"type": "string"},
        "bulk_discounts": {"type": "string"},
    },
}

# ---------------------------------------------------------------------------
# Supplier discovery (uses Olostep /v1/searches)
# ---------------------------------------------------------------------------

EXCLUDE_DOMAINS = {
    # Social media / messaging
    "facebook.com", "instagram.com", "twitter.com", "x.com", "linkedin.com",
    "youtube.com", "tiktok.com", "pinterest.com", "snapchat.com", "reddit.com",
    "whatsapp.com", "t.me",
    # Marketplaces / classifieds / directories (not direct suppliers)
    "olx.com.pk", "olx.com", "daraz.com.pk", "daraz.com", "amazon.com",
    "amazon.in", "ebay.com", "aliexpress.com", "alibaba.com",
    "yellowpages.com", "justdial.com", "tradeindia.com", "indiamart.com",
    "exporthub.com", "kompass.com", "europages.co.uk",
    "oglob.com", "pakwheels.com", "zameen.com",
}


def _domain(url: str) -> str:
    """Return the registered domain lowercased (e.g. nnlaptops.com)."""
    try:
        host = urlparse(url).netloc.lower()
    except Exception:
        host = url.lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _is_excluded(url: str, title: str = "", description: str = "") -> bool:
    """True if the URL is a directory, social page, marketplace, or non-supplier."""
    d = _domain(url)
    if d in EXCLUDE_DOMAINS:
        return True
    text = f"{title} {description} {url}".lower()
    directory_signals = [
        "directory", "yellow pages", "yellowpages", "classified", "classifieds",
        "listing", "listings", "business directory", "b2b directory",
        "top 10", "best ", "review", "vs ", "alternative", "compare",
    ]
    if any(sig in text for sig in directory_signals):
        return True
    return False


def discover_suppliers(product_model: str) -> list[str]:
    """Discover supplier URLs for the product in Pakistan via Olostep search.

    Skips directories, social media, marketplaces and non-Pakistani sites.
    Keeps one result per domain. Returns up to 5 URLs.
    """
    query = f"{product_model} supplier Pakistan price wholesale"
    links = search_links(query, limit=25) or []
    seen: set[str] = set()
    results: list[str] = []
    for link in links:
        url = link.get("url", "")
        title = link.get("title", "") or ""
        description = link.get("description", "") or ""
        if not url:
            continue
        d = _domain(url)
        if d in seen:
            continue
        if _is_excluded(url, title, description):
            continue
        # Prefer Pakistani sites (.pk) or sites mentioning Pakistan.
        is_pak = d.endswith(".pk") or "pakistan" in (title + " " + description).lower()
        if not is_pak:
            continue
        seen.add(d)
        results.append(url)
        if len(results) >= 5:
            break
    return results


BULK_ORDER_PATHS = [
    "/bulk-order",
    "/bulk-orders",
    "/bulk-order/",
    "/bulk-orders/",
    "/pages/bulk-order",
    "/pages/bulk-orders",
    "/wholesale",
    "/wholesale/",
]

CONTACT_PATHS = [
    "/contact",
    "/contact-us",
    "/contact/",
    "/contact-us/",
    "/pages/contact",
    "/pages/contact-us",
]

CACHE_DIR = Path(__file__).resolve().parent / ".llm_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

RESULTS_FILE = Path(__file__).resolve().parent / "supplier_results.json"

# ---------------------------------------------------------------------------
# Olostep scraping
# ---------------------------------------------------------------------------

def _candidate_urls(site: str) -> list[tuple[str, str]]:
    """Return (url, page_type) candidates: bulk-order first, then contact."""
    base = site.rstrip("/")
    cands: list[tuple[str, str]] = []
    for p in BULK_ORDER_PATHS:
        cands.append((base + p, "bulk_order"))
    for p in CONTACT_PATHS:
        cands.append((base + p, "contact"))
    return cands


def _normalize_model(model: str) -> str:
    """Normalize a model number for comparison (strip spaces, dashes, slashes, case)."""
    if not model:
        return ""
    return (
        model.strip()
        .upper()
        .replace(" ", "")
        .replace("-", "")
        .replace("/", "")
        .replace("_", "")
    )


def _model_matches(requested: str, extracted: str | None) -> bool:
    """True only if the extracted model is the requested model.

    Catalogue-wide price ranges or different models do not match.
    """
    if not extracted:
        return False
    r = _normalize_model(requested)
    e = _normalize_model(extracted)
    if not r or not e:
        return False
    return r == e or r in e or e in r


def _extract_fields(
    data: dict[str, Any] | None, product_model: str | None = None
) -> dict[str, str]:
    """Pull extracted fields out of an Olostep scrape response.

    A price is kept only when the page's model matches the requested model.
    Catalogue-wide ranges and different models show as "not listed".
    """
    fields = {
        "supplier_name": "not listed",
        "model": "not listed",
        "phone": "not listed",
        "whatsapp": "not listed",
        "email": "not listed",
        "city": "not listed",
        "published_prices": "not listed",
        "minimum_order": "not listed",
        "bulk_discounts": "not listed",
    }
    if not data:
        return fields
    result = data.get("result") or {}
    content = result.get("json_content")
    if content is None:
        return fields
    try:
        extracted = json.loads(content) if isinstance(content, str) else content
    except (json.JSONDecodeError, TypeError):
        return fields
    if not isinstance(extracted, dict):
        return fields
    for key in fields:
        val = extracted.get(key)
        if val:  # non-empty string
            fields[key] = str(val)

    # Price model-gating: only keep a price when it's for the requested model.
    if product_model:
        page_model = fields.get("model", "not listed")
        if not _model_matches(
            product_model,
            page_model if page_model != "not listed" else None,
        ):
            fields["published_prices"] = "not listed"
    return fields


def scrape_site(
    site: str, product_model: str | None = None, saved: bool = False
) -> dict[str, Any]:
    """Scrape up to 3 pages for one supplier site.

    A price is kept only when the page's model matches `product_model`;
    otherwise it shows as "not listed" and similar models are kept separate.

    `saved` marks suppliers that come from the built-in fallback list rather
    than from live Olostep discovery.
    """
    result: dict[str, Any] = {
        "site": site,
        "saved": saved,
        "supplier_name": "not listed",
        "model": "not listed",
        "phone": "not listed",
        "whatsapp": "not listed",
        "email": "not listed",
        "city": "not listed",
        "published_prices": "not listed",
        "minimum_order": "not listed",
        "bulk_discounts": "not listed",
        "source_urls": {},
        "pages_scraped": [],
        "errors": [],
    }

    pages = 0
    for url, page_type in _candidate_urls(site):
        if pages >= MAX_PAGES_PER_SITE:
            break
        # Stop early once we have the key contact fields (price is model-gated).
        if all(
            result[k] != "not listed"
            for k in ("supplier_name", "phone", "email", "city")
        ):
            break

        pages += 1
        data, err = scrape_safe(url, schema=EXTRACT_SCHEMA)
        if err:
            result["errors"].append(f"{page_type} {url}: {err}")
            continue

        result["pages_scraped"].append({"url": url, "type": page_type})
        fields = _extract_fields(data, product_model)

        for key, val in fields.items():
            if key in ("source_urls", "pages_scraped", "errors"):
                continue
            if val != "not listed" and result[key] == "not listed":
                result[key] = val
                result["source_urls"][key] = url

    return result


# ---------------------------------------------------------------------------
# LLM quote drafting (OpenRouter, OpenAI-compatible)
# ---------------------------------------------------------------------------

def _llm_cache_key(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _llm_cache_path(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def _llm_cached_get(key: str) -> Any | None:
    path = _llm_cache_path(key)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _llm_cached_set(key: str, value: Any) -> None:
    _llm_cache_path(key).write_text(json.dumps(value, indent=2), encoding="utf-8")


def draft_quote_requests(
    suppliers: list[dict[str, Any]], product_model: str, quantity: int
) -> dict[str, str]:
    """Draft one quote request per supplier in a single LLM call.

    Returns {site: message}. Falls back to a template on any LLM failure.
    Results are cached on disk by request payload. One retry on 429.
    """
    base_url = os.environ.get("LLM_BASE_URL", "").rstrip("/")
    api_key = os.environ.get("LLM_API_KEY", "")
    model = os.environ.get("LLM_MODEL", "")

    if not base_url or not api_key or not model:
        return _template_messages(suppliers, product_model, quantity)

    # Build cache key from the full request (deterministic, never logs keys).
    payload = {
        "model": model,
        "messages": _build_llm_messages(suppliers, product_model, quantity),
        "temperature": 0.4,
        "max_tokens": 4000,
    }
    key = _llm_cache_key(payload)
    cached = _llm_cached_get(key)
    if cached is not None:
        return cached

    url = f"{base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    import requests

    last_err: Exception | None = None
    for attempt in range(2):  # one retry
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=90)
        except requests.RequestException as exc:
            last_err = exc
            if attempt == 0:
                time.sleep(2)
                continue
            break

        if r.status_code == 429:
            last_err = Exception(f"LLM rate limited (429): {r.text[:200]}")
            if attempt == 0:
                time.sleep(4)
                continue
            break

        if r.status_code == 200:
            data = r.json()
            try:
                msg = data["choices"][0]["message"]
            except (KeyError, IndexError, TypeError):
                msg = {}
            # Nemotron-style reasoning models put text in "reasoning";
            # standard models put it in "content". Try both.
            content = msg.get("content") or ""
            if not content and msg.get("reasoning"):
                content = msg["reasoning"]
            messages = _parse_llm_messages(content, suppliers)
            # Fill in any supplier the LLM didn't cover, or whose draft is
            # empty/truncated, with a template so every supplier gets a
            # usable quote draft.
            for s in suppliers:
                draft = messages.get(s["site"], "")
                if not draft or len(draft.strip()) < 20:
                    messages[s["site"]] = _template_single(s, product_model, quantity)
            _llm_cached_set(key, messages)
            return messages

        last_err = Exception(f"LLM error ({r.status_code}): {r.text[:200]}")
        break

    # LLM failed → fall back to template, never break the run.
    return _template_messages(suppliers, product_model, quantity)


def _build_llm_messages(
    suppliers: list[dict[str, Any]], product_model: str, quantity: int
) -> list[dict[str, str]]:
    lines = [
        "You draft professional quote-request emails to suppliers.",
        f"Product: {product_model}. Quantity: {quantity}.",
        "Write ONE concise quote request per supplier below.",
        "Reply ONLY with this exact format:",
        "=== SITE: <site url> ===",
        "<email body>",
        "",
        "Suppliers (name, phone, email, city, price, MOQ, discounts):",
    ]
    for s in suppliers:
        lines.append(
            f"- {s['site']}: {s['supplier_name']} | phone={s['phone']} | "
            f"email={s['email']} | city={s['city']} | price={s['published_prices']} | "
            f"moq={s['minimum_order']} | discounts={s['bulk_discounts']}"
        )
    lines.append(
        "Each email should ask for price, availability, MOQ, bulk discounts, "
        "lead time, and payment terms for the given quantity."
    )
    return [
        {"role": "system", "content": "You are a helpful procurement assistant."},
        {"role": "user", "content": "\n".join(lines)},
    ]


def _parse_llm_messages(
    content: str, suppliers: list[dict[str, Any]]
) -> dict[str, str]:
    """Parse the LLM's === SITE: url === blocks into {site: message}."""
    messages: dict[str, str] = {}
    if not content:
        return messages
    current_site: str | None = None
    current_parts: list[str] = []
    for line in content.splitlines():
        if line.strip().startswith("=== SITE:"):
            if current_site is not None:
                messages[current_site] = "\n".join(current_parts).strip()
            current_site = line.split("===", 2)[1].strip().replace("SITE:", "").strip()
            current_parts = []
        elif current_site is not None:
            current_parts.append(line)
    if current_site is not None:
        messages[current_site] = "\n".join(current_parts).strip()
    return messages or _template_messages(
        suppliers, "", 0
    )  # fallback if parsing failed


def _template_messages(
    suppliers: list[dict[str, Any]], product_model: str, quantity: int
) -> dict[str, str]:
    """Simple per-supplier template when the LLM is unavailable."""
    out: dict[str, str] = {}
    for s in suppliers:
        out[s["site"]] = _template_single(s, product_model, quantity)
    return out


def _template_single(
    s: dict[str, Any], product_model: str, quantity: int
) -> str:
    """Single-supplier template message."""
    return (
        f"Subject: Quote Request — {product_model} x {quantity}\n\n"
        f"Dear {s['supplier_name']},\n\n"
        f"We are interested in purchasing {quantity} unit(s) of {product_model}.\n\n"
        f"Please confirm:\n"
        f"- Unit price and total price\n"
        f"- Minimum order quantity (listed: {s['minimum_order']})\n"
        f"- Bulk discounts\n"
        f"- Lead time and payment terms\n"
        f"- Contact: {s['phone']} / {s['email']} ({s['city']})\n\n"
        f"Source: {s['site']}\n\n"
        "Best regards,\nProcurement Team"
    )


# ---------------------------------------------------------------------------
# Display / output
# ---------------------------------------------------------------------------

FIELD_ORDER = [
    ("supplier_name", "Supplier"),
    ("model", "Model"),
    ("phone", "Phone / WhatsApp"),
    ("email", "Email"),
    ("city", "City"),
    ("published_prices", "Published Price"),
    ("minimum_order", "MOQ"),
    ("bulk_discounts", "Bulk Discounts"),
    ("saved", "Saved"),
]


def print_comparison_table(
    suppliers: list[dict[str, Any]], messages: dict[str, str]
) -> None:
    """Print an aligned text comparison table."""
    col_widths = {key: len(label) for key, label in FIELD_ORDER}
    col_widths["site"] = len("Site")
    for s in suppliers:
        col_widths["site"] = max(col_widths["site"], len(s["site"]))
        for key, _ in FIELD_ORDER:
            col_widths[key] = max(col_widths[key], len(str(s.get(key, "not listed"))))

    header = " | ".join(
        label.ljust(col_widths[key]) for key, label in FIELD_ORDER
    )
    print("\n" + "=" * len(header))
    print("SUPPLIER COMPARISON")
    print("=" * len(header))
    print(" | ".join("Site".ljust(col_widths["site"])) + " | " + header)
    print("-" * len(header))
    for s in suppliers:
        row = " | ".join(str(s.get(key, "not listed")).ljust(col_widths[key]) for key, _ in FIELD_ORDER)
        print(s["site"].ljust(col_widths["site"]) + " | " + row)
    print("=" * len(header))

    print("\nDRAFT QUOTE REQUESTS (review before sending — nothing is auto-sent):")
    print("-" * len(header))
    for s in suppliers:
        print(f"\n--- {s['site']} ({s['supplier_name']}) ---")
        print(messages.get(s["site"], "(no draft)")[:800])


def save_results(
    suppliers: list[dict[str, Any]],
    messages: dict[str, str],
    product_model: str,
    quantity: int,
    credits: dict[str, int],
) -> None:
    """Save everything to supplier_results.json."""
    out = {
        "product_model": product_model,
        "quantity": quantity,
        "credits": credits,
        "suppliers": suppliers,
        "quote_requests": messages,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    RESULTS_FILE.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nResults saved to {RESULTS_FILE}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print("Usage: python pipeline.py \"<product model>\" <quantity>")
        print('Example: python pipeline.py "Dell XPS 13" 10')
        return 1

    product_model = argv[1]
    try:
        quantity = int(argv[2])
    except ValueError:
        print("Quantity must be an integer.")
        return 1

    print(f"Product: {product_model} | Quantity: {quantity}")
    print("Loading keys from .env (never printed)...\n")

    # ---- Step 1: discover suppliers via Olostep search ----
    discovered = discover_suppliers(product_model)
    print(f"Discovered {len(discovered)} supplier(s) via Olostep search.")

    # If fewer than 3 discovered, fill from the built-in list as "saved suppliers".
    saved_sites: list[str] = []
    if len(discovered) < 3:
        seen = {_domain(s) for s in discovered}
        for site in SITES:
            if _domain(site) in seen:
                continue
            discovered.append(site)
            saved_sites.append(site)
            seen.add(_domain(site))
            if len(discovered) >= 5:
                break
    if saved_sites:
        print(f"Filling with {len(saved_sites)} saved supplier(s) from built-in list.")

    # ---- Step 2: scrape each supplier site ----
    suppliers: list[dict[str, Any]] = []
    olostep_credits = 0
    saved_domains = {_domain(s) for s in saved_sites}
    for site in discovered:
        saved = _domain(site) in saved_domains
        print(f"Scraping {site} {'(saved)' if saved else ''} ...")
        site_data = scrape_site(site, product_model, saved=saved)
        suppliers.append(site_data)
        # Olostep credits are returned per scrape; aggregate from cache metadata.
        for pg in site_data.get("pages_scraped", []):
            # Each scrape response includes credits_consumed; we re-read from cache.
            cached = olostep_client._load_cache(pg["url"])
            if cached and isinstance(cached, dict):
                olostep_credits += cached.get("credits_consumed") or 0

    print_comparison_table(suppliers, {})

    # ---- Step 2: draft quote requests (one LLM call for all suppliers) ----
    print("\nDrafting quote requests via LLM ...")
    messages = draft_quote_requests(suppliers, product_model, quantity)

    # Re-print table with drafts included.
    print_comparison_table(suppliers, messages)

    # ---- Step 3: save + report credits ----
    save_results(suppliers, messages, product_model, quantity, {
        "olostep_scrapes": olostep_credits,
        "note": "LLM credits are billed by OpenRouter; see OpenRouter dashboard.",
    })
    print(f"\nOlostep scrape credits used (approx.): {olostep_credits}")
    print("\nDone. Review the drafts above; nothing was auto-sent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
