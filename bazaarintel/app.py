"""BazaarIntel Supplier Finder — Build step 3: FastAPI app.

One HTML page:
  (1) Form for product model + quantity
  (2) Comparison table with phone, email, city, price, MOQ, discounts, source links
  (3) Per supplier: draft quote message with copy button
  (4) Box to paste each supplier's reply + a button that compares replies and
      drafts a counter-offer (only figures from pasted replies are quoted)
  "Load sample replies" button inserts SIMULATED replies (Supplier A, B, C).

No SQLite. No auto-sending.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from pipeline import SITES, scrape_site, draft_quote_requests

app = FastAPI(title="BazaarIntel Supplier Finder")

LLM_CACHE = Path(__file__).resolve().parent / ".llm_cache"
LLM_CACHE.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# LLM helpers (OpenRouter, OpenAI-compatible /chat/completions)
# ---------------------------------------------------------------------------

def _llm_cache_key(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _llm_cached(key: str) -> Any | None:
    p = LLM_CACHE / f"{key}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _llm_save(key: str, value: Any) -> None:
    (LLM_CACHE / f"{key}.json").write_text(json.dumps(value, indent=2), encoding="utf-8")


def _llm_settings() -> tuple[str, str, str]:
    base_url = os.environ.get("LLM_BASE_URL", "").rstrip("/")
    api_key = os.environ.get("LLM_API_KEY", "")
    model = os.environ.get("LLM_MODEL", "")
    return base_url, api_key, model


def _parse_site_blocks(content: str, sites: list[str]) -> dict[str, str]:
    """Parse counter-offer text into {site: message}.

    Tries strict === SITE: url === blocks first. If a site is missing,
    falls back to finding the site URL as a substring and taking text
    after it until the next site URL or end of text.
    """
    offers: dict[str, str] = {}
    if not content:
        for s in sites:
            offers[s] = "(no draft produced — please write manually)"
        return offers

    # --- Strict parsing: === SITE: url === blocks ---
    current_site: str | None = None
    parts: list[str] = []
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("=== SITE:"):
            if current_site is not None:
                offers[current_site] = "\n".join(parts).strip()
            # Extract the URL after "SITE:"
            after = stripped.split("===", 1)[1] if "===" in stripped else ""
            after = after.replace("SITE:", "").strip()
            # Match against known sites (exact or contained)
            matched = None
            for s in sites:
                if s in after or after in s:
                    matched = s
                    break
            current_site = matched or after
            parts = []
        elif current_site is not None:
            parts.append(line)
    if current_site is not None:
        offers[current_site] = "\n".join(parts).strip()

    # --- Lenient fallback: find site URLs as substrings ---
    for s in sites:
        if s in offers and len(offers[s]) > 20:
            continue
        idx = content.find(s)
        if idx == -1:
            offers.setdefault(s, "(no draft produced — please write manually)")
            continue
        # Take text from this site URL to the next site URL or end
        after = content[idx + len(s):]
        next_idx = len(after)
        for other in sites:
            if other == s:
                continue
            oidx = after.find(other)
            if oidx != -1 and oidx < next_idx:
                next_idx = oidx
        segment = after[:next_idx].strip()
        # Skip leading punctuation/whitespace
        segment = segment.lstrip(":\n\r- ")
        if segment and len(segment) > 20:
            offers[s] = segment
        else:
            offers.setdefault(s, "(no draft produced — please write manually)")

    return offers


def _call_llm(
    messages: list[dict[str, str]], sites: list[str], *, max_tokens: int = 3000
) -> dict[str, str]:
    """Call OpenRouter /chat/completions with caching + one 429 retry."""
    base_url, api_key, model = _llm_settings()
    if not base_url or not api_key or not model:
        return {s: "LLM not configured (set LLM_BASE_URL, LLM_API_KEY, LLM_MODEL in .env)" for s in sites}

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": max_tokens,
    }
    key = _llm_cache_key(payload)
    cached = _llm_cached(key)
    if cached is not None:
        return cached

    import requests

    url = f"{base_url}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    last_err: Exception | None = None
    for attempt in range(2):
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
            content = msg.get("content") or ""
            if not content and msg.get("reasoning"):
                content = msg["reasoning"]
            result = _parse_site_blocks(content, sites)
            _llm_save(key, result)
            return result

        last_err = Exception(f"LLM error ({r.status_code}): {r.text[:200]}")
        break

    return {s: f"LLM draft failed: {last_err}" for s in sites}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def home():
    return HTMLResponse(_HTML_PAGE)


@app.post("/api/run")
async def run(request: Request):
    """Scrape suppliers + draft quote requests. Returns JSON for the page."""
    body = await request.json()
    product_model = (body.get("product") or "").strip()
    try:
        quantity = int(body.get("quantity") or 1)
    except (TypeError, ValueError):
        quantity = 1

    suppliers: list[dict[str, Any]] = []
    for site in SITES:
        suppliers.append(scrape_site(site, product_model))

    messages = draft_quote_requests(suppliers, product_model, quantity)

    return JSONResponse(
        {
            "product_model": product_model,
            "quantity": quantity,
            "suppliers": suppliers,
            "quote_requests": messages,
        }
    )


@app.post("/api/counter-offer")
async def counter_offer(request: Request):
    """Compare pasted supplier replies and draft counter-offers.

    Only figures that appear in the pasted replies are quoted.
    """
    body = await request.json()
    replies: dict[str, str] = body.get("replies") or {}
    product_model = (body.get("product_model") or "").strip()
    try:
        quantity = int(body.get("quantity") or 1)
    except (TypeError, ValueError):
        quantity = 1

    sites = list(replies.keys())

    lines: list[str] = [
        "You are a procurement assistant drafting counter-offers to suppliers.",
        f"Product: {product_model}. Quantity: {quantity}.",
        "CRITICAL RULE: Only quote prices, MOQs, discounts, or figures that appear in the suppliers'",
        "pasted replies below. Do NOT invent any prices or numbers. If a figure is not in a reply,",
        "write 'not listed'.",
        "Draft ONE professional counter-offer message per supplier below.",
        "Reply ONLY in this exact format, using the EXACT site URL shown:",
    ]
    for site in sites:
        lines.append(f"=== SITE: {site} ===")
        lines.append("<counter-offer body for this supplier>")
    lines.append("")
    lines.append("Supplier replies:")
    for site in sites:
        lines.append(f"- {site}:")
        lines.append(f"  {replies[site]}")
    lines.append(
        "Each counter-offer should propose terms based only on the numbers in that supplier's reply."
    )

    messages = [
        {"role": "system", "content": "You are a helpful procurement assistant."},
        {"role": "user", "content": "\n".join(lines)},
    ]

    offers = _call_llm(messages, sites, max_tokens=8000)
    return JSONResponse({"counter_offers": offers})


# ---------------------------------------------------------------------------
# HTML page (inline, single file)
# ---------------------------------------------------------------------------

_HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Supplier Finder</title>
<style>
  * { box-sizing: border-box; }
  body { font-family: system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
         max-width: 1100px; margin: 2rem auto; padding: 0 1rem; line-height: 1.55; color: #222; }
  h1 { font-size: 1.6rem; margin: 0 0 1rem 0; }
  h2 { font-size: 1.2rem; margin: 1.5rem 0 0.5rem 0; border-bottom: 2px solid #ddd; padding-bottom: 0.25rem; }
  .section { margin: 1.5rem 0; padding: 1rem 1.25rem; border: 1px solid #ddd; border-radius: 8px; background: #fbfbfb; }
  .hidden { display: none !important; }
  table { border-collapse: collapse; width: 100%; margin: 0.75rem 0; font-size: 0.9rem; }
  th, td { border: 1px solid #bbb; padding: 0.5rem 0.75rem; text-align: left; vertical-align: top; }
  th { background: #eee; font-weight: 700; }
  input, textarea, select { padding: 0.4rem; font-size: 0.9rem; }
  button { padding: 0.5rem 1rem; font-size: 0.9rem; cursor: pointer; margin: 0.25rem 0.25rem 0 0;
           border: 1px solid #999; border-radius: 4px; background: #f5f5f5; }
  button.primary { background: #0066cc; color: #fff; border-color: #0066cc; }
  button.primary:hover { background: #0052a3; }
  button.secondary { background: #fff; }
  button.secondary:hover { background: #eef; }
  button:disabled { opacity: 0.55; cursor: not-allowed; }
  textarea { width: 100%; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.85rem; }
  .label { font-weight: 700; color: #333; }
  .not-listed { color: #888; font-style: italic; }
  .source-link { color: #0066cc; text-decoration: none; word-break: break-all; }
  .source-link:hover { text-decoration: underline; }
  .simulated { color: #b00020; font-weight: 700; }
  .draft-box { border: 1px solid #ddd; padding: 0.75rem; margin: 0.5rem 0; border-radius: 6px; background: #fff; }
  .reply-box { border: 1px solid #ddd; padding: 0.75rem; margin: 0.5rem 0; border-radius: 6px; background: #fff; }
  .counter-result { border: 1px solid #0066cc; padding: 1rem; margin: 1rem 0; border-radius: 6px; background: #f0f7ff; }
  #status { margin: 0.5rem 0; font-weight: 700; }
  .small { font-size: 0.85rem; color: #555; }
</style>
</head>
<body>
<h1>&#128269; Supplier Finder</h1>

<div class="section">
  <h2>1. Find Suppliers</h2>
  <form id="runForm" onsubmit="return runPipeline(event)">
    <span class="label">Product model:</span>
    <input type="text" id="product" value="Dell XPS 13" required style="width: 250px; margin-right: 1rem;">
    <span class="label">Quantity:</span>
    <input type="number" id="quantity" value="10" min="1" required style="width: 90px;">
    <button type="submit" class="primary" id="submitBtn">Find Suppliers &amp; Draft Quotes</button>
  </form>
  <div id="status"></div>
</div>

<div id="results" class="hidden">
  <div class="section">
    <h2>2. Comparison Table</h2>
    <table id="comparisonTable">
      <thead>
        <tr>
          <th>Supplier</th><th>Model</th><th>Phone / WhatsApp</th><th>Email</th>
          <th>City</th><th>Published Price</th><th>MOQ</th><th>Bulk Discounts</th><th>Source URL</th>
        </tr>
      </thead>
      <tbody id="tableBody"></tbody>
    </table>
  </div>

  <div class="section">
    <h2>3. Draft Quote Requests</h2>
    <p class="small">Review each draft before sending. Nothing is auto-sent.</p>
    <div id="drafts"></div>
  </div>

  <div class="section">
    <h2>4. Supplier Replies &amp; Counter-Offer</h2>
    <p>Paste each supplier's reply below, then draft a counter-offer.</p>
    <p><strong>Only prices quoted in the pasted replies will be used in the counter-offer.</strong></p>
    <button type="button" class="secondary" id="loadSamples">Load Sample Replies (SIMULATED)</button>
    <div id="replies"></div>
    <button type="button" class="primary" id="counterBtn">Compare Replies &amp; Draft Counter-Offer</button>
    <div id="counterResult" class="hidden counter-result"></div>
  </div>
</div>

<script>
  let currentSuppliers = [];
  let currentMessages = {};
  let currentProduct = "";
  let currentQuantity = 1;

  async function runPipeline(event) {
    event.preventDefault();
    const form = event.target;
    const product = document.getElementById("product").value.trim();
    const quantity = document.getElementById("quantity").value;
    const btn = document.getElementById("submitBtn");
    const status = document.getElementById("status");
    btn.disabled = true;
    status.textContent = "Scraping supplier sites and drafting quotes (this can take a minute)...";

    try {
      const res = await fetch("/api/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ product, quantity }),
      });
      if (!res.ok) throw new Error("Server error: " + res.status);
      const data = await res.json();
      currentSuppliers = data.suppliers || [];
      currentMessages = data.quote_requests || {};
      currentProduct = data.product_model || product;
      currentQuantity = data.quantity || quantity;
      renderResults();
      document.getElementById("results").classList.remove("hidden");
      status.textContent = "Done. " + currentSuppliers.length + " suppliers compared.";
    } catch (err) {
      status.textContent = "Error: " + err.message;
    } finally {
      btn.disabled = false;
    }
  }

  function esc(t) { return String(t ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }

  function renderResults() {
    renderTable();
    renderDrafts();
    renderReplies();
  }

  function renderTable() {
    const tb = document.getElementById("tableBody");
    tb.innerHTML = "";
    const headers = ["supplier_name", "model", "phone", "email", "city", "published_prices", "minimum_order", "bulk_discounts"];
    for (const s of currentSuppliers) {
      const tr = document.createElement("tr");
      for (const h of headers) {
        const td = document.createElement("td");
        let val = s[h];
        if (val === null || val === undefined || val === "") val = "not listed";
        if (val === "not listed") td.className = "not-listed";
        if (h === "phone" && val !== "not listed" && s.whatsapp !== "not listed" && s.whatsapp !== val) {
          val = val + " / " + s.whatsapp;
        }
        td.textContent = val;
        tr.appendChild(td);
      }
      // source URL cell
      const td = document.createElement("td");
      const src = s.source_urls && s.source_urls.supplier_name ? s.source_urls.supplier_name : s.site;
      const a = document.createElement("a");
      a.href = src; a.textContent = src; a.className = "source-link"; a.target = "_blank"; a.rel = "noopener";
      td.appendChild(a);
      tr.appendChild(td);
      tb.appendChild(tr);
    }
  }

  function renderDrafts() {
    const div = document.getElementById("drafts");
    div.innerHTML = "";
    for (const s of currentSuppliers) {
      const box = document.createElement("div");
      box.className = "draft-box";
      const msg = currentMessages[s.site] || "(no draft)";
      box.innerHTML =
        '<div style="font-weight:700; margin-bottom:0.25rem;">' + esc(s.supplier_name) +
        ' <span style="font-weight:400;font-size:0.85rem;color:#555;">&#8226; ' + esc(s.site) + '</span></div>' +
        '<textarea readonly rows="6">' + esc(msg) + '</textarea>' +
        '<button type="button" class="secondary copy-btn" onclick="copyDraft(this)">Copy</button>';
      box.querySelector("textarea").dataset.site = s.site;
      div.appendChild(box);
    }
  }

  function renderReplies() {
    const div = document.getElementById("replies");
    div.innerHTML = "";
    for (const s of currentSuppliers) {
      const box = document.createElement("div");
      box.className = "reply-box";
      box.innerHTML =
        '<div style="font-weight:700; margin-bottom:0.25rem;">' + esc(s.supplier_name) +
        ' <span style="font-weight:400;font-size:0.85rem;color:#555;">&#8226; ' + esc(s.site) + '</span></div>' +
        '<label class="small" style="display:block;margin:0.25rem 0;">Paste supplier reply:</label>' +
        '<textarea rows="4" data-site="' + esc(s.site) + '" placeholder="Paste supplier reply here"></textarea>';
      div.appendChild(box);
    }
  }

  function copyDraft(btn) {
    const ta = btn.parentElement.querySelector("textarea");
    ta.select();
    document.execCommand("copy");
    const old = btn.textContent;
    btn.textContent = "Copied!";
    setTimeout(() => { btn.textContent = old; }, 1200);
  }

  document.getElementById("loadSamples").addEventListener("click", function () {
    const samples = {
      "Supplier A": "Thank you for your inquiry. We can supply 10 units at Rs 150,000 each. MOQ is 5 units. Bulk discount: 5% for orders above 20 units. Lead time 2 weeks.",
      "Supplier B": "We quote Rs 140,000 per unit for the Dell XPS 13. MOQ is 1 unit. No bulk discount published. Delivery in 10 days.",
      "Supplier C": "Price is Rs 155,000 per laptop. MOQ 3 units. 10% bulk discount for 10+ units. Ships within 5 days.",
    };
    const boxes = document.querySelectorAll("#replies textarea");
    const keys = Object.keys(samples);
    boxes.forEach((ta, i) => {
      if (i < keys.length) {
        ta.value = keys[i] + " (SIMULATED): " + samples[keys[i]];
      }
    });
  });

  document.getElementById("counterBtn").addEventListener("click", async function () {
    const btn = document.getElementById("counterBtn");
    const result = document.getElementById("counterResult");
    const replies = {};
    document.querySelectorAll("#replies textarea").forEach((ta) => {
      const site = ta.dataset.site;
      replies[site] = ta.value.trim();
    });
    // filter out empty replies
    const nonEmpty = {};
    for (const k in replies) if (replies[k]) nonEmpty[k] = replies[k];
    if (Object.keys(nonEmpty).length === 0) {
      alert("Please paste at least one supplier reply.");
      return;
    }
    btn.disabled = true;
    result.classList.add("hidden");
    result.innerHTML = "Drafting counter-offer...";
    try {
      const res = await fetch("/api/counter-offer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ replies: nonEmpty, product_model: currentProduct, quantity: currentQuantity }),
      });
      if (!res.ok) throw new Error("Server error: " + res.status);
      const data = await res.json();
      const offers = data.counter_offers || {};
      let html = "<h3>Counter-Offers</h3>";
      for (const site in offers) {
        const s = currentSuppliers.find(x => x.site === site);
        const name = s ? s.supplier_name : site;
        html += '<div class="draft-box"><div style="font-weight:700;margin-bottom:0.25rem;">' +
          esc(name) + ' <span style="font-weight:400;font-size:0.85rem;color:#555;">&#8226; ' + esc(site) + '</span></div>' +
          '<textarea readonly rows="5">' + esc(offers[site]) + '</textarea>' +
          '<button type="button" class="secondary copy-btn" onclick="copyCounter(this)">Copy</button></div>';
      }
      result.innerHTML = html;
      result.classList.remove("hidden");
    } catch (err) {
      result.innerHTML = "<p style='color:#b00020;'>Error: " + esc(err.message) + "</p>";
      result.classList.remove("hidden");
    } finally {
      btn.disabled = false;
    }
  });

  function copyCounter(btn) {
    const ta = btn.parentElement.querySelector("textarea");
    ta.select();
    document.execCommand("copy");
    const old = btn.textContent;
    btn.textContent = "Copied!";
    setTimeout(() => { btn.textContent = old; }, 1200);
  }
</script>
</body>
</html>"""
