# Prospect Discovery

Prospect Discovery turns a natural-language audience and location into a short list of public profiles supported by search-index evidence. FastAPI serves the JSON API and a same-origin frontend. Pydantic validates the API contract and Gemini output, and HTTPX calls authorized providers with bounded asynchronous requests. See [REVIEW.md](REVIEW.md) for observed results and remaining acceptance checks.

```mermaid
flowchart LR
    A[Browser or API client] --> B[FastAPI validation and quota]
    B --> C[Gemini intent JSON]
    C --> D[Parallel scoped searches]
    D --> E[Canonical URLs and evidence checks]
    E -->|No qualified profiles| H[Bounded leadership, business or community search]
    H --> F[Conservative identity matching]
    E --> F
    F --> G[Exact response contract]
```

Configuration is in `app/config.py`, HTTP routes in `app/main.py`, schemas in `app/schemas.py`, provider and evidence processing in `app/services/`, and platform rules in `app/platforms/`. The static frontend uses native HTML, CSS and JavaScript. `tests/` contains provider fixtures and a separate opt-in live suite.

## Local setup

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
# Set DATABASE_URL=sqlite:///workspace.db in .env, or provide a PostgreSQL URL.
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 4000
Invoke-RestMethod http://127.0.0.1:4000/health
```

Open `http://127.0.0.1:4000/` for the public landing page. `/login`, `/signup`, and
`/dashboard` provide the workspace. `/docs` exposes the Swagger API and `/health`
returns `{"status":"ok"}`.

Configure the ignored `.env` or set server environment variables, which take precedence.

| Setting | Value |
| --- | --- |
| `DATABASE_URL` | Required for authentication, sessions, history, and saved prospects. PostgreSQL is recommended in production; SQLite is suitable for local verification. |
| `APP_ORIGIN` | Exact browser origin, for example `http://localhost:4000` locally or `https://example.onrender.com` in production. |
| `SMTP_HOST` | SMTP server used for password recovery. Leave empty to explicitly disable recovery email delivery. |
| `SMTP_PORT` | SMTP port, default `587`. |
| `SMTP_MODE` | `starttls` or `ssl`. |
| `SMTP_FROM` | Sender address used for password recovery mail. |
| `SMTP_USERNAME` | Optional SMTP login name. |
| `SMTP_PASSWORD` | Optional SMTP password. |

P0 discovery intelligence settings:

| Setting | Default | Purpose |
| --- | --- | --- |
| `AI_RELEVANCE_ENABLED` | `true` | Runs bounded Gemini candidate evaluation after deterministic filtering. |
| `CONTACT_ENRICHMENT_ENABLED` | `false` | Enables optional contact enrichment for already validated prospects. |
| `FIRECRAWL_API_KEY` | Empty | Enables optional official-page scraping through Firecrawl. |
| `MAX_ENRICHMENT_CANDIDATES` | `4` | Maximum prospects considered by enrichment per discovery. |
| `MAX_SEARCH_REQUESTS_PER_DISCOVERY` | `8` | Maximum enrichment search operations. |
| `MAX_SCRAPE_REQUESTS_PER_DISCOVERY` | `2` | Maximum official-page scrape operations. |
| `MAX_LLM_CALLS_PER_DISCOVERY` | `2` | Maximum contact-extraction LLM calls. |
| `DISCOVERY_TIMEOUT_SECONDS` | `30` | Discovery deadline. |
| `ENRICHMENT_CACHE_TTL` | `3600` | Contact cache lifetime in seconds. |

| Setting | Value |
| --- | --- |
| `GEMINI_API_KEY` | Required Gemini Developer API key |
| `GEMINI_MODEL` | Defaults to `gemini-3.1-flash-lite` |
| `SEARCH_PROVIDER` | `serper` for Google results or `brave` for Brave's index |
| `SERPER_API_KEY` | Required when using Serper |
| `BRAVE_API_KEY` | Required when using Brave |

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:4000/prospect-discovery -ContentType application/json -Body '{"query":"Startup founders in London UK"}'
```

The response below illustrates the successful empty shape. It is a contract example.

```json
{"success":true,"query":"Startup founders in London UK","total_prospects":0,"prospects":[]}
```

Each prospect contains `name`, `location`, and `social_link`. Each link contains `platform` and `link`. Missing credentials produce 503, complete upstream failure produces 502, and an expired deadline produces 504. A partial search can return the available results. Service logs record failed platforms and provider reason codes.

## Discovery and coverage

| Source | Implemented capability |
| --- | --- |
| Google | Indexed results through Serper when selected. Google result pages are excluded from prospects |
| LinkedIn | Indexed personal and company profile paths (`/in/`, `/company/`) with regional normalization |
| X, YouTube, Instagram, Facebook, Threads | Indexed profile, channel, and handle URLs with platform branding stripped, scoped query exclusions, and bio clause qualification |
| WhatsApp, Email, Phone | Public contact extraction (`mailto:`, `tel:`, `wa.me`) from verified public search snippets and domain-corroborated contact pages |

Serper and Brave are separate index providers. The application reads only the selected provider. Direct platform integrations and live page verification are outside the current implementation. Use a provider account whose terms permit the intended search use and in-memory caching. [Serper](https://serper.dev/) · [Brave Web Search](https://api-dashboard.search.brave.com/app/documentation/web-search/get-started)

The model extracts intent and never receives indexed page content. Platform searches use server-defined site scopes and quoted, normalized intent terms. Professional LinkedIn searches try a scoped role and industry query before a broader query. A result must have an allowed profile path, a name in the indexed title, separate audience evidence, and a location statement matching the requested geography. When a profession is specified, it must appear as the subject's role in the headline. Indexed descriptions may be stale, ambiguous, or sparse. Strict matching can miss real prospects, especially across synonyms or different geographical spellings. Exact URLs are deduplicated first. Cross-platform consolidation requires reciprocal, explicitly labeled profile references in indexed evidence and the same normalized name and location. Search snippets alone never authorize contacting a prospect.

## Security and verification

The app sends outbound requests only to fixed provider hosts. TLS verification stays enabled, and HTTP redirects are disabled. The server never fetches prospect URLs. The API enforces request body size and deadlines. Provider responses have size caps, retry budgets, and deadlines. Search fan-out and caching are bounded, and a single-worker discovery budget limits cost and concurrent work. Rate limits are process-wide, so use gateway-level per-client limits when operating a public multi-instance service. Browser requests stay same-origin, and the frontend uses a content security policy and text-only rendering for external strings.

Run the local suite and lint or scan tools from the virtual environment. To run all five required queries against authorized APIs, configure the keys, then run the live suite explicitly.

```powershell
.\.venv\Scripts\python -m pytest -W error
.\.venv\Scripts\python -m ruff check .
.\.venv\Scripts\python -m bandit -r app
.\.venv\Scripts\python -m pip_audit -r requirements.txt
$env:RUN_LIVE_DISCOVERY = '1'
.\.venv\Scripts\python -m pytest -m live -s --log-cli-level=INFO
```

The live suite reports HTTP status, elapsed time, result count, and returned platforms. Set `RUN_LIVE_DISCOVERY_TRACE=1` to append per-scope queries and counts to `.venv/discovery-after.jsonl`. Set `RUN_LIVE_DISCOVERY_EVIDENCE=1` to print returned public profile links. The [stage audit](DISCOVERY_AUDIT.md) records observed intent, filtering counts, and hybrid fallback coverage. [REVIEW.md](REVIEW.md) records the manual evidence checks. Requests and results from mocked tests are synthetic fixtures.

When indexed profiles yield no qualified results, professional searches can look for public leadership evidence and verify up to two claims against LinkedIn. The role claim must come from a domain-matched organization page or agreeing excerpts from two distinct domain suffix groups. The professional profile must independently match the person's name, organization and geography. Founder and owner are distinct roles. Interest searches can look for communities or creators. Individual requests still require a qualifying individual profile. The server uses indexed excerpts through the configured search API for all these paths.

An explicit business query can use a separate company verification path. A canonical company profile must name the same organization, publish the exact corroborating website domain, and match the requested geography. Only explicitly labeled business contacts from the matching official contact page's indexed excerpt can be added to that organization. The owner discovery path does not attach venue or office contacts to people.

## LLM comparison

Standard paid text pricing checked on 27 November 2026. Estimates assume one uncached intent call with 500 input tokens and 150 billed output tokens, including reasoning tokens. They exclude search, retries, and infrastructure.

| Model | Input / output USD per million | Estimated USD per call | Input limit | Role to evaluate |
| --- | ---: | ---: | ---: | --- |
| Gemini 3.1 Flash-Lite | 0.25 / 1.50 | 0.000350 | 1,048,576 | Default for short, schema-constrained intent extraction |
| Gemini 3.8 Flash | 0.75 / 3.75 through 31 Dec 2026 | 0.000938 | 1,048,576 | Configurable fallback for ambiguous intents after validation |
| Gemini 3.1 Pro Preview | 2.00 / 12.00 for prompts up to 200k tokens | 0.002800 | 1,048,576 | Comparison point for difficult multilingual or ambiguous queries |

The three models support structured output. Flash-Lite is the lowest-cost candidate here. Treat lower latency and stronger handling of ambiguity on larger models as hypotheses for this workload. Measure intent-field exact match and p50/p95 latency using the five required queries plus ambiguous, multilingual, and adversarial variations. There are no workload-specific measurements yet. Cache valid intents by normalized query and prompt version. Use deterministic query construction and evidence checks to avoid paying per candidate. A fallback should have its own timeout and quota budget. [Gemini pricing](https://aistudio.google.com/docs/pricing) · [Flash-Lite](https://aistudio.google.com/docs/models/gemini-3.1-flash-lite) · [Flash](https://aistudio.google.com/docs/models/gemini-3.8-flash) · [Pro Preview](https://aistudio.google.com/docs/models/gemini-3.1-pro-preview) · [Structured output](https://aistudio.google.com/docs/structured-output)

## Deployment

1. In the local Git repository, inspect `git diff --cached --name-only` and confirm `git check-ignore .env .venv` lists both paths. Review any staged changes and commit them with your Git identity.
2. Create an empty public GitHub repository. Run `git remote add origin "https://github.com/OWNER/REPO.git"` with your actual URL, then `git push -u origin main`. [GitHub publication instructions](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github)
3. In Render, create a Blueprint from that repository and review the selected instance plan. Set `GEMINI_API_KEY` and `SERPER_API_KEY` in the dashboard. Keep `SEARCH_PROVIDER=serper`. The Blueprint uses port `PORT`, health path `/health`, and a single Uvicorn worker. The `.python-version` file selects the latest Render-supported Python 3.12 patch. [Render FastAPI deployment](https://render.com/docs/deploy-fastapi) · [Render Python selection](https://render.com/docs/python-version)
4. After deployment, verify `/`, `/health`, and `/docs` over HTTPS and send a valid and invalid `POST /prospect-discovery`. Record the actual deployed results and include the public repository, demo, and docs links in the submission.

## Submission verification

On 30 November 2026, all five official queries and an unseen test query returned HTTP 200 in the live provider run. A comprehensive evidence audit strictly eliminated non-individual organizations (Stealth Startup Spy, RowWebs, jalebi.io), fan communities (Cricket Lover / Army), YouTube content channels (syam fact short), and pitches/book titles (Capital Pilot, cee), ensuring high-precision results:
- **Startup founders in London UK**: 6 prospects across LinkedIn (Neil Cocker, Hector Campbell, Adam B., Eric Y., Anna Lee) and Threads (Cher Txj).
- **Digital marketing agency owners in New York USA**: 1 prospect on LinkedIn (Talia Brits), and Sue Bookhout for explicit New York State queries.
- **Restaurant owners in Dubai UAE**: 3 prospects across LinkedIn (CHADY ZOUEIN, Nicolae Nistor) and Threads (Isuru Akalanka).
- **Football lovers in Washington DC in USA**: 0 prospects (safely returns 0, strictly rejecting team organizations, bots, and news tweets).
- **Cricket lovers in Ahmedabad India**: 1 prospect on LinkedIn (Vishal Rughani).
- **AI startup founders in London (Unseen query)**: 3 prospects on LinkedIn (Jake Shirfield, Mijin Cho, AJ S.).

The 128 automated tests pass with warnings treated as errors, including 51 dedicated regression tests in `tests/test_audit_defects_regression.py` covering independent geographic validation (D1), entity-type filtering (D2), temporal role validation (D3), search provider error envelopes (D4), reverse-proxy quota isolation and bounded rate-limit storage (S1), contract count invariants (D8), frontend platform rendering and Threads domain validation (D9), multi-platform URL and contact extraction, bio role qualification, and cross-platform identity consolidation. Headless Chrome checks verified desktop and mobile-emulated responsive layouts, platform filtering, loading states, clipboard exports, and safe DOM rendering. See [REVIEW.md](REVIEW.md) and [FINAL_AUDIT.md](FINAL_AUDIT.md) for full evidence, root-cause analyses, and audit logs.
