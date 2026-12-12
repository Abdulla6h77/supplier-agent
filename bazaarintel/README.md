# BazaarIntel — Supplier Finder

Hackathon project (Olostep "Agents at Work", submit by Sunday Dec 13, 10 AM).
Supplier sourcing for Pakistani retailers.

## The problem

A retailer in Pakistan wants to buy a product (identified by model number) in a
given quantity and needs to find competing suppliers, compare their published
prices, minimum order quantities and bulk discounts, and draft quote requests —
without anything being auto-sent.

The owner enters a **product model** and **quantity**. The app:

1. **Discovers suppliers** with Olostep web search for the product in Pakistan.
2. **Scrapes** each supplier's bulk-order/contact page for phone/WhatsApp, email,
   city, published price, MOQ and bulk discounts — each with its source URL.
3. **Shows a comparison table** of suppliers. Missing data shows as "not listed".
4. **Drafts one quote request per supplier** (LLM, owner reviews; nothing auto-sent).
5. **Lets the owner paste each supplier's reply** and drafts a counter-offer
   using only figures that appear in the pasted replies.

## How we used Olostep

All web data comes from the Olostep REST API (`https://api.olostep.com/v1`):

- **`POST /v1/searches`** — natural-language search for `{model} supplier
  Pakistan price wholesale`. Results are filtered to drop directories, social
  media, marketplaces and non-Pakistani sites, keeping one result per domain
  (up to 5). Search responses are cached on disk so reruns cost no credits.
- **`POST /v1/scrapes`** — scrapes each supplier's bulk-order page (and contact
  page if needed, max 3 pages per site) with `llm_extract` using a JSON schema
  for contact, price, currency, minimum_order and bulk_discounts. Responses are
  cached on disk by URL so reruns cost no credits.
- One failing site never breaks the run (per-site safe wrappers catch errors).

No other web-data source is used.

## How to run

Prerequisites: Python 3.11+.

```bash
pip install -r requirements.txt
```

Create `bazaarintel/.env` with your keys (never commit it):

```
OLOSTEP_API_KEY=olostep_...
LLM_BASE_URL=https://openrouter.ai/api/v1
LLM_API_KEY=sk-or-...
LLM_MODEL=nvidia/nemotron-3.5-lightning:free
```

### Build step 2 — pipeline (command line)

```bash
cd bazaarintel
python pipeline.py "Dell XPS 13" 10
```

This discovers suppliers, scrapes them, prints a comparison table, drafts quote
requests, and saves `supplier_results.json`.

### Build step 3 — FastAPI web page

```bash
cd bazaarintel
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/`. The single HTML page has:

- A form for product model + quantity.
- A comparison table with phone, email, city, price, MOQ, discounts and source
  links.
- A draft quote message per supplier with a copy button (nothing is auto-sent).
- Boxes to paste each supplier's reply, plus a button that compares replies and
  drafts a counter-offer. Only figures that appear in pasted replies are quoted.
- A "Load Sample Replies (SIMULATED)" button inserting made-up replies from
  Supplier A, B, C (clearly labelled SIMULATED).

## Limitations

- Supplier discovery depends on Olostep search quality for the query; results
  vary by product and region.
- Price is shown only when the scraped page's model exactly matches the
  requested model; catalogue-wide ranges and different models show as "not
  listed".
- LLM is a free-tier model and may be rate-limited; responses are cached on
  disk and one retry is attempted on 429. If the LLM fails, a simple template
  is used so the run still completes.
- No SQLite snapshots (out of scope for this build).
- No auto-sending: the owner reviews drafts and pastes replies manually.

## Rules followed

- Never invent data; missing data shows as "not listed".
- Never invent prices or quotes; counter-offers quote only figures from pasted
  replies.
- No auto-sending.
- Simulated data is labelled SIMULATED.
- One failing site does not break the run.
- API keys live in `.env` only and are never printed or committed.
