# BazaarIntel — Supplier Finder

A retailer enters a product, raw material or service, quantity and supplier location, checks published supplier details, reviews quote requests and compares replies. All sending is manual.

## Run locally

From this directory with Python 3.11 or newer, install the dependencies.

~~~powershell
python -m pip install -r requirements.txt
~~~

Configure OLOSTEP_API_KEY in the local .env file for uncached searches and scrapes. For OpenRouter, set LLM_BASE_URL to https://openrouter.ai/api/v1 and supply LLM_API_KEY and LLM_MODEL. The client loads this file at startup and overrides matching environment variables. Keep it private and out of Git.

~~~powershell
python -m uvicorn app:app --host 127.0.0.1 --port 8139
~~~

Open [Supplier Finder](http://127.0.0.1:8139/). The app uses FastAPI and a single HTML page. There is no build step, database or sign-in.

## Walkthrough

1. Try **Dell XPS 13** and **10**. A broad model name can find several variants. Expect **Not listed** for their prices. Use the full model shown on a supplier page for a more specific search.
2. Click a linked value to check the product page. Check the model, availability and terms with the seller before purchasing.
3. Expand **Review quote request**. Copy the draft or open WhatsApp for a recognized mobile number. Opening WhatsApp passes the number and draft to WhatsApp. You decide whether to send it.
4. Paste each reply into its supplier card. Compare replies to see quoted unit prices and a draft under each answered card. Editing a reply clears the previous comparison.
5. **Load sample replies (SIMULATED)** opens a separate Dell XPS 13 demonstration for ten units with Supplier A, B and C. Return to supplier replies to restore the real cards. Reloading or completing a new search clears replies.

## How we used Olostep

All supplier web data comes from https://api.olostep.com/v1.

- The agent picks a starting query for goods or services. Each POST /searches asks for up to 25 links. It screens for matching terms, a commercial offering and location signals. Pakistan is the default. Enter a city, country or Worldwide in the web app. Location mentions do not establish a seller’s address or shipping coverage.
- During each run the agent remembers attempted domains, candidate links, accepted names and rejected pages. After two rejected pages or too few usable results it can try another query. It makes up to three searches and checks at most five distinct hosts in total. Open **Search activity** on the results page to inspect its choices.
- **Remember location** saves only the market preference in this browser. Uncheck it to remove the preference. Replies stay in the page until a successful replacement search or reload. The disk caches described below are separate and may contain search terms.
- POST /scrapes requests JSON via llm_extract and Markdown for each selected product URL. The app checks for HTTP 200, a relevant offering, supplier name and supporting page text. Failed or unverifiable pages are skipped. It never fills empty results with a fixed supplier list.
- Each populated field links back to its product page. Prices, minimum orders and discounts require equality with the extracted model or offering after ignoring case, spaces, hyphens, underscores and slashes. Prices also require a single currency amount on its own line. The checks can miss valid details or misinterpret a page with multiple offers.
- Successful searches and scrapes are stored in .olostep_cache by query and URL. Cache hits avoid new Olostep requests. Entries do not expire, so links and prices may become stale. New searches can take time and consume credits.

### Optional deep research

Select **Deep research** before searching. It is off by default. Search and Scrape still handle ordinary discovery. Open **Search activity** to see what ran and whether a job is pending.

| Olostep endpoint | When the agent uses it |
| --- | --- |
| Map · POST /maps | A listing lacks phone or email and its cached Markdown has no usable contact link. Look for contact or wholesale paths on the supplier’s own host. |
| Batch · POST /batches | Two contact links need uncached reads. Submit them together and retrieve the Markdown when available. A single link uses Scrape. |
| Crawl · POST /crawls | A successful map finds no suitable link. Check one supplier site with a depth limit of one and at most two remaining pages. |
| Answers · POST /answers | No supplier has passed verification after three attempted listings or the search queue is exhausted. Use citations as leads only. Check each selected page through Scrape before listing it. |

The five-page budget covers direct listing checks and contact pages together. A job reserves its page allowance even if it fails or stays pending. Maps and the provider’s internal Answers research are separate. Answers can cost 20 credits per request. Other calls can also incur credits. See [Answers](https://docs.olostep.com/features/answers) and [Batch](https://docs.olostep.com/features/batches).

Batch and Crawl run asynchronously. The app polls briefly, saves job IDs in the local cache and keeps existing results when optional research is unavailable. Repeat the same deep search later to check a pending job. The default batch window can be 20–25 minutes. New phone numbers and email addresses must appear in the same host’s contact page text. Click the individual value to see its source. Contact pages never supply product prices.

## Drafts and comparison limits

The app requests quote questions in one OpenRouter batch using the model, quantity and public supplier details. It filters question lines and adds the requested model and quantity locally. Missing configuration, failed requests and incomplete drafts fall back to templates. A 429 can trigger one retry. Completed draft batches are cached in .llm_cache by request payload.

Pasted replies go to the local FastAPI server. Counter-offers use local templates. The comparison recognizes one Rs or PKR amount marked each, per unit, per piece, per laptop or per pc. With at least two recognized amounts it highlights the lowest, including ties. It does not calculate delivered cost, apply discounts, verify the model in a reply or interpret complex conditions. Review the original replies.

## Command line and tests

~~~powershell
python pipeline.py "Dell XPS 13" 10
python -m unittest test_supplier
~~~

The CLI prints supplier details and drafts and overwrites supplier_results.json. Reply comparison is in the web app. The regression tests run offline. The separate smoke_test.py script calls Olostep directly and can consume credits.
