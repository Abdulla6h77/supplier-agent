"""Usage: python smoke_test.py URL1 URL2 URL3   (use real product pages)"""
import json
import os
import sys

import requests

key = os.environ.get("OLOSTEP_API_KEY")
if not key:
    sys.exit("Set OLOSTEP_API_KEY first.")

schema = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "price": {"type": "number"},
        "currency": {"type": "string"},
        "availability": {"type": "string"},
    },
}

for url in sys.argv[1:]:
    print(f"\n=== {url}")
    try:
        r = requests.post(
            "https://api.olostep.com/v1/scrapes",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "url_to_scrape": url,
                "formats": ["json"],
                "llm_extract": {"schema": schema},
            },
            timeout=150,
        )
        r.raise_for_status()
        data = r.json()
        content = data.get("result", {}).get("json_content")
        if content:
            print(json.dumps(json.loads(content), indent=2))
        else:
            print("No JSON returned:", json.dumps(data)[:800])
    except Exception as e:
        print("FAILED:", e)
