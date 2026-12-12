# Supplier Finder

Hackathon project (Olostep "Agents at Work", submit by Sunday Dec 13, 10 AM).
Supplier sourcing for Pakistani retailers.

## The one flow
Owner enters: a product model number and quantity.
1. Find suppliers: Olostep search for the product model.
2. Scrape each supplier page: contact details, published price, minimum order, bulk discounts — each with a source link.
3. Show a comparison table of suppliers.
4. Draft quote requests (owner reviews; nothing is auto-sent).
5. Owner pastes supplier replies back in.
6. Compare replies and draft a counter-offer.

Missing data shows as "not listed". Prices and quotes are never invented.

## Stack
- Python 3.11+, FastAPI, one static HTML page (no build step), SQLite
- Olostep REST API (https://api.olostep.com/v1) for ALL web data
- LLM through an OpenAI-compatible endpoint: LLM_BASE_URL, LLM_API_KEY, LLM_MODEL
- Secrets in .env only. Never commit or print keys. Add .env to .gitignore first.

## Pipeline
1. Discover: POST /searches on the product model, keep likely supplier URLs.
2. Extract: POST /scrapes with llm_extract (contact, price, currency, minimum_order, bulk_discounts).
   Scrape at most 5 supplier pages. Cache every response on disk by URL so reruns cost no credits.
3. Show comparison: supplier, contact, price, MOQ, bulk discounts, source link. Missing data shows as "not listed".
4. Draft quote requests: LLM drafts messages; owner reviews before anything is sent. No auto-sending.
5. Owner pastes supplier replies.
6. Compare replies and draft a counter-offer. Never invent prices or quotes.

## Rules
- Never invent data. Missing data shows as "not listed".
- Never invent prices or quotes.
- No auto-sending: owner reviews and pastes everything.
- Any simulated data must be labelled SIMULATED in the UI.
- One failing site must not break the run.
- Out of scope: auth, reviews, multiple agents, scheduling, deployment.

## Build order (stop and test after each)
1. olostep_client.py (search, scrape, map, cache, errors)
2. pipeline.py, runnable from the command line
3. FastAPI endpoint + HTML page (input form, comparison table, quote drafts)
4. SQLite snapshots and change list
5. README with a "How we used Olostep" section
