import re

with open("backend/carbon-intelligence/server/pipeline.py", "r") as f:
    content = f.read()

# Replace outputs
old_outputs = """    # ------------------------------------------------------------------
    # 7. OUTPUTS
    # ------------------------------------------------------------------

    # Standard pass-through streams (news and finance for existing RAG + UI)
    pw.io.jsonlines.write(news,    "./output/news.jsonl")
    pw.io.jsonlines.write(finance, "./output/finance.jsonl")
    pw.io.jsonlines.write(verra,   "./output/projects.jsonl")

    # Enriched intelligence streams
    all_enriched_news = company_enriched.promise_universes_are_disjoint(macro_enriched).concat(macro_enriched)
    pw.io.jsonlines.write(all_enriched_news, "./output/enriched_news.jsonl")
    pw.io.jsonlines.write(company_risk,      "./output/company_risk.jsonl")
    pw.io.jsonlines.write(macro_risk,        "./output/macro_trends.jsonl")
    all_high_impact = high_impact_company.promise_universes_are_disjoint(high_impact_macro).concat(high_impact_macro)
    pw.io.jsonlines.write(all_high_impact, "./output/high_impact_events.jsonl")"""

new_outputs = """    # ------------------------------------------------------------------
    # 7. OUTPUTS
    # ------------------------------------------------------------------

    postgres_settings = {
        "host": "postgres",
        "port": "5432",
        "dbname": "carbon_serving",
        "user": "carbon",
        "password": "carbonpw",
    }

    # Standard pass-through streams (news and finance for existing RAG + UI)
    pw.io.jsonlines.write(news,    "./output/news.jsonl")
    pw.io.jsonlines.write(finance, "./output/finance.jsonl")
    pw.io.jsonlines.write(verra,   "./output/projects.jsonl")

    # Enriched intelligence streams
    all_enriched_news = company_enriched.promise_universes_are_disjoint(macro_enriched).concat(macro_enriched)
    
    # 1. Enriched News
    pw.io.postgres.write(
        all_enriched_news, 
        postgres_settings, 
        table_name="enriched_news", 
        output_table_type="snapshot", 
        primary_key=[all_enriched_news.id]
    )
    
    # 2. Companies (join finance and company_risk if needed, but for now we can just write company_risk and let UI map it, or write to separate tables. Let's write them both to 'companies', wait pw doesn't easily upsert across streams)
    
    # Let's write company_risk to 'companies' table for now, since it has ticker, risk_score etc. Wait, we need price too.
    # We can join finance and company_risk:
    finance_for_join = finance.select(
        ticker=pw.this.ticker,
        current_price=pw.this.price,
        price_change=pw.cast(float, 0.0), # Mock
        market_cap=pw.this.market_cap,
        industry=pw.this.industry,
        volume=pw.this.volume
    )
    
    company_merged = finance_for_join.join(
        company_risk,
        finance_for_join.ticker == company_risk.ticker
    ).select(
        ticker = finance_for_join.ticker,
        company_name = company_risk.company_name,
        current_price = finance_for_join.current_price,
        price_change = finance_for_join.price_change,
        market_cap = finance_for_join.market_cap,
        industry = finance_for_join.industry,
        volume = finance_for_join.volume,
        rolling_sentiment = company_risk.rolling_sentiment,
        sentiment_score = company_risk.sentiment_score,
        news_volume = company_risk.news_volume,
        risk_score = company_risk.risk_score,
        risk_factors = company_risk.risk_factors,
        analysis = company_risk.analysis,
        timestamp = company_risk.timestamp
    )
    
    pw.io.postgres.write(
        company_merged, 
        postgres_settings, 
        table_name="companies", 
        output_table_type="snapshot", 
        primary_key=[company_merged.ticker]
    )

    # 3. Macro Trends
    macro_risk_with_id = macro_risk.select(
        theme = pw.this.theme,
        risk_score = pw.this.risk_score,
        risk_factors = pw.this.risk_factors,
        analysis = pw.this.analysis,
        timestamp = pw.this.timestamp,
        rolling_sentiment = pw.this.rolling_sentiment,
        sentiment_score = pw.this.sentiment_score,
        news_volume = pw.this.news_volume
    )
    pw.io.postgres.write(
        macro_risk_with_id, 
        postgres_settings, 
        table_name="macro_trends", 
        output_table_type="snapshot", 
        primary_key=[macro_risk_with_id.theme]
    )

    # 4. High Impact Events
    all_high_impact_with_id = all_high_impact.select(
        event_id = pw.coalesce(pw.this.ticker, pw.this.theme),
        event_type = pw.this.event_type,
        ticker = pw.this.ticker,
        theme = pw.this.theme,
        classification = pw.this.classification,
        risk_score = pw.this.risk_score,
        confidence = pw.this.confidence,
        rolling_sentiment = pw.this.rolling_sentiment,
        velocity = pw.this.velocity,
        article_count = pw.this.article_count,
        source_count = pw.this.source_count,
        headline_sample = pw.this.headline_sample
    )
    all_high_impact_with_id = all_high_impact_with_id.filter(all_high_impact_with_id.event_id.is_not_none())
    
    pw.io.postgres.write(
        all_high_impact_with_id, 
        postgres_settings, 
        table_name="high_impact_events", 
        output_table_type="snapshot", 
        primary_key=[all_high_impact_with_id.event_id]
    )
    
    # 5. Projects
    verra_with_id = verra.select(
        project_id = pw.this.id,
        name = pw.this.name,
        developer = pw.this.developer,
        type = pw.this.type,
        region = pw.this.region,
        status = pw.this.status,
        available_credits = pw.cast(int, pw.this.available_credits),
        price = pw.this.price,
        rating = pw.this.rating,
        vintage = pw.this.vintage,
        registry = pw.this.registry,
        description = pw.this.description
    )
    pw.io.postgres.write(
        verra_with_id, 
        postgres_settings, 
        table_name="projects", 
        output_table_type="snapshot", 
        primary_key=[verra_with_id.project_id]
    )"""

content = content.replace(old_outputs, new_outputs)

with open("backend/carbon-intelligence/server/pipeline.py", "w") as f:
    f.write(content)

