"""Discover and compare up to five product pages for Pakistani retailers."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

# Make `import olostep_client` work when run as `python pipeline.py`.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from olostep_client import scrape_safe, OlostepError, search_links

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MISSING = "Not listed"

EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "supplier_name": {"type": "string"},
        "model": {"type": "string", "description": "Full primary product model with brand and variant code. Empty for category pages."},
        "phone": {"type": "string"},
        "whatsapp": {"type": "string"},
        "email": {"type": "string"},
        "city": {"type": "string"},
        "published_prices": {"type": "string", "description": "Single current selling price with currency verbatim, excluding old prices, installments and ranges."},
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
    "alahdeen.com", "oglob.com", "pakwheels.com", "zameen.com",
}


def _domain(url: str) -> str:
    """Return the registered domain lowercased (e.g. nnlaptops.com)."""
    try:
        host = (urlparse(url).hostname or "").lower().rstrip(".")
    except Exception:
        host = url.lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _is_excluded(url: str, title: str = "", description: str = "") -> bool:
    """True if the URL is a directory, social page, marketplace, or non-supplier."""
    d = _domain(url)
    try:
        parsed = urlparse(url)
        if (parsed.scheme not in ("http", "https") or parsed.username is not None
                or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", d)
                or parsed.port not in (None, 80, 443) or not parsed.path.strip("/")
                or re.search(r"[\s\\]", url)):
            return True
    except ValueError:
        return True
    if any(d == host or d.endswith("." + host) for host in EXCLUDE_DOMAINS):
        return True
    return bool(re.search(
        r"\b(blog|news|forums?|reviews?|directory|classifieds?|marketplace|compare|vs|"
        r"guides?|product-tag|product-category|collections|support|manual|pdf|top 10)\b",
        title + " " + parsed.path, re.I))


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
        if not isinstance(link, dict) or not isinstance(link.get("url"), str):
            continue
        url = link["url"]
        title = link.get("title", "") or ""
        description = link.get("description", "") or ""
        if not isinstance(title, str) or not isinstance(description, str):
            continue
        model_pattern = r"[\s_/-]*".join(map(re.escape, re.split(r"[\s_/-]+", product_model)))
        if not re.search(r"(?<!\w)" + model_pattern + r"(?!\w)", title, re.I):
            continue
        if not re.search(r"/products?/|/laptops/|\b(price|buy|order|stock|pkr|rs|shop|wholesale)\b",
                         url + " " + title + " " + description, re.I):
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


CACHE_DIR = Path(__file__).resolve().parent / ".llm_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

RESULTS_FILE = Path(__file__).resolve().parent / "supplier_results.json"

# ---------------------------------------------------------------------------
# Olostep scraping
# ---------------------------------------------------------------------------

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
    return r == e


def _extract_fields(
    data: dict[str, Any] | None, product_model: str | None = None
) -> dict[str, str]:
    """Pull extracted fields out of an Olostep scrape response.

    A price is kept only when the page's model matches the requested model.
    Catalogue-wide ranges and different models show as "Not listed".
    """
    fields = {
        "supplier_name": "Not listed",
        "model": "Not listed",
        "phone": "Not listed",
        "whatsapp": "Not listed",
        "email": "Not listed",
        "city": "Not listed",
        "published_prices": "Not listed",
        "minimum_order": "Not listed",
        "bulk_discounts": "Not listed",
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
        value = extracted.get(key)
        if isinstance(value, str) and value.strip().lower() not in {
            "", "none", "null", "n/a", "unknown", "-", "not available", "not listed"
        }:
            fields[key] = value.strip()
    if not product_model or not _model_matches(product_model, fields["model"]):
        for key in ("published_prices", "minimum_order", "bulk_discounts"):
            fields[key] = MISSING
    price = fields["published_prices"]
    if not re.fullmatch(r"(?:PKR|Rs\.?|USD|\$)\s*(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?", price, re.I):
        fields["published_prices"] = MISSING
    return fields


def scrape_site(site: str, product_model: str) -> dict[str, Any] | None:
    data, err = scrape_safe(site, schema=EXTRACT_SCHEMA)
    if err or not isinstance(data, dict) or data.get("url", site) != site:
        return None
    result = data.get("result")
    if not isinstance(result, dict):
        return None
    meta = result.get("page_metadata") or {}
    if str(meta.get("status_code")) != "200":
        return None
    fields = _extract_fields(data, product_model)
    model = fields["model"]
    requested = _normalize_model(product_model)
    if not requested or not re.search(
        r"(?<!\w)" + r"[\s_/-]*".join(map(re.escape, re.split(r"[\s_/-]+", product_model)))
        + r"(?!\w)", model, re.I) or fields["model"] == MISSING:
        return None
    markdown = result.get("markdown_content") or ""
    if not markdown or re.search(r"(?im)^# (page not found|404|access denied)", markdown):
        return None
    for key in ("phone", "whatsapp"):
        if re.search(r"0{7}$", re.sub(r"\D", "", fields[key])):
            fields[key] = MISSING
    if not re.search(r"(?i)\b(?:minimum order|moq)\b.{0,25}?" +
                     re.escape(fields["minimum_order"]) + r"\b", markdown):
        fields["minimum_order"] = MISSING
    price = fields["published_prices"]
    if (not any(line.strip(" *\t") == price for line in markdown.replace("\xa0", " ").splitlines())
            or re.search(r"(?i)\bacross \d+ variants|price range|\bstarting (?:from|at)", markdown)):
        fields["published_prices"] = MISSING
    evidence = re.sub(r"\s+", "", markdown.casefold())
    for key, value in fields.items():
        if re.sub(r"\s+", "", value.casefold()) not in evidence:
            fields[key] = MISSING
    if fields["model"] == MISSING or fields["supplier_name"] == MISSING:
        return None
    return dict(fields, site=site, source_urls={
        key: site for key, value in fields.items() if value != MISSING
    })


def find_suppliers(product_model: str):
    suppliers = []
    failed = 0
    for url in discover_suppliers(product_model):
        try:
            row = scrape_site(url, product_model)
        except (ValueError, TypeError, AttributeError, OSError, OlostepError):
            row = None
        if row:
            suppliers.append(row)
        else:
            failed += 1
    return suppliers, failed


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

    if not suppliers:
        return {}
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
    if isinstance(cached, dict) and all(isinstance(cached.get(s["site"]), str) for s in suppliers):
        return cached

    url = f"{base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    import requests

    for attempt in range(2):
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=18)
        except requests.RequestException:
            break
        if r.status_code == 429 and attempt == 0:
            time.sleep(2)
            continue

        if r.status_code == 200:
            try:
                content = r.json()["choices"][0]["message"]["content"]
                if not isinstance(content, str):
                    break
            except (KeyError, IndexError, TypeError, ValueError):
                break
            parsed = _parse_llm_messages(content, suppliers)
            messages = {}
            for supplier in suppliers:
                site = supplier["site"]
                draft = parsed.get(site, "")
                # Keep only questions without figures or assertions.
                questions = [line.strip() for line in draft.splitlines()
                             if re.fullmatch(r"(?:What|Could|Can|Do|Is|Are|How) [a-zA-Z ,'-]{8,140}\?", line.strip())
                             and re.search(r"price|discount|delivery|availability|payment|lead time|minimum", line, re.I)]
                messages[site] = _template_single(supplier, product_model, quantity, questions)
            try:
                _llm_cached_set(key, messages)
            except OSError:
                pass
            return messages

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
        "Write only direct questions, one per line, without figures, offers, "
        "product names or statements. Ask for price, availability, minimum order, "
        "bulk discounts, lead time and payment terms."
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
    return messages


def _template_messages(
    suppliers: list[dict[str, Any]], product_model: str, quantity: int
) -> dict[str, str]:
    """Simple per-supplier template when the LLM is unavailable."""
    out: dict[str, str] = {}
    for s in suppliers:
        out[s["site"]] = _template_single(s, product_model, quantity)
    return out


def _template_single(
    s: dict[str, Any], product_model: str, quantity: int, questions=None
) -> str:
    name = s["supplier_name"] if s["supplier_name"] != MISSING else "Sales Team"
    body = "\n".join(questions or [])
    if not all(term in body.lower() for term in ("price", "minimum", "discount", "lead time", "payment", "availab")):
        body = ("Could you confirm availability, unit price and total price?\n"
                "What are your minimum order, bulk discounts, lead time and payment terms?")
    return (f"Subject: Quote request for {product_model} x {quantity}\n\n"
            f"Dear {name},\n\nWe would like a quote for {quantity} unit(s) of {product_model}.\n"
            f"{body}\n\nThank you.")


# ---------------------------------------------------------------------------
# Display / output
# ---------------------------------------------------------------------------

FIELD_ORDER = [
    ("supplier_name", "Supplier"),
    ("model", "Model"),
    ("phone", "Phone"),
    ("email", "Email"),
    ("city", "City"),
    ("published_prices", "Published Price"),
    ("minimum_order", "MOQ"),
    ("bulk_discounts", "Bulk Discounts"),
    ("whatsapp", "WhatsApp"),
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
            col_widths[key] = max(col_widths[key], len(str(s.get(key, "Not listed"))))

    header = " | ".join(
        label.ljust(col_widths[key]) for key, label in FIELD_ORDER
    )
    print("\n" + "=" * len(header))
    print("SUPPLIER COMPARISON")
    print("=" * len(header))
    print("Site".ljust(col_widths["site"]) + " | " + header)
    print("-" * len(header))
    for s in suppliers:
        row = " | ".join(str(s.get(key, "Not listed")).ljust(col_widths[key]) for key, _ in FIELD_ORDER)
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
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if len(argv) < 3:
        print("Usage: python pipeline.py \"<product model>\" <quantity>")
        print('Example: python pipeline.py "Dell XPS 13" 10')
        return 1

    product_model = argv[1].strip()
    try:
        quantity = int(argv[2])
        if not product_model or quantity < 1:
            raise ValueError
    except ValueError:
        print("Enter a model and positive integer quantity.")
        return 1

    print(f"Product: {product_model} | Quantity: {quantity}")
    print("Loading keys from .env (never printed)...\n")

    # ---- Step 1: discover suppliers via Olostep search ----
    suppliers, skipped = find_suppliers(product_model)
    print(f"Skipped {skipped} unverified pages.")
    messages = draft_quote_requests(suppliers, product_model, quantity)

    # Re-print table with drafts included.
    print_comparison_table(suppliers, messages)

    save_results(suppliers, messages, product_model, quantity, {})
    print("\nDone. Review the drafts above; nothing was auto-sent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
