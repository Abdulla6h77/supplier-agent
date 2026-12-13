# BazaarIntel · Supplier Finder

**Find Pakistani suppliers, check the source of each offer, and negotiate from real replies.**

Built for the Olostep *Agents at Work* hackathon.

A shop owner looking for ten laptops can spend hours opening product pages, copying phone numbers and checking whether two prices refer to the same configuration. BazaarIntel starts with a product or service, quantity and supplier location and brings that work into one page. The owner reviews every message and decides what to send.

## Try the workflow

1. **Find suppliers.** Enter `Dell XPS 13` and a quantity of `10`. Try cotton fabric or printing services, too. Pakistan is the default location. Choose a city, country or Worldwide. The optional Remember location setting stores only that preference in your browser.
2. **Compare listings.** Follow the links beside contact details, model, price, minimum order and discounts to inspect the original page. Missing or unverified details show as **Not listed**.
3. **Request quotes.** Review a draft for each seller. Copy it or open WhatsApp with the draft prefilled when a mobile number is available.
4. **Negotiate.** Paste replies to compare quoted unit prices and review a counter-offer for each seller. To explore this step without contacting anyone, use **Load sample replies (SIMULATED)** after a successful search. Supplier A, B and C stay separate from real sellers.

> **Why might a price be missing?** A search for Dell XPS 13 can turn up a Dell XPS 13 9350. The seller may be relevant, but the extra model code matters. BazaarIntel withholds that variant’s price until the requested and extracted models match.

## Quick start

You need Python 3.11+ and an Olostep API key for fresh searches. OpenRouter is optional.

```sh
git clone https://github.com/Abdulla6h77/supplier-agent.git
cd supplier-agent/bazaarintel
python -m pip install -r requirements.txt
```

Create a local `.env` in the `bazaarintel` directory. Fill in the first line for Olostep. Add the remaining settings to enable OpenRouter drafts.

```dotenv
OLOSTEP_API_KEY=
LLM_BASE_URL=
LLM_API_KEY=
LLM_MODEL=
```

```sh
python -m uvicorn app:app --host 127.0.0.1 --port 8139
```

Open [Supplier Finder on localhost](http://127.0.0.1:8139/). The interface is a single HTML page served by FastAPI. No frontend build or database setup is required.

## How we used Olostep

| Stage | What happens |
| --- | --- |
| Discovery | `POST /v1/searches` requests up to 25 results per query. The agent can change strategy after rejected pages or too few usable results, with up to three searches per run. Expand Search activity to inspect decisions. Filters screen out known marketplaces, social sites and editorial pages. |
| Extraction | `POST /v1/scrapes` retrieves structured fields through `llm_extract` and Markdown from up to five distinct hosts. A failed page is skipped. |
| Verification | The pipeline checks the HTTP status, looks for extracted values in the page text and attaches the product URL to each displayed value. |
| Repeat searches | Local caches reuse successful searches by query and scrapes by URL. Cached pages can become stale. Check the source before ordering. |
| Optional contact research | With **Deep research** enabled, the agent reuses links from listings or calls Map to find missing contacts. Batch reads two uncached contact pages together. Crawl checks a limited set of pages if Map finds no suitable link. |
| Optional source discovery | If ordinary discovery yields no verified seller, Answers can suggest sources. The agent checks candidate pages with Scrape before displaying supplier data. |

Deep research is off by default and can use additional credits. The app limits direct listing and contact checks to five pages combined. Olostep Answers performs its own research and costs 20 credits per call. Batch and Crawl jobs may finish after the first search. Repeat the search to check a saved job. See [how the agent selects tools](bazaarintel/README.md#optional-deep-research).

## What leaves your computer

- **Olostep** receives the search query and selected product URLs. Uncached requests can consume credits.
- **OpenRouter**, when configured, receives the product, quantity and public supplier details to draft quote questions. Templates cover unavailable or incomplete responses.
- **Pasted replies** are compared by the local server. Counter-offers use local templates. Opening WhatsApp shares the selected number and draft with WhatsApp. Nothing is sent to a supplier automatically.

The comparison highlights the lowest recognized PKR unit price, including ties. Review minimum orders, discounts, delivery and payment terms separately. A lower unit price can still mean a higher total cost.

## Development

Run these commands from `bazaarintel/`.

```sh
# Offline regression tests
python -m unittest test_supplier

# Supplier discovery and quote drafts from the command line
python pipeline.py "Dell XPS 13" 10
```

The CLI overwrites `supplier_results.json`. Use the web app for reply comparison.

[Detailed usage and limitations](bazaarintel/README.md) · [Olostep client](bazaarintel/olostep_client.py) · [Supplier pipeline](bazaarintel/pipeline.py) · [FastAPI and UI](bazaarintel/app.py) · [Tests](bazaarintel/test_supplier.py)
