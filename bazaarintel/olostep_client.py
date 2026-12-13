"""Cached Olostep REST client for supplier discovery and research."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

import requests

BASE_URL = "https://api.olostep.com/v1"
# Disk cache lives next to this module: bazaarintel/.olostep_cache/
CACHE_DIR = Path(__file__).resolve().parent / ".olostep_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

def _load_env() -> None:
    """Load KEY=VALUE from the .env next to this module, overriding env vars."""
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ[key] = value


# Load secrets from .env (overrides any existing environment variable).
_load_env()

REQUEST_TIMEOUT = 150  # seconds (Olostep can take up to ~120 s on complex sites)
MAX_RETRIES = 2        # retries for transient 502 / 504 / 500 errors


class OlostepError(Exception):
    """Base error for Olostep client failures."""


class OlostepAuthError(OlostepError):
    """402 - invalid or exhausted API key."""


class OlostepRequestError(OlostepError):
    """400 - bad request (e.g. malformed / invalid URL)."""


class OlostepTimeoutError(OlostepError):
    """504 - scrape timed out; safe to retry."""


def _api_key() -> str:
    key = os.environ.get("OLOSTEP_API_KEY")
    if not key:
        raise OlostepAuthError(
            "OLOSTEP_API_KEY is not set. Add it to .env (never commit it)."
        )
    return key


def _cache_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _cache_path(text: str) -> Path:
    return CACHE_DIR / f"{_cache_key(text)}.json"


def _load_cache(text: str) -> Any | None:
    path = _cache_path(text)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _save_cache(text: str, data: Any) -> None:
    path = _cache_path(text)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _post(path: str, payload: dict[str, Any]) -> dict[str, Any]:
    """POST to Olostep with retries on transient errors; raises on permanent errors."""
    url = f"{BASE_URL}{path}"
    headers = {
        "Authorization": f"Bearer {_api_key()}",
        "Content-Type": "application/json",
    }
    last_error: Exception | None = None

    for attempt in range(MAX_RETRIES + 1):
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT)
        except requests.RequestException as exc:
            last_error = exc
            if attempt < MAX_RETRIES:
                time.sleep(2 ** attempt)
                continue
            raise OlostepError(f"Network error calling {url}: {exc}") from exc

        if r.status_code == 200:
            try:
                return r.json()
            except ValueError as exc:
                raise OlostepError("Invalid Olostep response") from exc

        # Parse the structured error body when available.
        code = None
        message = str(r.status_code)
        try:
            body = r.json()
            err = body.get("error", {}) if isinstance(body, dict) else {}
            code = err.get("code")
            message = err.get("message", message)
        except (ValueError, AttributeError):
            pass

        if r.status_code == 402:
            raise OlostepAuthError(f"Olostep auth/payment error: {message}")
        if r.status_code == 400:
            raise OlostepRequestError(
                f"Olostep request error ({code or 'unknown'}): {message}"
            )

        # Transient: safe to retry.
        if r.status_code in (502, 504, 500):
            last_error = OlostepError(
                f"Olostep error ({r.status_code}{f' code={code}' if code else ''}): {message}"
            )
            if attempt < MAX_RETRIES:
                time.sleep(2 ** attempt)
                continue
            raise last_error

        raise OlostepError(f"Olostep error ({r.status_code}): {message}")

    raise last_error or OlostepError(f"Unknown error calling {url}")


def scrape(
    url: str,
    *,
    schema: dict[str, Any] | None = None,
    prompt: str | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Scrape a single page and return the full Olostep response dict.

    Pass either a JSON Schema (for structured extraction) or a plain-language
    prompt, but not both. Results are cached on disk by URL unless use_cache is
    False.
    """
    if use_cache:
        cached = _load_cache(url)
        if cached is not None:
            return cached

    payload: dict[str, Any] = {"url_to_scrape": url, "formats": ["json", "markdown"]}
    if schema is not None:
        payload["llm_extract"] = {"schema": schema}
    elif prompt is not None:
        payload["llm_extract"] = {"prompt": prompt}

    data = _post("/scrapes", payload)

    if use_cache:
        _save_cache(url, data)
    return data


def scrape_json(
    url: str,
    schema: dict[str, Any],
    *,
    use_cache: bool = True,
) -> Any:
    """Scrape a page and return the parsed extracted JSON (json_content).

    Returns None when the page yielded no extractable JSON.
    """
    data = scrape(url, schema=schema, use_cache=use_cache)
    result = data.get("result") or {}
    content = result.get("json_content")
    if content is None:
        return None
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        return content


def map_site(
    url: str,
    *,
    include_urls: list[str] | None = None,
    exclude_urls: list[str] | None = None,
    top_n: int = 5000,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Discover URLs on a site via POST /v1/maps.

    Returns the raw response dict: {id, urls, urls_count, cursor, ...}.
    Results are cached on disk by URL unless use_cache is False.
    """
    cache_text = json.dumps(["map", url, include_urls, exclude_urls, top_n])
    if use_cache:
        cached = _load_cache(cache_text)
        if cached is not None:
            return cached

    payload: dict[str, Any] = {"url": url, "top_n": top_n}
    if include_urls:
        payload["include_urls"] = include_urls
    if exclude_urls:
        payload["exclude_urls"] = exclude_urls

    data = _optional_request("POST", "/maps", payload, timeout=35)

    if use_cache:
        _save_cache(cache_text, data)
    return data


def map_urls(
    url: str,
    *,
    include_urls: list[str] | None = None,
    exclude_urls: list[str] | None = None,
    top_n: int = 5000,
    use_cache: bool = True,
) -> list[str]:
    """Return just the list of discovered URLs for a site."""
    data = map_site(
        url,
        include_urls=include_urls,
        exclude_urls=exclude_urls,
        top_n=top_n,
        use_cache=use_cache,
    )
    return list(data.get("urls") or [])


# ---------------------------------------------------------------------------
# Safe wrappers: never let a single site/URL break the run.
# ---------------------------------------------------------------------------

def scrape_safe(
    url: str,
    *,
    schema: dict[str, Any] | None = None,
    prompt: str | None = None,
    use_cache: bool = True,
) -> tuple[dict[str, Any] | None, OlostepError | None]:
    """Like scrape(), but returns (data, None) on success or (None, error) on failure."""
    try:
        return scrape(url, schema=schema, prompt=prompt, use_cache=use_cache), None
    except OlostepError as exc:
        return None, exc


def map_safe(
    url: str,
    *,
    include_urls: list[str] | None = None,
    exclude_urls: list[str] | None = None,
    top_n: int = 5000,
    use_cache: bool = True,
) -> tuple[dict[str, Any] | None, OlostepError | None]:
    """Like map_site(), but returns (data, None) on success or (None, error) on failure."""
    try:
        return map_site(
            url,
            include_urls=include_urls,
            exclude_urls=exclude_urls,
            top_n=top_n,
            use_cache=use_cache,
        ), None
    except OlostepError as exc:
        return None, exc


def search(
    query: str,
    *,
    limit: int = 10,
    include_domains: list[str] | None = None,
    exclude_domains: list[str] | None = None,
    scrape_options: dict[str, Any] | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Search the web via POST /v1/searches and return the full response dict.

    Returns {id, query, result: {links: [{url, title, description, ...}], ...}}.
    Results are cached on disk by query unless use_cache is False.
    """
    cache_text = f"search:{query}"
    if use_cache:
        cached = _load_cache(cache_text)
        if cached is not None:
            return cached

    payload: dict[str, Any] = {"query": query, "limit": limit}
    if include_domains:
        payload["include_domains"] = include_domains
    if exclude_domains:
        payload["exclude_domains"] = exclude_domains
    if scrape_options is not None:
        payload["scrape_options"] = scrape_options

    data = _post("/searches", payload)

    if use_cache:
        _save_cache(cache_text, data)
    return data


def search_links(
    query: str,
    *,
    limit: int = 10,
    include_domains: list[str] | None = None,
    exclude_domains: list[str] | None = None,
    scrape_options: dict[str, Any] | None = None,
    use_cache: bool = True,
) -> list[dict[str, Any]]:
    """Return just the list of result links for a search query."""
    data = search(
        query,
        limit=limit,
        include_domains=include_domains,
        exclude_domains=exclude_domains,
        scrape_options=scrape_options,
        use_cache=use_cache,
    )
    return list((data.get("result") or {}).get("links") or [])


def search_safe(
    query: str,
    *,
    limit: int = 10,
    include_domains: list[str] | None = None,
    exclude_domains: list[str] | None = None,
    scrape_options: dict[str, Any] | None = None,
    use_cache: bool = True,
) -> tuple[dict[str, Any] | None, OlostepError | None]:
    """Like search(), but returns (data, None) on success or (None, error) on failure."""
    try:
        return search(
            query,
            limit=limit,
            include_domains=include_domains,
            exclude_domains=exclude_domains,
            scrape_options=scrape_options,
            use_cache=use_cache,
        ), None
    except OlostepError as exc:
        return None, exc


def _optional_request(method, path, payload=None, *, timeout=18):
    """Optional requests have short timeouts and never retry a billable POST."""
    try:
        response = requests.request(
            method, BASE_URL + path, headers={"Authorization": f"Bearer {_api_key()}"},
            json=payload if method == "POST" else None,
            params=payload if method == "GET" else None, timeout=timeout,
        )
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict):
            raise ValueError()
        return body
    except (requests.RequestException, ValueError) as exc:
        raise OlostepError("Optional research unavailable") from exc


def answer_sources(item, market):
    """Treat citations as leads only. Never import facts from generated answers."""
    task = (f"Find direct supplier pages for {item} in {market}. "
            "Cite original product or service pages only, excluding directories.")
    key = "answers:" + task
    data = _load_cache(key)
    if data is None:
        data = _optional_request("POST", "/answers", {"task": task}, timeout=35)
        _save_cache(key, data)
    return [url for url in data["result"]["sources"] if isinstance(url, str)]


def _job_pages(kind, payload, limit):
    """Reuse pending job IDs on later runs instead of resubmitting slow jobs."""
    from urllib.parse import quote

    key = kind + ":" + json.dumps(payload, sort_keys=True)
    job = _load_cache(key)
    if job is None:
        job = _optional_request("POST", "/" + kind, payload)
        _save_cache(key, job)
    path = "/" + kind + "/" + quote(job["id"], safe="")
    deadline = time.monotonic() + 15
    while job.get("status") != "completed":
        if job.get("status") in ("failed", "cancelled", "canceled"):
            raise OlostepError("Job failed")
        if time.monotonic() >= deadline:
            raise OlostepTimeoutError("Job pending")
        time.sleep(1)
        job = _optional_request("GET", path, timeout=5)
    collection = "items" if kind == "batches" else "pages"
    listing = _load_cache(path)
    if listing is None:
        listing = _optional_request("GET", path + "/" + collection)
        _save_cache(path, listing)
        _save_cache(key, {"id": path.split("/")[-1], "status": "completed"})
    for record in listing[collection][:limit]:
        if not isinstance(record, dict) or not record.get("retrieve_id"):
            continue
        url = record.get("url")
        if not isinstance(url, str):
            continue
        content_key = "contact:" + url
        content = _load_cache(content_key)
        if content is None:
            try:
                content = _optional_request("GET", "/retrieve", {
                    "retrieve_id": record["retrieve_id"], "formats": ["markdown"]})
            except OlostepError:
                continue
            _save_cache(content_key, content)
        yield url, content.get("result", content)


def batch_contacts(urls):
    if len(urls) != 2:
        raise ValueError("Expected two contact pages")
    items = [{"custom_id": str(i), "url": url} for i, url in enumerate(urls)]
    return _job_pages("batches", {"items": items}, 2)


def crawl_contacts(root, limit):
    if limit not in (1, 2):
        raise ValueError("Expected one or two pages")
    return _job_pages("crawls", {
        "start_url": root, "max_pages": limit, "max_depth": 1,
        "include_external": False, "include_subdomain": False,
        "include_urls": ["/contact*", "/pages/contact*", "/wholesale*"],
        "scrape_options": {"formats": ["markdown"]},
    }, limit)


def cached_contact(url):
    data = _load_cache("contact:" + url) or _load_cache(url)
    if isinstance(data, dict) and data.get("url", url) == url:
        result = data.get("result", data)
        if isinstance(result, dict) and result.get("markdown_content"):
            return result
    return None


def contact_page(url):
    cached = cached_contact(url)
    if cached:
        return cached
    data = _optional_request("POST", "/scrapes", {
        "url_to_scrape": url, "formats": ["markdown"],
    })
    if data.get("url", url) != url:
        raise OlostepError("Unexpected contact page")
    _save_cache("contact:" + url, data)
    return data["result"]
