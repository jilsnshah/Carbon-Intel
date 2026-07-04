"""
Verra (VCS) registry scraper — REAL registry data only.

Pulls live projects from the Verra registry search API and stores the fields
the API actually returns. It does NOT synthesize price / vintage / issued
credits: Verra is a *registry*, not a market, so it has no per-project spot
price, and the search endpoint returns neither a tradeable vintage nor issued
credit counts. Those come from the marketplace (Carbonmark) and are joined
downstream in Pathway on project_id ("VCS-<id>"), which matches Carbonmark's
`creditId.projectId` exactly.

Real fields captured here:
  resourceIdentifier -> project_id ("VCS-<id>")
  resourceName       -> project_name
  proponent          -> proponent
  country / region   -> country / region
  protocolCategories -> category (mapped) + protocol_category (raw)
  protocols          -> methodology (e.g. VM0047, ACM0006)
  resourceStatus     -> registry_status (Under development / validation / registered ...)
  estAnnualEmissionReductions -> est_annual_reductions (real estimate)
  creditingPeriodStartDate/EndDate -> crediting_start / crediting_end
  createDate         -> registration_date
"""

import time

import psycopg2
import requests


# Map Verra's real `protocolCategories` text to a clean display category.
def map_category(protocol_categories, sub_categories, protocols, project_name):
    text = " ".join(
        str(x or "") for x in (protocol_categories, sub_categories, protocols, project_name)
    ).lower()

    if any(k in text for k in ("redd", "arr", "ifm", "afolu", "forest", "reforest", "agriculture forestry")):
        return "Forestry & Land Use"
    if any(k in text for k in ("mangrove", "coastal", "wetland", "blue carbon", "seagrass")):
        return "Blue Carbon"
    if any(k in text for k in ("wind", "solar", "hydro", "geothermal", "renewable", "energy industries")):
        return "Renewable Energy"
    if any(k in text for k in ("energy demand", "efficiency", "cookstove", "lighting")):
        return "Energy Efficiency"
    if any(k in text for k in ("waste handling", "landfill", "wastewater", "biogas", "biomass waste")):
        return "Waste & Biogas"
    if any(k in text for k in ("transport", "fuel", "mobility")):
        return "Transport"
    if any(k in text for k in ("grassland", "grazing", "soil")):
        return "Grassland & Soil"
    if any(k in text for k in ("manufacturing", "chemical", "cement", "metal", "fugitive")):
        return "Industrial"
    return "Other"


def _to_int(v):
    try:
        return int(float(v))
    except (ValueError, TypeError):
        return None


def run_verra_scraper(conn=None):
    """Scrape live VCS projects from the Verra registry (real fields only)."""

    own_conn = False
    if conn is None:
        conn = psycopg2.connect(
            dbname="carbon_intel", user="carbon", password="carbonpw",
            host="postgres", port=5432,
        )
        own_conn = True

    cur = conn.cursor()
    search_url = "https://registry.verra.org/uiapi/resource/resource/search"

    skip = 0
    batch_size = 100
    max_projects = 500
    all_projects = []

    print("📡 Fetching Verra projects from registry API...")
    while skip < max_projects:
        payload = {"program": "VCS", "$skip": skip, "$top": batch_size}
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        }
        try:
            r = requests.post(search_url, json=payload, headers=headers, timeout=30)
            r.raise_for_status()
            projects = r.json().get("value", [])
            if not projects:
                break
            all_projects.extend(projects)
            print(f"✅ Batch skip={skip}: {len(projects)} (total {len(all_projects)})")
            skip += batch_size
            time.sleep(2)
        except Exception as e:
            print(f"⚠️  Error fetching skip={skip}: {e}")
            break

    if not all_projects:
        print("⚠️  Verra API returned no projects - skipping this run")
        cur.close()
        if own_conn:
            conn.close()
        return

    print(f"📊 Processing {len(all_projects)} Verra projects...")
    total = 0
    for proj in all_projects:
        try:
            rid = proj.get("resourceIdentifier")
            if rid is None:
                continue
            project_id = f"VCS-{rid}"
            project_name = proj.get("resourceName") or f"VCS Project {rid}"
            proponent = proj.get("proponent")
            country = proj.get("country") or "Global"
            region = proj.get("region")
            protocol_category = proj.get("protocolCategories")
            sub_categories = proj.get("protocolSubCategories")
            protocols = proj.get("protocols")            # real methodology code(s)
            registry_status = proj.get("resourceStatus") or "Unknown"
            est_annual = _to_int(proj.get("estAnnualEmissionReductions"))
            crediting_start = proj.get("creditingPeriodStartDate")
            crediting_end = proj.get("creditingPeriodEndDate")
            registration_date = proj.get("createDate")

            category = map_category(protocol_category, sub_categories, protocols, project_name)
            methodology = (protocols or "VCS")[:100]
            buy_link = f"https://registry.verra.org/app/projectDetail/VCS/{rid}"
            description = (
                f"{project_name} — a {category} project by {proponent or 'multiple proponents'} "
                f"in {country} ({region or 'n/a'}), methodology {methodology}, "
                f"status: {registry_status}."
            )

            # De-amplified upsert: only write on a real change so re-scraping the
            # same registry snapshot produces NO phantom UPDATE / CDC event storm.
            cur.execute(
                """
                INSERT INTO verra (
                    project_id, project_name, description, methodology, country, region,
                    proponent, category, protocol_category, registry_status,
                    est_annual_reductions, crediting_start, crediting_end,
                    registration_date, buy_link, project_summary
                )
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (project_id) DO UPDATE SET
                    project_name=EXCLUDED.project_name,
                    description=EXCLUDED.description,
                    methodology=EXCLUDED.methodology,
                    country=EXCLUDED.country,
                    region=EXCLUDED.region,
                    proponent=EXCLUDED.proponent,
                    category=EXCLUDED.category,
                    protocol_category=EXCLUDED.protocol_category,
                    registry_status=EXCLUDED.registry_status,
                    est_annual_reductions=EXCLUDED.est_annual_reductions,
                    crediting_start=EXCLUDED.crediting_start,
                    crediting_end=EXCLUDED.crediting_end,
                    registration_date=EXCLUDED.registration_date,
                    updated_at=NOW()
                WHERE (
                    verra.project_name, verra.methodology, verra.country, verra.region,
                    verra.proponent, verra.category, verra.registry_status,
                    verra.est_annual_reductions
                ) IS DISTINCT FROM (
                    EXCLUDED.project_name, EXCLUDED.methodology, EXCLUDED.country, EXCLUDED.region,
                    EXCLUDED.proponent, EXCLUDED.category, EXCLUDED.registry_status,
                    EXCLUDED.est_annual_reductions
                );
                """,
                (
                    project_id, project_name, description[:1000], methodology, country, region,
                    proponent, category, protocol_category, registry_status,
                    est_annual, crediting_start, crediting_end,
                    registration_date, buy_link, description[:500],
                ),
            )
            conn.commit()
            total += 1
        except Exception as e:
            print(f"❌ Error processing project {proj.get('resourceIdentifier')}: {e}")
            conn.rollback()
            continue

    cur.close()
    if own_conn:
        conn.close()
    print(f"✅ Verra scraper: {total} projects processed (real registry fields)")
