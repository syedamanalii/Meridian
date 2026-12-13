# Meridian — Study-Abroad ETL & University Recommender

Meridian builds a local dataset of universities and master's programs across 20 countries from open sources
(ROR, Wikidata, official program pages) and ranks programs for a student profile as Safer, Good Fit or Reach.
It runs entirely offline on local JSON/CSV files: no paid APIs, no database server.

## Architecture

```
ROR v2 dump ──► ror_ingest ──► wikidata_enrich ──► institutions_tier1.json
                                                        │
seed URLs ──► extract_programs (Crawl4AI + regex rules, optional free LLM)
manual CSV / curated catalog ──────────────────────────┤
                                                        ▼
              normalize (RapidFuzz ROR matching, USD tuition, 4.0 GPA, Pydantic v2 validation)
                                                        ▼
              anomaly_check (Isolation Forest flags outlier tuition / GPA / IELTS)
                                                        ▼
              fit_engine (weighted Safer / Good Fit / Reach) + ml_matcher (TF-IDF cosine similarity)
                                                        ▼
              Streamlit dashboard (filters, clickable program cards, detail page, similar programs)
```

- **Ingestion:** `src/etl/ror_ingest.py` filters active education institutions in the target countries;
  `wikidata_enrich.py` fills missing Wikidata IDs and websites through cached SPARQL queries.
- **Extraction:** `extract_programs.py` crawls program pages and applies rules first. With `FREE_ONLY = True`
  it only falls back to a local Ollama model or Gemini's free tier, and runs rules-only if neither is reachable.
- **Normalization:** `normalize.py` resolves institution names with RapidFuzz (`WRatio ≥ 88`), converts
  tuition to annual USD and GPA to a 4.0 scale, and merges sources (manual > scraped > curated).
- **Scoring:** `src/scoring/fit_engine.py` weights Academic 35%, Budget 30%, Eligibility 20% and
  Country & Domain 15%. Safer is 85-100%, Good Fit 65-84% and Reach below 65%. Each missed hard minimum
  (GPA, IELTS, budget, GRE) cuts the score by 15% and stops a program from being Safer.

## Screenshots

![Dashboard](docs/screenshot_1_dashboard.png)

![Recommendations](docs/screenshot_2_recommendations.png)

## Quickstart

Requires Python 3.13. Run every command from the project root.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Build the program dataset from the bundled curated catalog (offline)
python -m src.etl.normalize
python -m src.etl.anomaly_check

streamlit run src/app.py
```

### Full pipeline (optional)

Download a ROR v2 data dump from https://zenodo.org/communities/ror-data and save it as
`data/raw/ror_data.json`, then run:

```bash
crawl4ai-setup                        # one-time browser setup for the crawler
python -m src.etl.ror_ingest          # -> data/processed/institutions_tier1.json
python -m src.etl.wikidata_enrich     # set WIKIDATA_CONTACT first; --offline uses the cache only
python -m src.etl.extract_programs    # --no-llm for rules-only extraction
python -m src.etl.normalize
python -m src.etl.anomaly_check
```

Curated catalog figures in `data/seed/curated_programs.csv` are approximate. Verify them on the official page.

## Tests

The suite is offline and needs no network or LLM.

```bash
python -m pytest tests -q
```

## Project layout

```
src/
  app.py              Streamlit entry point
  ui_components.py    HTML for the header, program cards and detail page
  style.css           dashboard theme
  ui_helpers.py       data loading, catalog, filtering, formatting
  config.py           countries, currencies, FX rates, paths, FREE_ONLY
  utils.py            JSON read/write, median imputation
  schemas.py          Pydantic v2 models: Institution, Program, StudentProfile
  etl/                ror_ingest, wikidata_enrich, extract_programs, matching, curated_catalog, normalize, anomaly_check
  scoring/            fit_engine, ml_matcher, specializations
data/
  seed/               curated_programs.csv
  raw/                ROR dump, seed URLs, manual programs, caches (git-ignored)
  processed/          generated JSON (git-ignored)
tests/                pytest suite
```
