CREATE TABLE IF NOT EXISTS verra (
  id SERIAL PRIMARY KEY,
  project_id VARCHAR(255) UNIQUE NOT NULL,
  project_name VARCHAR(500),
  description TEXT,
  methodology VARCHAR(100),
  country VARCHAR(100),
  vintage INT,
  price FLOAT,
  available_credits INT,
  category VARCHAR(100),
  image_url TEXT,
  buy_link TEXT,
  registry_status VARCHAR(100),
  project_summary TEXT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS carbonmark (
  id SERIAL PRIMARY KEY,
  project_id VARCHAR(255) NOT NULL,
  project_name VARCHAR(500),
  vintage INT,
  amount FLOAT,
  project_summary TEXT,
  project_link VARCHAR(500),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  last_update TIMESTAMP DEFAULT CURRENT_TIMESTAMP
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
