"""Supplier Finder. Drafts only, no automatic sending."""
import re
from decimal import Decimal

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, StrictInt, StrictStr

from pipeline import find_suppliers, draft_quote_requests, OlostepError, MISSING

app = FastAPI(title="BazaarIntel Supplier Finder")


class Order(BaseModel):
    quantity: StrictInt | StrictStr

    def units(self):
        if not re.fullmatch(r"[1-9]\d{0,8}", str(self.quantity)):
            raise HTTPException(422, "Enter a positive whole quantity.")
        return int(self.quantity)


class Search(Order):
    product: StrictStr


class Comparison(Order):
    product_model: StrictStr
    replies: dict[str, StrictStr]


def model_name(value):
    if not value.strip() or not re.search(r"\w", value) or "\n" in value:
        raise HTTPException(422, "Enter a product model.")
    return value.strip()


@app.get("/", response_class=HTMLResponse)
def home():
    return HTMLResponse(_HTML_PAGE)


@app.post("/api/run")
def run(body: Search):
    product = model_name(body.product)
    quantity = body.units()
    try:
        suppliers, skipped = find_suppliers(product)
    except (OlostepError, ValueError, TypeError, AttributeError, OSError):
        raise HTTPException(502, "Supplier search failed. Check Olostep access and try again.")
    return dict(product_model=product, quantity=quantity, suppliers=suppliers, skipped=skipped,
                quote_requests=draft_quote_requests(suppliers, product, quantity))


UNIT_PRICE = re.compile(
    r"\b(?:Rs\.?|PKR)\s*((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)"
    r"\s*(?:each\b|(?:per\s+|/\s*)(?:unit|piece|laptop|pc)\b)", re.I)


def unit_price(reply):
    if len(re.findall(r"\b(?:Rs|PKR)\b", reply, re.I)) != 1:
        return None
    match = UNIT_PRICE.search(reply)
    if not match:
        return None
    amount = Decimal(match[1].replace(",", ""))
    return amount if amount > 0 else None


@app.post("/api/counter-offer")
def counter_offer(body: Comparison):
    product = model_name(body.product_model)
    quantity = body.units()
    replies = {k: v.strip() for k, v in body.replies.items() if v.strip()}
    if not replies:
        raise HTTPException(422, "Paste at least one reply.")
    prices = {}
    offers = {}
    for site, reply in replies.items():
        price = unit_price(reply)
        if price:
            prices[site] = price
        request = (f"Could you improve on Rs {price:,} per unit?" if price else
                   "Could you offer a better unit price?")
        offers[site] = (f"Thank you for your reply about {product}. {request} "
                        f"Please confirm your best total for {quantity} unit(s), "
                        "including delivery, any bulk discount and lead time.")
    lowest = min(prices.values()) if len(prices) >= 2 else None
    return dict(counter_offers=offers,
                prices={k: f"Rs {prices[k]:,}" if k in prices else MISSING for k in replies},
                lowest=[k for k, v in prices.items() if v == lowest])


_HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Supplier Finder</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@400;600;700&family=IBM+Plex+Sans:wght@400;500;600&display=swap" rel="stylesheet">
<style>
  :root {
    --bg: #F3F6F5;
    --surface: #FFFFFF;
    --text: #16302B;
    --text-muted: #6B7A74;
    --primary: #0F6B55;
    --primary-hover: #0B5544;
    --best: #F2B705;
    --border: #D8E2DD;
    --error: #B3261E;
    --simulated: #B3261E;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html { font-size: 16px; }
  body {
    font-family: "IBM Plex Sans", system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
    margin: 0;
    padding: 0;
    min-height: 100vh;
    font-size: 1rem;
  }
  .page { max-width: 1150px; margin: 0 auto; padding: 1.5rem 1rem; }

  h1, h2, h3, .step, .supplier-name, .counter-item h4 {
    font-family: "Bricolage Grotesque", system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
  }

  /* Step indicator */
  .steps {
    display: flex;
    gap: 0.5rem;
    margin-bottom: 1.5rem;
  }
  .step {
    flex: 1;
    padding: 0.75rem 1rem;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    color: var(--text-muted);
    font-size: 0.95rem;
    text-align: center;
  }
  .step.done { border-color: var(--primary); color: var(--primary); font-weight: 600; }
  .step.current { background: var(--primary); color: #ffffff; border-color: var(--primary); }

  /* Search area */
  .search-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 2rem;
    margin-bottom: 1.5rem;
  }
  .search-card h1 {
    font-size: 1.75rem;
    margin-bottom: 0.5rem;
    color: var(--text);
  }
  .search-card p {
    color: var(--text-muted);
    margin-bottom: 1.5rem;
    font-size: 1rem;
  }
  .search-form {
    display: flex;
    flex-direction: column;
    gap: 1rem;
  }
  @media (min-width: 600px) {
    .search-form { flex-direction: row; align-items: flex-end; }
  }
  .form-group { flex: 1; display: flex; flex-direction: column; gap: 0.5rem; }
  .form-group label {
    font-size: 0.9rem;
    font-weight: 500;
    color: var(--text);
  }
  .form-group input {
    font-family: "IBM Plex Sans", system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
    font-size: 1rem;
    padding: 0.75rem 1rem;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--bg);
    color: var(--text);
  }
  .form-group input:focus {
    outline: 3px solid var(--primary);
    border-color: var(--primary);
  }

  button {
    font-family: "IBM Plex Sans", system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
    font-size: 1rem;
    padding: 0.75rem 1.5rem;
    border: none;
    border-radius: 8px;
    cursor: pointer;
    font-weight: 500;
  }
  button:focus { outline: 3px solid var(--primary); }
  button.primary {
    background: var(--primary);
    color: #ffffff;
  }
  button.primary:hover { background: var(--primary-hover); }
  button.primary:disabled { opacity: 0.6; cursor: not-allowed; }
  button.secondary {
    background: var(--surface);
    color: var(--text);
    border: 1px solid var(--border);
  }
  button.secondary:hover { background: #F0F4F2; }
  button.secondary:focus { outline: 3px solid var(--primary); }
  button.copied {
    background: var(--primary);
    color: #ffffff;
  }
  button.whatsapp {
    background: var(--primary);
    color: #ffffff;
  }
  button.whatsapp:hover { background: var(--primary-hover); }

  /* Status messages */
  #status { margin: 1rem 0; font-size: 0.95rem; color: var(--text-muted); }
  .error-msg { color: var(--error); margin: 1rem 0; }

  /* Loading overlay (no fake progress) */
  .loading-overlay {
    position: fixed; inset: 0;
    background: rgba(243, 246, 245, 0.85);
    display: none;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    z-index: 100;
  }
  .loading-overlay.show { display: flex; }
  .spinner {
    width: 32px; height: 32px;
    border: 3px solid var(--border);
    border-top-color: var(--primary);
    border-radius: 50%;
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin { to { transform: rotate(360deg); } }

  /* Supplier rows */
  .supplier-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 1.25rem;
    margin-bottom: 1rem;
  }
  .supplier-card.best-offer {
    border-color: var(--best);
    background: #FFFBEA;
  }
  .supplier-header {
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
    margin-bottom: 0.75rem;
  }
  @media (min-width: 700px) {
    .supplier-header { flex-direction: row; align-items: center; justify-content: space-between; }
  }
  .supplier-name {
    font-size: 1.1rem;
    font-weight: 600;
    color: var(--text);
  }
  .domain {
    font-size: 0.8rem;
    color: var(--text-muted);
  }
  .domain a {
    color: var(--primary);
    text-decoration: none;
  }
  .domain a:hover { text-decoration: underline; }

  .detail-label {
    font-size: 0.75rem;
    font-weight: 500;
    color: var(--text-muted);
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }
  .detail-value { color: var(--text); }
  .detail-value.not-listed {
    color: var(--text-muted);
    font-style: italic;
  }

  /* Draft section inside row */
  .draft-section h3 {
    font-size: 0.95rem;
    margin-bottom: 0.5rem;
    color: var(--text);
  }
  .draft-textarea {
    width: 100%;
    font-family: "IBM Plex Sans", system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
    font-size: 0.9rem;
    padding: 0.75rem;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--bg);
    color: var(--text);
    resize: vertical;
    min-height: 100px;
  }
  .draft-textarea:focus {
    outline: 3px solid var(--primary);
    border-color: var(--primary);
  }
  .draft-actions {
    display: flex;
    gap: 0.5rem;
    margin-top: 0.5rem;
    flex-wrap: wrap;
  }

  /* Reply section */
  .reply-section {
    border-top: 1px solid var(--border);
    margin-top: 1rem;
    padding-top: 1rem;
  }
  .reply-section h3 {
    font-size: 0.95rem;
    margin-bottom: 0.5rem;
    color: var(--text);
  }
  .simulated-label {
    font-size: 0.75rem;
    font-weight: 700;
    color: var(--simulated);
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-left: 0.5rem;
  }

  /* Counter-offer section */
  .counter-textarea {
    width: 100%;
    font-family: "IBM Plex Sans", system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
    font-size: 0.9rem;
    padding: 0.75rem;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--bg);
    color: var(--text);
    resize: vertical;
    min-height: 80px;
  }
  .counter-textarea:focus {
    outline: 3px solid var(--primary);
    border-color: var(--primary);
  }

  .hidden { display: none !important; }

  /* Counter results summary */
  .counter-summary {
    margin-top: 1rem;
    padding: 1rem;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
  }
  .best-badge {
    display: inline-block;
    background: var(--best);
    color: #16302B;
    font-weight: 700;
    font-size: 0.75rem;
    padding: 0.2rem 0.5rem;
    border-radius: 4px;
    margin-left: 0.5rem;
  }

  .page { padding-top: 2.5rem; overflow-wrap: anywhere; }
  .step { font-weight: 600; min-width: 0; }
  .search-card h1 { font-size: clamp(1.65rem, 3vw, 2.2rem); line-height: 1.15; }
  .search-card p { max-width: 64ch; }
  #status:empty { display: none; }
  #status { margin-bottom: 0; }
  input, button { min-height: 48px; min-width: 0; }
  .form-group { min-width: 0; }
  .form-group:nth-child(2) { flex: 0 1 10rem; }
  .supplier-header { margin: 0 0 1rem; }
  .supplier-name { font-size: 1.3rem; }
  a, summary { color: var(--primary); text-underline-offset: 3px; }
  .domain a { text-decoration: underline; }
  .supplier-name a { color: inherit; }
  summary { cursor: pointer; padding: .75rem 0; font-weight: 600; }
  table { width: 100%; table-layout: fixed; border-collapse: collapse; }
  td { vertical-align: top; padding: .65rem .6rem .65rem 0; border-top: 1px solid var(--border); }
  td span { display: block; margin-bottom: .2rem; }
  textarea { display: block; line-height: 1.5; }
  .reply-textarea { width: 100%; padding: .75rem; border: 1px solid var(--border);
    border-radius: 8px; font: inherit; color: inherit; resize: vertical; }
  .reply-section { margin: 0; }
  .counter-section { margin-top: 1rem; }
  .draft-textarea, .counter-textarea { font-size: 1rem; }
  #counterSection { padding: 1.25rem; background: var(--surface); border: 1px solid var(--border); border-radius: 12px; }
  #counterResults p { margin: .45rem 0; }
  #counterSection button { margin: .25rem .25rem .25rem 0; }
  button:disabled { opacity: .65; cursor: wait; }
  .loading-overlay { text-align: center; padding: 1rem; }
  @media (max-width: 699px) {
    .page { padding: 1rem .75rem; }
    .steps { gap: .25rem; margin-bottom: 1rem; }
    .step { padding: .65rem .1rem; font-size: .83rem; }
    .search-card, .supplier-card, #counterSection { padding: 1rem; margin-bottom: 1rem; }
    .search-form { flex-direction: column; align-items: stretch; gap: .75rem; }
    .form-group:nth-child(2) { flex: auto; }
    table, tbody { display: block; }
    tr { display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); }
    td { font-size: .92rem; }
    button { width: 100%; padding-inline: .6rem; }
    .best-badge { margin: .25rem 0; }
  }
</style>
</head>
<body>
  <div class="loading-overlay" id="loadingOverlay" role="status">
    <div class="spinner"></div>
    <p style="color: var(--text); margin-top: 0.75rem; font-size: 1rem;">Checking product pages and preparing drafts…</p>
  </div>

  <div class="page">
    <div class="steps">
      <div class="step" id="step-find">Find</div>
      <div class="step" id="step-compare">Compare</div>
      <div class="step" id="step-ask">Ask</div>
      <div class="step" id="step-negotiate">Negotiate</div>
    </div>

    <div class="search-card">
      <h1>Find suppliers for your stock</h1>
      <p>Enter the product model and quantity. We&rsquo;ll find Pakistani suppliers, compare their prices, and help you draft quote requests.</p>
      <form id="runForm" class="search-form">
        <div class="form-group">
          <label for="product">Product model</label>
          <input type="text" id="product" value="Dell XPS 13" required placeholder="e.g. Dell XPS 13">
        </div>
        <div class="form-group">
          <label for="quantity">Quantity</label>
          <input type="number" id="quantity" value="10" min="1" max="999999999" required placeholder="10">
        </div>
        <button type="submit" class="primary" id="submitBtn">Find suppliers</button>
      </form>
      <div id="status" role="status"></div>
    </div>

    <div id="results" class="hidden">
      <div id="suppliersList"></div>

      <div id="counterSection" class="hidden" style="margin-top: 1.5rem;">
        <h2 style="font-family: 'Bricolage Grotesque', sans-serif; font-size: 1.25rem; margin-bottom: 1rem;">Compare supplier replies</h2>
        <p style="color: var(--text-muted); margin-bottom: 0.75rem;">Paste replies above. Include Rs or PKR and “each” or “per unit” to compare prices. Nothing is sent automatically.</p>
        <button type="button" class="secondary" id="loadSamples">Load Sample Replies (SIMULATED)</button>
        <div id="samples" class="hidden"></div>
        <button type="button" class="primary" id="counterBtn">Compare replies &amp; draft counter-offer</button>
        <div id="counterResults" role="status" class="counter-summary hidden"></div>
      </div>
    </div>
  </div>

  <script>
    let currentSuppliers = [];
    let currentMessages = {};
    markStep("find");
    let currentProduct = "";
    let currentQuantity = 1;

    const loadingOverlay = document.getElementById("loadingOverlay");
    const resultsEl = document.getElementById("results");
    const suppliersList = document.getElementById("suppliersList");
    const counterSection = document.getElementById("counterSection");
    const counterResults = document.getElementById("counterResults");
    const counterBtn = document.getElementById("counterBtn");
    const statusEl = document.getElementById("status");
    const submitBtn = document.getElementById("submitBtn");

    function esc(t) { return String(t ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }

    function domainOf(url) {
      try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; }
    }

    function escapeId(site) {
      return String(site).replace(/[^a-z0-9]/gi, "_");
    }

    function isPakistaniMobile(phone) {
      if (!phone) return false;
      const digits = phone.replace(/[^\d+]/g, "");
      return /^(?:\+92|0)?3\d{9}$/.test(digits);
    }

    function waLink(phone, text) {
      const digits = phone.replace(/\D/g, "").replace(/^(?:92|0)?3/, "923");
      return "https://wa.me/" + digits + "?text=" + encodeURIComponent(text);
    }

    const sampleBox = document.getElementById("samples");
    const sampleBtn = document.getElementById("loadSamples");

    function setLoading(show) {
      document.getElementById("product").disabled = show;
      document.getElementById("quantity").disabled = show;
      if (show) {
        loadingOverlay.classList.add("show");
        submitBtn.disabled = true;
        statusEl.textContent = "Checking product pages and preparing drafts…";
      } else {
        loadingOverlay.classList.remove("show");
        submitBtn.disabled = false;
      }
    }

    async function runPipeline(event) {
      event.preventDefault();
      if (submitBtn.disabled) return;
      const product = document.getElementById("product").value.trim();
      const quantity = document.getElementById("quantity").value;
      if (!product) {
        statusEl.textContent = "Please enter a product model.";
        statusEl.style.color = "var(--error)";
        return;
      }
      suppliersList.classList.remove("hidden");
      markStep("find");
      setLoading(true);
      sampleBox.classList.add("hidden");
      sampleBtn.textContent = "Load sample replies (SIMULATED)";
      statusEl.textContent = "";
      statusEl.style.color = "";
      resultsEl.classList.add("hidden");
      counterSection.classList.add("hidden");
      counterResults.classList.add("hidden");
      counterResults.innerHTML = "";

      try {
        const res = await fetch("/api/run", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ product, quantity }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check your input and retry.");
        currentSuppliers = data.suppliers || [];
        currentMessages = data.quote_requests || {};

        currentProduct = data.product_model || product;
        currentQuantity = data.quantity || quantity;
        renderResults();
        resultsEl.classList.remove("hidden");
        const count = currentSuppliers.length;
        if (count) {
          counterSection.classList.remove("hidden");
          markStep("compare");
        }
        statusEl.textContent = (count ? count + " supplier" + (count === 1 ? "" : "s") +
          " for " + currentProduct + " × " + currentQuantity + ". Select a value to check its source." :
          "No verified suppliers found. Check the model number or try a different spelling.") +
          (data.skipped ? " Could not verify " + data.skipped + " page(s)." : "");
      } catch (err) {
        statusEl.textContent = "Error: " + err.message;
        statusEl.style.color = "var(--error)";
      } finally {
        setLoading(false);
      }
    }

    function markStep(step) {
      document.querySelectorAll(".step").forEach(s => s.classList.remove("done", "current"));
      const order = ["find", "compare", "ask", "negotiate"];
      const idx = order.indexOf(step);
      order.slice(0, idx).forEach(s => {
        const el = document.getElementById("step-" + s);
        if (el) el.classList.add("done");
      });
      const cur = document.getElementById("step-" + step);
      if (cur) cur.classList.add("current");
    }

    function renderResults() {
      suppliersList.innerHTML = "";
      if (currentSuppliers.length === 0) {
        return;
      }

      for (const s of currentSuppliers) {
        const card = document.createElement("div");
        card.className = "supplier-card";
        card.dataset.site = s.site;

        const draft = currentMessages[s.site] || "";
        const id = escapeId(s.site);
        function field(key) {
          const url = s.source_urls[key];
          return url ? '<a href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">' +
            esc(s[key]) + '</a>' : '<span class="detail-value not-listed">Not listed</span>';
        }
        const rows = [
          [["Published price","published_prices"],["Minimum order","minimum_order"],
           ["Bulk discount","bulk_discounts"],["City","city"]],
          [["Phone","phone"],["WhatsApp","whatsapp"],["Email","email"],["Model","model"]]
        ];
        const table = rows.map(row => "<tr>" + row.map(([label,key]) =>
          '<td><span class="detail-label">' + label + '</span>' + field(key) + '</td>').join("") + "</tr>").join("");
        const mobile = [s.whatsapp,s.phone].find(isPakistaniMobile);
        card.innerHTML = `
          <div class="supplier-header">
            <h2 class="supplier-name">${field("supplier_name")}</h2>
            <div class="domain"><a href="${esc(s.site)}" target="_blank" rel="noopener noreferrer">${esc(domainOf(s.site))} ↗</a></div>
          </div>
          <table aria-label="Supplier details"><tbody>${table}</tbody></table>
          <details class="draft-section">
            <summary>Review quote request</summary>
            <textarea class="draft-textarea" aria-label="Quote request" rows="7" readonly id="draftText-${id}">${esc(draft)}</textarea>
            <div class="draft-actions"><button class="secondary" data-target="draftText-${id}">Copy draft</button>
            ${mobile ? '<button class="whatsapp">Open in WhatsApp</button>' : ''}</div>
          </details>
          <div class="reply-section">
            <h3><label for="reply-${id}">Supplier’s reply</label></h3>
            <textarea id="reply-${id}" class="reply-textarea" rows="2" placeholder="Paste the reply here…"></textarea>
          </div>
          <div class="counter-section hidden">
            <h3>Counter-offer draft</h3>
            <textarea class="counter-textarea" aria-label="Counter-offer" rows="4" readonly id="counterText-${id}"></textarea>
            <div class="draft-actions"><button class="secondary" data-target="counterText-${id}">Copy draft</button></div>
          </div>`;
        card.querySelector("details").ontoggle = e => { if (e.target.open) markStep("ask"); };
        if (mobile) card.querySelector(".whatsapp").onclick = () =>
          window.open(waLink(mobile, draft), "_blank", "noopener,noreferrer");
        suppliersList.appendChild(card);
      }

    }

    resultsEl.addEventListener("click", async event => {
      const btn = event.target.closest("[data-target]");
      if (!btn) return;
      const ta = document.getElementById(btn.dataset.target);
      ta.select();
      try {
        await navigator.clipboard.writeText(ta.value);
        btn.textContent = "Copied";
      } catch {
        btn.textContent = "Select and copy manually";
      }
      setTimeout(() => btn.textContent = "Copy draft", 1800);
    });

    document.getElementById("runForm").addEventListener("submit", runPipeline);

    document.getElementById("loadSamples").addEventListener("click", function () {
      const samples = [
        "Thank you for your inquiry. We can supply 10 units at Rs 150,000 each. MOQ is 5 units. Bulk discount: 5% for orders above 20 units. Lead time 2 weeks.",
        "We quote Rs 140,000 per unit for the Dell XPS 13. MOQ is 1 unit. No bulk discount published. Delivery in 10 days.",
        "Price is Rs 155,000 per laptop. MOQ 3 units. 10% bulk discount for 10+ units. Ships within 5 days.",
      ];
      resetComparison();
      const active = sampleBox.classList.toggle("hidden") === false;
      sampleBtn.textContent = active ? "Return to supplier replies" : "Load sample replies (SIMULATED)";
      markStep(active ? "negotiate" : "ask");
      suppliersList.classList.toggle("hidden", active);
      sampleBox.innerHTML = active ? samples.map((text,i) =>
        "<p><strong>Supplier " + "ABC"[i] + " · SIMULATED</strong><br>" + esc(text) + "</p><br>").join("") : "";
    });

    function resetComparison() {
      counterResults.classList.add("hidden");
      counterResults.innerHTML = "";
      document.querySelectorAll(".counter-section").forEach(el => el.classList.add("hidden"));
      document.querySelectorAll(".best-offer").forEach(el => el.classList.remove("best-offer"));
    }
    suppliersList.addEventListener("input", () => { resetComparison(); markStep("ask"); });

    counterBtn.addEventListener("click", async () => {
      resetComparison();
      const simulated = !sampleBox.classList.contains("hidden");
      const replies = {};
      const names = {};
      if (simulated) {
        sampleBox.querySelectorAll("p").forEach((el,i) => {
          const key = "Supplier " + "ABC"[i];
          replies[key] = el.lastChild.textContent;
          names[key] = key + " · SIMULATED";
        });
      } else {
        for (const s of currentSuppliers) {
          const value = document.getElementById("reply-" + escapeId(s.site)).value.trim();
          if (value) replies[s.site] = value;
          names[s.site] = s.supplier_name;
        }
      }
      counterResults.classList.remove("hidden");
      if (!Object.keys(replies).length) {
        counterResults.textContent = "Paste at least one supplier reply above.";
        return;
      }
      counterBtn.disabled = sampleBtn.disabled = submitBtn.disabled = true;
      document.querySelectorAll(".reply-textarea").forEach(el => el.readOnly = true);
      counterResults.textContent = "Comparing replies…";
      try {
        const res = await fetch("/api/counter-offer", {
          method: "POST", headers: {"Content-Type":"application/json"},
          body: JSON.stringify({replies, product_model: simulated ? "Dell XPS 13" : currentProduct,
                                quantity: simulated ? 10 : currentQuantity})
        });
        if (!res.ok) throw new Error();
        const data = await res.json();
        counterResults.innerHTML = "<h3>" + (simulated ? "SIMULATED · Dell XPS 13 × 10" : "Quoted unit prices") + "</h3>";
        for (const key of Object.keys(replies)) {
          const lowest = data.lowest.includes(key);
          const draft = data.counter_offers[key];
          const line = document.createElement("p");
          line.innerHTML = "<strong>" + esc(names[key]) + "</strong> · " + esc(data.prices[key]) +
            (lowest ? '<span class="best-badge">Lowest quoted unit price</span>' : "");
          counterResults.appendChild(line);
          if (simulated) {
            line.append(document.createElement("br"), "SIMULATED draft · " + draft);
          } else {
            const ta = document.getElementById("counterText-" + escapeId(key));
            ta.value = draft;
            ta.closest(".counter-section").classList.remove("hidden");
            ta.closest(".supplier-card").classList.toggle("best-offer", lowest);
          }
        }
        counterResults.insertAdjacentHTML("beforeend", "<p>Check discounts, minimum orders and delivery separately." +
          (simulated ? "" : " Review the drafts under each reply.") + "</p>");
        markStep("negotiate");
      } catch {
        counterResults.textContent = "Could not compare replies. Your text is still here. Try again.";
      } finally {
        counterBtn.disabled = sampleBtn.disabled = submitBtn.disabled = false;
        document.querySelectorAll(".reply-textarea").forEach(el => el.readOnly = false);
        counterResults.scrollIntoView({block:"nearest"});
      }
    });
  </script>
</body>
</html>"""
