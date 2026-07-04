"""
Carbonmark marketplace scraper — REAL voluntary-carbon spot prices.

Verra is a registry with no price; Carbonmark is a live VCM exchange. Its public
`/prices` endpoint returns real listings, each carrying `listing.creditId.projectId`
in the SAME id space as Verra ("VCS-191"). We aggregate listings per project into
a best ask (min purchase price), a volume-ish listing depth, average price, and
the traded vintage — then Pathway joins this to the Verra registry on project_id.

Per project we store:
  best_price   = min purchasePrice  (best ask, the headline spot)
  avg_price    = mean purchasePrice  (skewed by outliers; kept for context)
  supply       = sum of listed supply across listings
  listing_count= number of live listings (market depth / liquidity)
  vintage      = vintage of the best-ask listing (real tradeable vintage)
"""

import statistics

import psycopg2
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

PRICES_API = "https://api.carbonmark.com/prices"


def _session():
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=2,
                  status_forcelist=[429, 500, 502, 503, 504],
                  allowed_methods=["GET"])
    s.mount("https://", HTTPAdapter(max_retries=retry))
    return s


def _to_float(v):
    try:
        return float(v)
    except (ValueError, TypeError):
        return None


def run_carbonmark_scraper(conn=None):
    """Fetch live Carbonmark listings and store per-project spot aggregates."""

    own_conn = False
    if conn is None:
        conn = psycopg2.connect(
            dbname="carbon_intel", user="carbon", password="carbonpw",
            host="postgres", port=5432,
        )
        own_conn = True
    cur = conn.cursor()

    print("📡 Fetching Carbonmark live prices...")
    try:
        r = _session().get(PRICES_API, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        r.raise_for_status()
        listings = r.json()
    except Exception as e:
        print(f"⚠️  Carbonmark /prices failed: {e} - skipping this run")
        cur.close()
        if own_conn:
            conn.close()
        return

    if not isinstance(listings, list) or not listings:
        print("⚠️  Carbonmark returned no listings - skipping this run")
        cur.close()
        if own_conn:
            conn.close()
        return

    # Aggregate listings per project_id (only VCS-linked; that's what joins to Verra).
    by_proj = {}
    for x in listings:
        listing = x.get("listing") or {}
        cid = listing.get("creditId") or {}
        pid = cid.get("projectId")
        price = _to_float(x.get("purchasePrice"))
        if not pid or not str(pid).startswith("VCS") or price is None or price <= 0:
            continue
        supply = _to_float(x.get("supply")) or 0.0
        vintage = cid.get("vintage")
        agg = by_proj.setdefault(pid, {"prices": [], "supply": 0.0, "count": 0, "best_vintage": None, "best_price": None})
        agg["prices"].append(price)
        agg["supply"] += supply
        agg["count"] += 1
        if agg["best_price"] is None or price < agg["best_price"]:
            agg["best_price"] = price
            agg["best_vintage"] = vintage

    print(f"📊 {len(listings)} listings -> {len(by_proj)} VCS projects with live prices")

    stored = 0
    for pid, agg in by_proj.items():
        try:
            prices = agg["prices"]
            best_price = round(min(prices), 4)
            avg_price = round(statistics.fmean(prices), 4)
            vintage = None
            try:
                vintage = int(agg["best_vintage"]) if agg["best_vintage"] is not None else None
            except (ValueError, TypeError):
                vintage = None
            # De-amplified upsert: skip write when nothing changed (avoids CDC storm).
            cur.execute(
                """
                INSERT INTO carbonmark (
                    project_id, best_price, avg_price, supply, listing_count, vintage
                ) VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT (project_id) DO UPDATE SET
                    best_price=EXCLUDED.best_price,
                    avg_price=EXCLUDED.avg_price,
                    supply=EXCLUDED.supply,
                    listing_count=EXCLUDED.listing_count,
                    vintage=EXCLUDED.vintage,
                    updated_at=NOW()
                WHERE (
                    carbonmark.best_price, carbonmark.avg_price, carbonmark.supply,
                    carbonmark.listing_count, carbonmark.vintage
                ) IS DISTINCT FROM (
                    EXCLUDED.best_price, EXCLUDED.avg_price, EXCLUDED.supply,
                    EXCLUDED.listing_count, EXCLUDED.vintage
                );
                """,
                (pid, best_price, avg_price, round(agg["supply"], 2), agg["count"], vintage),
            )
            conn.commit()
            stored += 1
        except Exception as e:
            print(f"⚠️  Error storing {pid}: {e}")
            conn.rollback()
            continue

    cur.close()
    if own_conn:
        conn.close()
    print(f"✅ Carbonmark: {stored} projects with real spot prices")
