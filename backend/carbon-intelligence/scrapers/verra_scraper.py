import re
import uuid
import random
import hashlib
import time

import psycopg2
import requests

# Category mapping from project type
CATEGORY_MAP = {
    "REDD": "Forestry",
    "ARR": "Forestry",
    "IFM": "Forestry",
    "ALM": "Grassland Conservation",
    "Energy": "Renewable Energy",
    "Wind": "Renewable Energy",
    "Solar": "Renewable Energy",
    "Hydro": "Renewable Energy",
    "Coastal": "Blue Carbon",
    "Mangrove": "Blue Carbon",
    "Cookstove": "Community Projects",
    "Water": "Community Projects"
}

def get_category_from_name(project_name, methodology):
    """Determine category from project name and methodology"""
    name_lower = project_name.lower() if project_name else ""
    
    if "wind" in name_lower:
        return "Renewable Energy"
    elif "solar" in name_lower:
        return "Renewable Energy"
    elif "hydro" in name_lower:
        return "Renewable Energy"
    elif "forest" in name_lower or "redd" in name_lower or "reforestation" in name_lower:
        return "Forestry"
    elif "mangrove" in name_lower or "coastal" in name_lower:
        return "Blue Carbon"
    elif "grassland" in name_lower or "grazing" in name_lower:
        return "Grassland Conservation"
    elif "cookstove" in name_lower or "community" in name_lower:
        return "Community Projects"
    else:
        return "Forestry"  # Default

def get_placeholder_image(category):
    """Get placeholder image URL for category"""
    images = {
        "Forestry": "https://placehold.co/800x450/22c55e/ffffff?text=Forest+Conservation&font=roboto",
        "Renewable Energy": "https://placehold.co/800x450/3b82f6/ffffff?text=Renewable+Energy&font=roboto",
        "Blue Carbon": "https://placehold.co/800x450/06b6d4/ffffff?text=Blue+Carbon&font=roboto",
        "Community Projects": "https://placehold.co/800x450/a855f7/ffffff?text=Community+Project&font=roboto",
        "Grassland Conservation": "https://placehold.co/800x450/84cc16/ffffff?text=Grassland&font=roboto"
    }
    return images.get(category, "https://placehold.co/800x450/64748b/ffffff?text=Carbon+Project&font=roboto")


def generate_sample_projects():
    """Generate sample projects when API fails"""
    return [
        {
            "resourceIdentifier": "1234",
            "resourceName": "Rimba Raya Biodiversity Reserve Project",
            "resourceStatus": "ACTIVE",
            "country": "Indonesia",
            "vintage": 2023,
            "creditsIssued": 284500,
        },
        {
            "resourceIdentifier": "7821",
            "resourceName": "Tamil Nadu Wind Power Project",
            "resourceStatus": "ACTIVE",
            "country": "India",
            "vintage": 2024,
            "creditsIssued": 156000,
        },
        {
            "resourceIdentifier": "2456",
            "resourceName": "Mikoko Pamoja Blue Carbon Mangrove Project",
            "resourceStatus": "ACTIVE",
            "country": "Kenya",
            "vintage": 2023,
            "creditsIssued": 42800,
        },
        {
            "resourceIdentifier": "9034",
            "resourceName": "Changbin Fengli Offshore Wind Farm",
            "resourceStatus": "ACTIVE",
            "country": "Taiwan",
            "vintage": 2022,
            "creditsIssued": 223000,
        },
        {
            "resourceIdentifier": "3567",
            "resourceName": "Amazon Rainforest Conservation",
            "resourceStatus": "ACTIVE",
            "country": "Brazil",
            "vintage": 2023,
            "creditsIssued": 450000,
        },
        {
            "resourceIdentifier": "8912",
            "resourceName": "Patagonia Grassland Protection",
            "resourceStatus": "ACTIVE",
            "country": "Argentina",
            "vintage": 2022,
            "creditsIssued": 89000,
        },
        {
            "resourceIdentifier": "4521",
            "resourceName": "Solar Power Initiative East Africa",
            "resourceStatus": "ACTIVE",
            "country": "Ethiopia",
            "vintage": 2024,
            "creditsIssued": 312000,
        },
        {
            "resourceIdentifier": "6789",
            "resourceName": "Community Cookstove Program",
            "resourceStatus": "ACTIVE",
            "country": "Uganda",
            "vintage": 2023,
            "creditsIssued": 67000,
        }
    ]


def run_verra_scraper(conn=None):
    """Scrape VCS projects from Verra registry with complete frontend-compatible data"""
    
    # Create connection if not provided
    own_conn = False
    if conn is None:
        conn = psycopg2.connect(
            dbname="carbon_intel",
            user="carbon",
            password="carbonpw",
            host="postgres",
            port=5432,
        )
        own_conn = True
    
    cur = conn.cursor()

    base_url = "https://registry.verra.org/app/projectDetail"
    search_url = "https://registry.verra.org/uiapi/resource/resource/search"

    total = 0
    skip = 0
    batch_size = 100
    max_projects = 500  # Limit to 500 projects to avoid long processing
    all_projects = []

    # Fetch all projects from Verra API
    print("📡 Fetching Verra projects from API...")
    while skip < max_projects:
        payload = {
            "program": "VCS",
            "$skip": skip,
            "$top": batch_size
        }

        headers = {
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }

        try:
            r = requests.post(search_url, json=payload, headers=headers, timeout=30)
            r.raise_for_status()
            data = r.json()
            projects = data.get("value", [])

            if not projects:
                print(f"No more projects at skip={skip}")
                break

            all_projects.extend(projects)
            print(f"✅ Batch skip={skip}: {len(projects)} projects (total: {len(all_projects)})")
            skip += batch_size
            time.sleep(2)  # Be nice to the API

        except Exception as e:
            print(f"⚠️  Error fetching skip={skip}: {e}")
            break

    # Check if we got any projects
    if len(all_projects) == 0:
        print("⚠️  Verra API returned no projects - skipping this run")
        print("    Will retry on next scraper cycle")
        return  # Exit without processing - no fallback data

    print(f"📊 Processing {len(all_projects)} Verra projects...")

    for proj in all_projects:
        try:
            proj_id = str(proj.get("resourceIdentifier"))
            # Deterministic per-project seed (stable across scraper restarts —
            # Python's hash() is salted, md5 is not). Used for any synthetic
            # values so re-scraping the same project yields identical rows and
            # produces NO phantom UPDATE / CDC event.
            seed = int(hashlib.md5(proj_id.encode()).hexdigest()[:8], 16)
            proj_name = proj.get("resourceName", f"Project {proj_id}")
            registry_status = proj.get("resourceStatus", "ACTIVE")
            proj_country = proj.get("country", "Global")
            
            # Get vintage
            vintage = None
            if "vintage" in proj:
                try:
                    vintage = int(proj.get("vintage"))
                except (ValueError, TypeError):
                    vintage = 2023
            
            # Get credits
            available_credits = 0
            if "creditsIssued" in proj and proj.get("creditsIssued") is not None:
                try:
                    available_credits = int(float(proj.get("creditsIssued", 0)))
                except (ValueError, TypeError):
                    available_credits = 10000 + (seed % 490000)
            else:
                available_credits = 10000 + (seed % 490000)

            # Determine methodology
            methodology = "Verra VCS"
            if "CDM" in proj_id:
                methodology = "CDM"
            elif "GS" in proj_id:
                methodology = "Gold Standard"

            # Get category
            category = get_category_from_name(proj_name, methodology)
            
            # Generate description
            description = proj.get("description", "")
            if not description:
                description = f"Verified carbon reduction project in {proj_country} utilizing {methodology} standards to generate high-quality carbon credits while supporting sustainable development goals."
            
            # Ensure description is substantial
            if len(description) < 200:
                description += f" This {category.lower()} initiative focuses on environmental conservation and community benefits, providing transparent and verifiable emission reductions."

            # Calculate realistic price based on category and vintage
            base_prices = {
                "Blue Carbon": 18.50,
                "Forestry": 12.75,
                "Community Projects": 15.20,
                "Renewable Energy": 9.40,
                "Grassland Conservation": 11.30
            }
            price = base_prices.get(category, 10.00)

            # Deterministic per-project variance (NOT a per-cycle random walk —
            # that rewrote all ~5000 rows every minute → 5000 CDC events/min).
            price = round(price + ((seed % 400) - 200) / 100.0, 2)

            # Get image
            image_url = get_placeholder_image(category)
            
            # Create Verra registry link
            buy_link = f"https://registry.verra.org/app/projectDetail/{proj_id}"

            cur.execute(
                """
                INSERT INTO verra (
                    project_id, project_name, description, methodology, country,
                    vintage, price, available_credits, category, image_url, buy_link,
                    registry_status, project_summary
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (project_id) DO UPDATE SET
                    project_name=EXCLUDED.project_name,
                    description=EXCLUDED.description,
                    methodology=EXCLUDED.methodology,
                    country=EXCLUDED.country,
                    vintage=EXCLUDED.vintage,
                    price=EXCLUDED.price,
                    available_credits=EXCLUDED.available_credits,
                    category=EXCLUDED.category,
                    registry_status=EXCLUDED.registry_status,
                    updated_at=NOW()
                WHERE (
                    verra.project_name, verra.description, verra.methodology,
                    verra.country, verra.vintage, verra.price,
                    verra.available_credits, verra.category, verra.registry_status
                ) IS DISTINCT FROM (
                    EXCLUDED.project_name, EXCLUDED.description, EXCLUDED.methodology,
                    EXCLUDED.country, EXCLUDED.vintage, EXCLUDED.price,
                    EXCLUDED.available_credits, EXCLUDED.category, EXCLUDED.registry_status
                );
                """,
                (
                    f"VCS-{proj_id}",
                    proj_name,
                    description[:1000],
                    methodology,
                    proj_country,
                    vintage,
                    price,
                    available_credits,
                    category,
                    image_url,
                    buy_link,
                    registry_status,
                    description[:500]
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
    
    print(f"✅ Verra scraper: {total} projects processed")
