"""Supplier Finder. Drafts only, no automatic sending."""
import re
from decimal import Decimal

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr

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
    market: StrictStr = "Pakistan"
    deep: StrictBool = False


class Comparison(Order):
    product_model: StrictStr
    replies: dict[str, StrictStr]


def model_name(value):
    if not value.strip() or not re.search(r"\w", value) or "\n" in value:
        raise HTTPException(422, "Enter a product or service.")
    return value.strip()


@app.get("/", response_class=HTMLResponse)
def home():
    return HTMLResponse(_HTML_PAGE)


@app.post("/api/run")
def run(body: Search):
    product = model_name(body.product)
    quantity = body.units()
    market = " ".join(body.market.split())
    if not market or len(market) > 80 or not any(c.isalpha() for c in market):
        raise HTTPException(422, "Enter a city, country or Worldwide.")
    trace = []
    try:
        suppliers, skipped = find_suppliers(product, market, trace, deep=body.deep)
    except (OlostepError, ValueError, TypeError, AttributeError, OSError):
        raise HTTPException(502, "Supplier search failed. Check Olostep access and try again.")
    return dict(product_model=product, market=market, trace=trace, quantity=quantity, suppliers=suppliers, skipped=skipped,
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
<title>BazaarIntel | Supplier Finder</title>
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
  aside { position:fixed; inset:0 auto 0 0; width:244px; background:var(--text); color:white;
    padding:2rem 1rem; display:flex; flex-direction:column; }
  .brand { font:700 1.55rem "Bricolage Grotesque",system-ui; display:flex; align-items:center; gap:.7rem; margin:0 .6rem 3rem; }
  .brand svg { color:var(--best); }
  nav button { display:flex; align-items:center; width:100%; color:#E7F2EF; background:none;
    padding:.9rem 1rem; margin:.35rem 0; }
  nav button span { margin-left:.25em; }
  nav button:hover { background:var(--primary-hover); }
  nav button[aria-current] { background:var(--primary); color:white; }
  nav button:focus-visible { outline:2px solid var(--best); }
  nav svg { width:24px; height:24px; fill:none; stroke:currentColor; stroke-width:1.7; stroke-linecap:round; margin-right:.8rem; }
  footer { margin:auto .65rem 0; font-size:.86rem; color:var(--border); }
  body { padding-left:244px; }
  .page { padding:0 4vw 3rem; }
  header { display:flex; justify-content:space-between; align-items:center; padding:1.5rem 0;
    border-bottom:1px solid var(--border); margin-bottom:2rem; font-size:.93rem; }
  .search-card { padding:0; background:none; border:0; }
  .hero { display:flex; align-items:center; justify-content:space-between; gap:1rem; margin:2.5rem 0 1.8rem; }
  .hero h1, #heading { font-size:clamp(2rem,3.6vw,3.3rem); text-wrap:balance; letter-spacing:-.035em; line-height:1.08; max-width:17ch; margin:.7rem 0; }
  .hero p, #context { font-size:1.05rem; max-width:48ch; margin:0; color:var(--text); }
  .shop { width:32%; flex-shrink:0; }
  small { font-size:.76rem; font-weight:600; letter-spacing:.13em; color:var(--primary); }
  .search-form, .tips, #loadingOverlay { padding:1.65rem; background:white; border:1px solid var(--border); border-radius:14px; }
  .search-form { box-shadow:0 5px 16px #16302B09; }
  .guide { margin-top:2.6rem; }
  .guide h2 { margin-bottom:1rem; font-size:1.35rem; }
  .tips { display:grid; grid-template-columns:repeat(3,1fr); font-size:.94rem; }
  .tips div { padding:0 1.5rem; border-left:1px solid var(--border); }
  .tips div:first-child { padding-left:0; border:0; }
  .tips div:last-child { padding-right:0; }
  .tips h3 { margin:.4rem 0; }
  #loadingOverlay { margin-top:1rem; display:flex; align-items:center; gap:1rem; }
  .spinner { flex-shrink:0; }
  #elapsed { margin-left:auto; font-variant-numeric:tabular-nums; }
  #actions { margin:1.3rem 0; }
  main:not([data-screen="ask"]) .draft-section, main:not([data-screen="compare"]) table,
  main:not([data-screen="negotiate"]) :is(.reply-section,.counter-section) { display:none; }
  main:not([data-screen="negotiate"]) .best-offer { background:white; border-color:var(--border); }
  @media(max-width:1000px) {
    body { padding:0; }
    aside { position:sticky; top:0; width:100%; padding:.65rem; z-index:2; }
    .brand { font-size:1.15rem; margin:0 auto .5rem; }
    .brand svg { width:24px; }
    nav { display:flex; }
    nav button { flex-direction:column; font-size:.82rem; padding:.35rem 0; margin:0; }
    nav svg { margin:0; }
    footer,nav button span { display:none; }
    header { margin-bottom:1rem; padding:1rem 0; font-size:.82rem; }
    .hero { margin:1.25rem 0; }
  }
  @media(max-width:699px) {
    .shop { display:none; }
    .search-form,.tips,#loadingOverlay { padding:1rem; }
    .tips { grid-template-columns:1fr; gap:1.25rem; }
    .tips div { border:0; padding:0; }
    .tips small { float:left; margin:.3rem .75rem 0 0; }
    .tips h3 { margin:0 0 .25rem; }
    .guide { margin-top:1.5rem; }
    .hero p { font-size:1rem; }
    .region { display:none; }
  }
  .preferences { display:flex; flex-wrap:wrap; gap:.5rem 1rem; justify-content:space-between; font-size:.9rem; margin-top:.8rem; }
  .preferences label { display:flex; align-items:center; gap:.5rem; }
  #remember, #deep { min-height:0; width:1rem; height:1rem; accent-color:var(--primary); }
  #research ol { padding-left:1.4rem; font-size:.92rem; }
  @media(min-width:700px) {
    .form-group:nth-child(2) { flex:0 0 6.5rem; }
    .form-group:first-child { flex:1.4; }
  }
</style>
</head>
<body>
  <aside>
    <div class="brand"><svg viewBox="0 0 36 36" width="35" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linejoin="round" aria-hidden="true"><path d="M3 11L18 3l15 8v15l-15 8-15-8zM3 11l15 8 15-8M18 19v15M11 7l15 8v7"/></svg>BazaarIntel</div>
    <nav aria-label="Sourcing workflow">
      <button data-view="find"><svg><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg>Find<span> suppliers</span></button>
      <button data-view="compare"><svg><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M12 4v16M3 10h18"/></svg>Compare</button>
      <button data-view="ask"><svg><rect x="3" y="4" width="18" height="16" rx="2"/><path d="m3 6 9 7 9-7"/></svg>Quote<span> requests</span></button>
      <button data-view="negotiate"><svg><path d="M4 4h16v13H9l-5 4zM8 9h8M8 13h5"/></svg>Replies</button>
    </nav>
    <footer>Supplier discovery by <b>Olostep</b></footer>
  </aside>
  <main class="page" data-screen="find">
    <header><span>Workspace &nbsp; / &nbsp; <b id="crumb">Find suppliers</b></span><span class="region">Supplier research</span></header>
    <div class="search-card">
      <div class="hero">
        <div><small>SUPPLIER FINDER</small>
        <h1>Find the right suppliers</h1>
        <p>Enter a product, material or service. The agent checks supplier pages and adjusts its search when evidence is thin.</p></div>
        <svg class="shop" viewBox="0 0 280 180" aria-hidden="true">
          <circle cx="151" cy="92" r="85" fill="#E7F2EF"/>
          <g stroke="#16302B" stroke-width="3" stroke-linejoin="round">
            <path fill="white" d="M62 62h145v98H62z"/>
            <path fill="#E7F2EF" d="M77 89h64v48H77zM156 89h37v71h-37z"/>
            <path d="M109 89v48m54-17v10M28 160h228" stroke-linecap="round"/>
            <path fill="#0F6B55" d="M48 65l19-39h135l19 39v7q-17 19-35 0-17 19-34 0-17 19-35 0-17 19-34 0-18 19-35 0z"/>
            <path fill="white" d="M83 72v-7l11-39h27l-4 39v7q-17 19-34 0zm69 0v-7l-4-39h27l11 39v7q-17 19-34 0z"/>
            <path d="M48 65h173"/>
            <path fill="#F2B705" d="M33 129h46v31H33zM79 129h39v31H79zM56 99h39v30H56z"/>
            <path d="M56 129v12m42-12v12M75 99v12"/>
            <path fill="#0F6B55" d="M227 132q-30-18-18-30 13 1 18 30 2-41 19-36 8 15-19 36z"/>
            <path fill="#F2B705" d="M211 132h32l-5 28h-22z"/>
          </g>
        </svg>
      </div>
      <form id="runForm" class="search-form">
        <div class="form-group">
          <label for="product">Product or service</label>
          <input type="text" id="product" value="Dell XPS 13" required placeholder="e.g. cotton fabric">
        </div>
        <div class="form-group">
          <label for="quantity">Quantity</label>
          <input type="number" id="quantity" value="10" min="1" max="999999999" required placeholder="10">
        </div>
        <div class="form-group">
          <label for="market">Supplier location</label>
          <input id="market" value="Pakistan" list="markets" maxlength="80" required placeholder="City or country">
          <datalist id="markets"><option>Pakistan</option><option>Worldwide</option></datalist>
        </div>
        <button type="submit" class="primary" id="submitBtn">Find suppliers &nbsp; →</button>
      </form>
      <div class="preferences"><label><input type="checkbox" id="remember"> Remember location on this browser</label>
      <span>Enter “Worldwide” to search across countries.</span></div>
      <div class="preferences">
        <label><input type="checkbox" id="deep" form="runForm" aria-describedby="researchCost"> Deep research</label>
        <span id="researchCost">Check missing contacts. Extra credits may apply, including 20 for Answers if no suppliers match.</span>
      </div>
      <div id="loadingOverlay" class="hidden">
        <div class="spinner"></div><div role="status"><strong>Finding suppliers and preparing drafts…</strong><br>Running up to three searches and checking five pages can take a few minutes.</div>
        <b id="elapsed"></b>
      </div>
      <div id="status" role="status"></div>
      <section class="guide">
        <h2>After your search</h2>
        <div class="tips">
          <div><small>01</small><h3>Compare listings</h3>Check offerings, contacts and prices at the source.</div>
          <div><small>02</small><h3>Request quotes</h3>Review each draft and send it yourself when ready.</div>
          <div><small>03</small><h3>Compare replies</h3>Paste supplier replies to compare unit prices and draft counter-offers.</div>
        </div>
      </section>
    </div>
    <div id="results" class="hidden">
      <h1 id="heading" tabindex="-1"></h1>
      <p id="context"></p>
      <details id="research" class="hidden"><summary>Search activity</summary><ol></ol></details>
      <div id="actions"><button class="primary" id="next"></button></div>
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
  </main>

  <script>
    let currentSuppliers = [];
    let currentMessages = {};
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

    const page = document.querySelector("main");
    const nav = document.querySelectorAll("nav button");
    const next = document.getElementById("next");
    const titles = {find:"Find suppliers", compare:"Compare suppliers", ask:"Quote requests", negotiate:"Supplier replies"};
    let timer;
    function setLoading(show) {
      clearInterval(timer);
      for (const field of document.getElementById("runForm").elements) field.disabled = show;
      loadingOverlay.classList.toggle("hidden", !show);
      document.getElementById("runForm").setAttribute("aria-busy", show);
      nav.forEach(btn => btn.disabled = show);
      if (!show) return;
      loadingOverlay.scrollIntoView({block:"nearest"});
      const start = performance.now();
      const tick = () => {
        const seconds = Math.floor((performance.now() - start) / 1000);
        document.getElementById("elapsed").textContent = Math.floor(seconds/60) + ":" + String(seconds%60).padStart(2,"0");
      };
      tick();
      timer = setInterval(tick, 1000);
    }

    const locationInput = document.getElementById("market");
    const remember = document.getElementById("remember");
    const preference = "bazaarintel.market";
    function saveLocation() {
      try {
        if (remember.checked) localStorage.setItem(preference, locationInput.value.trim());
        else localStorage.removeItem(preference);
      } catch { remember.checked = false; remember.disabled = true; }
    }
    try {
      const saved = localStorage.getItem(preference);
      if (saved) { locationInput.value = saved; remember.checked = true; }
    } catch { remember.disabled = true; }
    remember.onchange = locationInput.onchange = saveLocation;

    async function runPipeline(event) {
      event.preventDefault();
      if (submitBtn.disabled) return;
      const product = document.getElementById("product").value.trim();
      const quantity = document.getElementById("quantity").value;
      if (!product) {
        statusEl.textContent = "Please enter a product or service.";
        statusEl.style.color = "var(--error)";
        return;
      }
      if ([...document.querySelectorAll(".reply-textarea")].some(el => el.value.trim()) &&
          !confirm("A new search replaces your pasted replies. Continue?")) return;
      setLoading(true);
      statusEl.textContent = "";
      statusEl.style.color = "";
      try {
        const res = await fetch("/api/run", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ product, quantity, market:locationInput.value.trim(), deep:document.getElementById("deep").checked }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check your input and retry.");
        if (!data.suppliers?.length) {
          statusEl.textContent = "No suppliers verified. Try fewer keywords or broaden the location." +
            (data.skipped ? " Could not verify " + data.skipped + " page(s)." : "");
          const activity = document.createElement("details");
          activity.innerHTML = "<summary>Search activity</summary>";
          for (const line of data.trace) {
            const entry = document.createElement("p");
            entry.textContent = line;
            activity.appendChild(entry);
          }
          statusEl.appendChild(activity);
          return;
        }
        const research = document.getElementById("research");
        research.classList.remove("hidden");
        research.open = false;
        research.querySelector("ol").replaceChildren(...data.trace.map(line => {
          const li = document.createElement("li");
          li.textContent = line;
          return li;
        }));
        currentSuppliers = data.suppliers;
        currentMessages = data.quote_requests || {};
        currentProduct = data.product_model;
        currentQuantity = data.quantity;
        sampleBox.classList.add("hidden");
        sampleBtn.textContent = "Load sample replies (SIMULATED)";
        resetComparison();
        renderResults();
        document.getElementById("context").textContent = currentProduct + " × " + currentQuantity + " · " + data.market +
          " · " + currentSuppliers.length + (currentSuppliers.length === 1 ? " supplier" : " suppliers") +
          (data.skipped ? " · " + data.skipped + " unverified page(s) skipped" : "");
        markStep("compare");
      } catch (err) {
        statusEl.textContent = "Error: " + err.message;
        statusEl.style.color = "var(--error)";
      } finally {
        setLoading(false);
      }
    }

    function markStep(step) {
      const find = step === "find";
      const replies = step === "negotiate";
      const empty = !currentSuppliers.length;
      page.dataset.screen = step;
      nav.forEach(btn => {
        if (btn.dataset.view === step) btn.setAttribute("aria-current","page");
        else btn.removeAttribute("aria-current");
      });
      document.getElementById("crumb").textContent = titles[step];
      document.querySelector(".search-card").classList.toggle("hidden", !find);
      resultsEl.classList.toggle("hidden", find);
      document.getElementById("heading").textContent = titles[step];
      if (empty) document.getElementById("context").textContent = "Find suppliers first to see listings, review drafts and compare replies.";
      counterSection.classList.toggle("hidden", !replies || empty);
      suppliersList.classList.toggle("hidden", replies && !sampleBox.classList.contains("hidden"));
      next.classList.toggle("hidden", replies && !empty);
      next.textContent = empty ? "Find suppliers →" : step === "compare" ? "Review quote requests →" : "Enter replies →";
      next.onclick = () => markStep(empty ? "find" : step === "compare" ? "ask" : "negotiate");
      window.scrollTo(0,0);
    }
    nav.forEach(btn => btn.onclick = () => markStep(btn.dataset.view));
    markStep("find");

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
          [["Phone","phone"],["WhatsApp","whatsapp"],["Email","email"],["Offering","model"]]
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
        card.querySelector("details").open = true;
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
    suppliersList.addEventListener("input", resetComparison);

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
      counterResults.innerHTML = '<div class="spinner"></div> Comparing replies…';
      counterResults.scrollIntoView({block:"nearest"});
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
