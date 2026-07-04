-- Verra registry (REAL fields only; price/vintage/supply come from Carbonmark).
CREATE TABLE IF NOT EXISTS verra (
  id SERIAL PRIMARY KEY,
  project_id VARCHAR(255) UNIQUE NOT NULL,
  project_name VARCHAR(500),
  description TEXT,
  methodology VARCHAR(100),          -- real protocol code(s) e.g. VM0047, ACM0006
  country VARCHAR(100),
  region VARCHAR(100),               -- real (Asia, Africa, ...)
  proponent VARCHAR(500),            -- real project developer
  category VARCHAR(100),             -- mapped from real protocolCategories
  protocol_category TEXT,            -- raw protocolCategories text
  registry_status VARCHAR(100),      -- real (Under development / validation / registered ...)
  est_annual_reductions BIGINT,      -- real estAnnualEmissionReductions (tCO2e/yr)
  crediting_start VARCHAR(40),       -- real crediting period start
  crediting_end VARCHAR(40),         -- real crediting period end
  registration_date VARCHAR(40),     -- real createDate
  vintage INT,                       -- kept for compat (unused; NULL)
  price FLOAT,                       -- kept for compat (unused; NULL)
  available_credits INT,             -- kept for compat (unused; NULL)
  image_url TEXT,
  buy_link TEXT,
  project_summary TEXT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
-- Idempotent migration for existing volumes.
ALTER TABLE verra ADD COLUMN IF NOT EXISTS region VARCHAR(100);
ALTER TABLE verra ADD COLUMN IF NOT EXISTS proponent VARCHAR(500);
ALTER TABLE verra ADD COLUMN IF NOT EXISTS protocol_category TEXT;
ALTER TABLE verra ADD COLUMN IF NOT EXISTS est_annual_reductions BIGINT;
ALTER TABLE verra ADD COLUMN IF NOT EXISTS crediting_start VARCHAR(40);
ALTER TABLE verra ADD COLUMN IF NOT EXISTS crediting_end VARCHAR(40);
ALTER TABLE verra ADD COLUMN IF NOT EXISTS registration_date VARCHAR(40);

-- Carbonmark marketplace: REAL per-project spot aggregates (joins to verra on project_id).
DROP TABLE IF EXISTS carbonmark;
CREATE TABLE IF NOT EXISTS carbonmark (
  project_id VARCHAR(255) PRIMARY KEY,   -- "VCS-191" — same id space as verra
  best_price FLOAT,                      -- min purchasePrice (best ask, headline spot $/tCO2e)
  avg_price FLOAT,                       -- mean purchasePrice across listings
  supply FLOAT,                          -- total listed supply
  listing_count INT,                     -- live listings (market depth / liquidity)
  vintage INT,                           -- vintage of the best-ask listing
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS finance (
  id SERIAL PRIMARY KEY,
  ticker VARCHAR(20) NOT NULL UNIQUE,
  company_name TEXT,
  industry TEXT,
  description TEXT,
  gii_score INTEGER,
  stock_price FLOAT,
  market_cap TEXT,
  sustainability_update TEXT,
  esg_rating VARCHAR(10),
  website TEXT,
  price FLOAT,
  volume BIGINT,
  change_percent FLOAT,
  timestamp BIGINT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS news (
  id TEXT PRIMARY KEY,
  title TEXT,
  summary TEXT,
  body TEXT,
  author TEXT,
  date TEXT,
  source TEXT,
  -- Market Intelligence fields (immutable facts only, no stream aggregates)
  classification VARCHAR(20) DEFAULT 'macro', -- 'company' | 'macro'
  ticker VARCHAR(20),                          -- NULL for macro articles
  sentiment_score FLOAT,                       -- VADER compound [-1.0, 1.0]
  image_url TEXT,
  guid TEXT,
  link TEXT,
  published TEXT,
  inserted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Pathway high-impact event output table (surveillance feed)
CREATE TABLE IF NOT EXISTS high_impact_events (
  id TEXT PRIMARY KEY,
  event_type VARCHAR(50),        -- 'HIGH_IMPACT' | 'MACRO_SURGE'
  ticker VARCHAR(20),            -- NULL for macro events
  theme TEXT,                    -- NULL for company events
  classification VARCHAR(20),
  risk_score FLOAT,
  confidence FLOAT,
  rolling_sentiment FLOAT,
  velocity FLOAT,
  article_count INTEGER,
  source_count INTEGER,
  headline_sample TEXT,
  emitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Pathway output tables
CREATE TABLE IF NOT EXISTS pathway_projects (
  project_id TEXT PRIMARY KEY,
  project_name TEXT,
  registry_status TEXT,
  country TEXT,
  vintage INTEGER,
  supply DOUBLE PRECISION,
  time BIGINT,
  diff INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS pathway_news (
  guid TEXT PRIMARY KEY,
  title TEXT,
  link TEXT,
  published TEXT,
  source TEXT,
  summary TEXT,
  time BIGINT,
  diff INTEGER DEFAULT 1
);
