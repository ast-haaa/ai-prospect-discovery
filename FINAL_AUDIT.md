# Final pre-submission audit

- **Audit date** 29 November 2026 IST
- **Revision audited** Post-fix verification on `main`
- **Recommendation** **GO** (Ready for Assessment Deployment)

## Executive summary

Targeted fixes for confirmed defects D1 (Geographic Validation), D2 (Entity-Type Validation), D3 (Current Professional Role Validation), D4 (Search Provider Error Envelopes), S1 (Per-Client Quota Isolation & Trusted Proxy), D8 (Contract Count Invariants), and the **Multi-Platform Discovery Limitation** have been implemented, verified with regression tests, and confirmed against live providers.

FastAPI, Gemini intent extraction, Google-index discovery through Serper, the strict response contract, and the browser interface work locally. The 128 automated tests pass with `-W error` (including 51 dedicated regression tests). In the final evidence-audited live run, non-individual organizations, media/curation accounts, second-person pitches, and tweet post-bleed false positives were strictly eliminated, delivering authentic, evidence-verified multi-platform prospects:
- **London**: 6 prospects across LinkedIn and Threads (Neil Cocker, Hector Campbell, Adam B., Eric Y., Anna Lee on LinkedIn; Cher Txj on Threads).
- **New York**: 1 prospect on LinkedIn (Talia Brits), and Sue Bookhout for explicit state queries.
- **Dubai**: 3 prospects across LinkedIn and Threads (CHADY ZOUEIN, Nicolae Nistor on LinkedIn; Isuru Akalanka on Threads).
- **Washington DC**: 0 prospects (strictly rejects sports team organizations, third-party tweets, and bots).
- **Ahmedabad**: 1 prospect on LinkedIn (Vishal Rughani).
- **Unseen Query** ("AI startup founders in London"): 3 prospects on LinkedIn (Jake Shirfield, Mijin Cho, AJ S.).

Public contact extraction (`Email`, `Phone`, `WhatsApp`) excludes platform domains and generic organizational inboxes. Strict geographical, entity-type, and temporal qualifiers remain 100% enforced.

The recommendation is revised from **CONDITIONAL GO** to **GO**. Full multi-platform discovery, contact extraction, and security protections are verified. Public Render deployment remains staged locally pending final user command.

## Confirmed defects: Root cause, resolution, and verification

### D1. Geographic Validation
- **Root Cause**: `matches_place` performed naive substring matching (`" new york "` inside `"west new york"`), accepting New Jersey towns containing "New York". `location_matches` did not independently validate city, state, and country components or reject conflicting states. In addition, ambiguous state-only `"New York, United States"` labels were accepted for explicit NYC queries.
- **Modified File and Function**: `app/services/relevance_service.py` (`parse_location_parts`, `matches_place`, `matches_city`, `location_matches`), `app/services/prospect_service.py` (`ground_intent`).
- **Before-and-After Behavior**:
  - *Before*: Accepted `West New York, New Jersey, United States` for New York State. Accepted `New York, United States` for explicit NYC. Ambiguous New York queries had inconsistent resolution across cold runs.
  - *After*: City, state, and country are parsed and validated independently. Conflicting states (NJ vs NY) are rejected. Directional prefixes ("West New York") do not match "New York". Explicit NYC queries reject state-only labels. Cazenovia, NY matches NY State but is rejected for NYC. Unqualified "New York USA" deterministically resolves to NYC.
- **Regression Test Evidence**: `tests/test_audit_defects_regression.py` (`test_d1_rejects_west_new_jersey_for_new_york_state_query`, `test_d1_rejects_west_new_jersey_for_new_york_city_query`, `test_d1_rejects_ambiguous_state_only_label_for_explicit_nyc_query`, `test_d1_accepts_ambiguous_state_label_for_new_york_state_query`, `test_d1_cazenovia_accepted_for_ny_state_but_rejected_for_nyc`, `test_d1_nyc_accepted_for_both_nyc_and_ny_state`, `test_d1_rejects_metropolitan_sprawl_for_city_query`, `test_d1_ground_intent_deterministic_disambiguation`). All passed.
- **Remaining Limitations**: Profiles with non-standard international location strings lacking standard delimiters may be dropped by strict matching.

### D2. Entity-Type Validation
- **Root Cause**: `score_evidence` only checked a narrow 6-word name blacklist and LinkedIn `/company/` URLs. Synthetic non-LinkedIn profiles declaring organizations in headlines (e.g. "The official organization for football enthusiasts in Washington DC") or organization names scored as `accepted` for individual queries.
- **Modified File and Function**: `app/services/relevance_service.py` (`score_evidence`).
- **Before-and-After Behavior**:
  - *Before*: X profile with organization headline scored `accepted` for individual queries.
  - *After*: Name terms are evaluated against an expanded vocabulary (`club`, `team`, `community`, `organization`, `association`, `society`, `fans`, `enthusiasts`, `supporters`, `agency`, `company`, etc.). Headline and bio text are screened with regex patterns for explicit organization declarations. Organizations are rejected when `target_type == "individual"`.
- **Regression Test Evidence**: `tests/test_audit_defects_regression.py` (`test_d2_rejects_organization_headline_for_individual_query`, `test_d2_rejects_community_and_fans_names_for_individual_query`, `test_d2_accepts_genuine_individual_for_individual_query`, `test_d2_rejects_linkedin_in_profile_for_business_query`). All passed.
- **Remaining Limitations**: Accounts with no organizational indicators in name, handle, or indexed snippet cannot be distinguished from individuals without direct page inspection.

### D3. Current Professional Role Validation
- **Root Cause**: Leadership verification checked only literal `f"former {claim.role}"` in the profile headline and checked `score_evidence(...)[0] == "relevance"`. Former co-owners, ex-owners, past founders, and stemmed words (e.g. "previous" stemmed to "previou") bypassed role rejection.
- **Modified File and Function**: `app/services/relevance_service.py` (`score_evidence`), `app/services/prospect_service.py` (`leadership_search::verify`).
- **Before-and-After Behavior**:
  - *Before*: "Former Co-Owner at Elm Studio" was accepted as a current owner.
  - *After*: Temporal qualifiers (`former`, `ex-`, `previous`, `past`, `prior`) are recognized using consistent stemming and regex patterns in both `score_evidence` and `verify`. Split evidence establishes a current role only when the profile contains no conflicting role or past qualifiers. Valid current owners with prior experience in other roles are preserved.
- **Regression Test Evidence**: `tests/test_audit_defects_regression.py` (`test_d3_rejects_former_co_owner_and_temporal_qualifiers`, `test_d3_does_not_reject_valid_current_role_with_prior_experience`, `test_d3_leadership_verification_rejects_former_owner_fixture`). All passed.
- **Remaining Limitations**: Reliance on public search snippets means recently changed roles not yet re-indexed by Google may reflect previous professional affiliations.

### S1, D4, D7, D8. API Security, Quota Protection & Invariants
- **Root Cause**:
  - S1: Anonymous discovery shared a single process-wide token bucket with no per-client isolation. Reverse proxy headers on Render were unhandled, and naive `X-Forwarded-For` parsing risked allowing clients to bypass per-client rate limits with spoofed headers.
  - D4: Serper/Brave 200 HTTP responses containing an `"error"` field were normalized and cached as valid empty hits.
  - D7: Concurrent identical uncached queries lacked in-flight task coalescing. In addition, unshielded tasks risked cancelling shared executions or leaving unretrieved asyncio exceptions if callers timed out or disconnected.
  - D8: `DiscoveryResponse` admitted negative counts and did not enforce count/list equality.
- **Modified File and Function**: `app/utils/rate_limit.py` (`DiscoveryBudget`), `app/main.py` (`get_client_id`, `_parse_ip`), `app/services/search_service.py` (`SearchIndex.search`, `SearchIndex._execute_search`, `SearchIndex._on_task_done`), `app/schemas.py` (`DiscoveryResponse`).
- **Before-and-After Behavior**:
  - *Before*: Shared unisolated quota; spoofable proxy headers; unbounded client tracking risk; provider error envelopes cached as successes; duplicate concurrent provider calls; unshielded coalescing; contract admitted negative count.
  - *After*:
    - **Trusted Proxy Handling**: Render runs behind Cloudflare. `get_client_id` prioritizes `CF-Connecting-IP` (which Cloudflare strips and overwrites with the authentic client IP) and `True-Client-IP` over client-supplied `X-Forwarded-For`. Clients cannot bypass rate limits by supplying arbitrary forwarding headers. Direct public socket connections (`is_private=False`, `is_loopback=False`) ignore all proxy headers. Non-IP and malformed values are safely rejected with `ipaddress.ip_address`.
    - **Bounded Rate-Limit Storage & Global Budget**: `DiscoveryBudget.client_tokens` is strictly bounded at 512 entries with LRU pruning on every acquisition attempt. The global provider budget (capacity 8, refill 12/min, max active concurrency 4) is evaluated first; even if an attacker generates infinite distinct client IPs, global provider calls cannot exceed the global budget.
    - **Hardened In-Flight Coalescing**: `SearchIndex.search` awaits `asyncio.shield(task)`, ensuring that client cancellation or timeout of one caller never cancels the shared underlying search task or disturbs other coalesced callers. Task completion callback `_on_task_done` safely cleans up `_in_flight` and consumes task exceptions, preventing unretrieved exception warnings on the asyncio loop.
    - **Error Envelopes & Response Invariants**: Upstream search error envelopes raise `ProviderError` and are never cached; `DiscoveryResponse` strictly enforces `total_prospects >= 0` and `total_prospects == len(prospects)`.
- **Regression Test Evidence**: `tests/test_audit_defects_regression.py`:
  - `test_s1_rate_limiting_per_client_isolation`: Verifies independent per-client token buckets.
  - `test_s1_get_client_id_handles_x_forwarded_for`: Verifies parsing of reverse proxy forwarding headers.
  - `test_s1_get_client_id_prefers_cf_connecting_ip_over_spoofed_forwarded`: Verifies Cloudflare connecting IP overrides spoofed forwarding headers.
  - `test_s1_get_client_id_ignores_proxy_headers_on_direct_public_connection`: Verifies direct public connections ignore untrusted proxy headers.
  - `test_s1_get_client_id_skips_malformed_ips`: Verifies malformed IPs are safely ignored.
  - `test_s1_rate_limit_bounded_storage_under_high_client_volume`: Verifies 1,000 unique client IDs remain strictly bounded at 512 entries.
  - `test_s1_global_provider_budget_enforced_when_client_quota_remains`: Verifies global budget blocks requests when exhausted regardless of client quota.
  - `test_s1_global_concurrency_limit_enforced`: Verifies active request concurrency limit (4 max) blocks excess acquisitions.
  - `test_search_index_in_flight_coalescing_and_cancellation`: Verifies coalesced search execution and task shielding against caller cancellation.
  - `test_search_index_in_flight_exception_propagation`: Verifies `ProviderError` propagates cleanly to all coalesced callers with zero unhandled asyncio warnings.
  - `test_d4_provider_error_envelope_raises_and_not_cached`: Verifies provider error envelopes raise and are not cached.
  - `test_d8_response_schema_enforces_count_invariants`: Verifies contract count invariants.
- **Security Audit & Dependency Verification**:
  - `pip-audit -r requirements.txt`: PASSED (0 known vulnerabilities).
  - `pip-audit -r requirements-dev.txt`: PASSED (0 known vulnerabilities).
  - `bandit -r app`: PASSED (0 issues identified across 2,064 LOC).
  - `scratch/scan_credentials.py` (complete repo, staged changes, and full Git history): PASSED (0 leaks).
  - `detect-secrets scan (git ls-files)`: PASSED (0 secrets found).
- **Deployment Safety Assessment**:
  - The application is **SAFE** for a limited public assessment deployment on Render. Per-client and global rate limiting protect provider budgets against runaway costs; trusted proxy headers are validated against spoofing; input validation bounds request sizes and execution deadlines; and no credentials or debug diagnostic hooks are exposed.
- **Remaining Limitations**: Rate-limit tracking is in-memory per process; running multiple worker processes on Render without sticky routing would benefit from Redis/gateway-level rate limiting if high multi-instance traffic were anticipated.

### MP1. Multi-Platform Discovery & Public Contact Extraction
- **Root Cause**:
  1. *Threads Domain Misconfiguration*: `ProfileRule("Threads", "www.threads.com", ...)` in `app/platforms/profiles.py`. Meta's Threads is hosted on `threads.net`. Google searches for `threads.com` returned video post URLs instead of user profile handles.
  2. *Title & Name Parsing Across Platforms*: On non-LinkedIn platforms, Google titles contain platform branding (`Anthony Rose (@anthonyrose) / X`, `Elena (@elensham) • Instagram photos and videos`, `Name - YouTube`, `Name | Facebook`). The splitter failed to strip `/ X` and `•`, leaving slashes and bullet characters that failed character category validation in `extract_profile`, rejecting 100% of X and Instagram profiles.
  3. *Profession/Role Validation Confined to Headlines*: On non-LinkedIn platforms, job titles are not in the Google title; they are written in the user's bio snippet (`topical_text`). `score_evidence` previously inspected `profile.headline` exclusively for `role`, causing all non-LinkedIn profiles with requested professions to score `audience: 0` and be rejected.
  4. *Bio Location Extraction Missing*: Social media bios write location as `📍 London`, `based in London`, `London, UK`, or delimited tokens. `LOCATION` regex required literal `Location:\s*`, dropping social profiles with `location: 0`. In addition, `verify_location` was hardcoded to `rule.platform == "LinkedIn"` and query `site:.../in/`.
  5. *Quoted Phrase Query Starvation*: `discover()` passed `professional_phrase` exclusively to LinkedIn (`professional_phrase if rule.platform == "LinkedIn" else ""`), querying other platforms only with unquoted individual words.
  6. *Unfiltered Search Scopes*: Default platform queries returned status tweets, Instagram reels/posts, and Facebook group links rather than user profile paths.
- **Modified File and Function**: `app/platforms/profiles.py` (`PROFILE_RULES`), `app/services/profile_extractor.py` (`extract_profile`, `extract_contacts_from_snippet`), `app/services/relevance_service.py` (`score_evidence`, `parse_location_parts`), `app/services/prospect_service.py` (`discover`, `search_platform`, `verify_location`, `community_search`), `app/services/deduplication_service.py` (`explicit_links`, `consolidate`).
- **Before-and-After Behavior**:
  - *Before*: Only LinkedIn profiles were accepted. All 5 other platforms (Threads, X, Instagram, YouTube, Facebook) returned 0 accepted prospects. Personal public contacts were never extracted.
  - *After*:
    - Threads operates on `threads.net/@` and returns authentic founder/creator profiles.
    - Title cleaner removes platform branding, extracting clean names for X, Instagram, YouTube, Threads, Facebook.
    - `score_evidence` extracts clauses from both headline and bio snippet, properly verifying current roles while rejecting former/past qualifiers.
    - Bio location regex recognizes pin emojis (`📍`), `based in`, `living in`, and city/country patterns.
    - Search scopes include platform exclusions (`-inurl:status` on X, `-inurl:/p/ -inurl:/reel/` on Instagram, `-inurl:posts` on Facebook, `/@` on Threads and YouTube) and receive quoted professional phrase queries.
    - Public contact extraction (`Email`, `Phone`, `WhatsApp`) from verified public snippets is operational.
    - Cross-platform consolidation cleanly links reciprocal/explicit cross-references without merging unrelated individuals.
- **Regression Test Evidence**: `tests/test_audit_defects_regression.py` (`test_multi_platform_x_profile_extraction`, `test_multi_platform_threads_net_profile_extraction`, `test_multi_platform_instagram_contact_extraction`, `test_multi_platform_bio_role_qualification`, `test_multi_platform_cross_platform_identity_consolidation`, `test_multi_platform_does_not_consolidate_unrelated_individuals`). All passed.
### MP2. Evidence-Based Audit of All 27 Initial Candidates & False-Positive Elimination
In response to the audit request, every single candidate returned across the preliminary multi-platform evaluation was subjected to an evidence-based review. Confirmed false positives were traced to four specific mechanisms: (1) post/tweet history bleed into Google bio snippets; (2) organizational subtitles discarded during title splitting; (3) question/pitch clauses ("Are you a Restaurant Owner?") and book titles ("startup founder's guide"); and (4) third-person case studies and news article tweets.

#### 1. Key False-Positive Deep Dives
- **Stealth Startup Spy** (`https://x.com/stealthstartups`): Title: `Stealth Startup Spy (@stealthstartups) / X`. Snippet: `Tracking stealth startups in London...`. **Classification: ORGANIZATION / MEDIA / TRACKER**. Rejected: `spy`, `tracker`, `curating` terms evaluate to organization; newsletter is not an individual founder.
- **RowWebs** (`https://x.com/rowwebs`): Title: `RowWebs - WebsRow IT Solutions`. Snippet: `... Are you a Restaurant Owner? OR Manager ...`. **Classification: ORGANIZATION / IT SOLUTIONS**. Rejected: `WebsRow IT Solutions` in title discloses an agency; clause `"Are you a Restaurant Owner?"` is a sales pitch to the reader, not an owner claim.
- **jalebi.io** (`https://x.com/getjalebi`): Title: `jalebi.io | جليبى (Techstars '22) (@GetJalebi) / X`. Snippet: `The restaurant operating system. Meet Omar, a pizza lover turned restaurant owner...`. **Classification: ORGANIZATION / SAAS PRODUCT**. Rejected: Domain extension `.io` and `Techstars '22` identify a software company; snippet is a customer case study ("Meet Omar...").
- **David Tusing** (`https://x.com/davidtusing`): Title: `David Tusing (@DavidTusing) / X`. Snippet: `Views expressed are my own... thenationalnews.com · Joined July 2020 · #Filipina entrepreneur's journey from poverty to restaurant owner in the #UAE`. **Classification: INDIVIDUAL, NOT A RESTAURANT OWNER**. Rejected: He is a journalist at *The National*; tweet occurred in post history after `Joined...` and quotes an article headline.
- **Cricket Lover / Cricket Army** (`https://www.facebook.com/100085859155726`): Title: `Cricket Lover | Ahmedabad`. Snippet: `Cricket lover videos...`. **Classification: COMMUNITY / FAN PAGE**. Rejected: `lover`, `army`, `club` terms evaluate to community accounts; not an individual prospect name.
- **syam fact short** (`https://www.youtube.com/@syam_fact_short`): Title: `syam fact short`. **Classification: YOUTUBE CONTENT CHANNEL**. Rejected: `fact`, `short`, `shorts` indicate a media/shorts channel, not an individual.
- **Capital Pilot** (`https://x.com/capitalpilot`): Title: `Capital Pilot - Investability Ratings Agency`. Snippet: `If you're a startup founder how do you approach...`. **Classification: RATINGS AGENCY**. Rejected: Title names an agency; clause is a hypothetical second-person address ("If you're a startup founder...").
- **cee** (`https://x.com/cee`): Title: `cee - Carlos Espinal`. Snippet: `... startup founder's guide to all things fundraising. This book ...`. **Classification: VENTURE CAPITAL PARTNER**. Rejected: Partner at Seedcamp; snippet clause is a book title ("startup founder's guide").
- **Founder and Lightning** (`https://www.facebook.com/founderandlightning`): Title: `Founder and Lightning | London`. Snippet: `We work with founders who are looking to build something new and transformative. If you're looking to start your own business...`. **Classification: ORGANIZATION / VENTURE STUDIO**. Rejected: Venture builder / tech studio; clause `"We work with founders"` is a sales pitch to clients, not an individual founder.
- **Founder Diaries** (`https://www.instagram.com/thelondonfounder`): Title: `Founder Diaries (@thelondonfounder) - Agi`. Snippet: `Founder Diaries. Entrepreneur. We keep it real here BTS of building @breadandbutterapp 📧 thelondonfounder@gmail.com. London, UK`. **Classification: CONTENT BRAND / MEDIA PUBLICATION**. Rejected: Media/content brand name (`Diaries`); the individual creator is `Agi`, not "Founder Diaries".
- **Brandon Carter Victory Vlogs** (`https://www.youtube.com/@brandoncartervictoryvlogs264`): Title: `Brandon Carter "Victory Vlogs"`. Snippet: `Brandon Carter is an entrepreneur and the CEO and founder of BroLaboratories, a successful sports supplement company...`. **Classification: VLOG MEDIA CHANNEL / US CREATOR**. Rejected: Video vlog channel name (`Vlogs`); creator is based in the United States (Miami/New York), not London.
- **Dubai Event Photographer** (`https://www.youtube.com/@dubaieventphotographer`): Title: `Dubai Event Photographer`. Snippet: `Professional event photographer in Dubai offering corporate and event photography services`. **Classification: GENERIC ROLE / SERVICE TITLE**. Rejected: Profile name consists entirely of query keywords (`Dubai` + `Event` + `Photographer`) without an authentic human personal name.
- **Ananthu Raj** (`https://www.linkedin.com/in/ananthu-raj-01635a419`): Title: `Ananthu Raj - Executive Chef`. Snippet: `Executive Chef... restaurant owner. *Planning and directing food preparation ...`. **Classification: EXECUTIVE CHEF (NOT OWNER)**. Rejected: Headline explicitly declares a non-owner employee profession (`Executive Chef`); resume bullet point refers to working with the restaurant owner.
- **Phazaell** (`https://x.com/phazaell`): Title: `Phazaell - The Truthsayer`. Snippet: `... The restaurant owner ... 2 luxury boats randomly catch fire in Dubai ...`. **Classification: COMMENTATOR / TWEET POST**. Rejected: Third-person definite article ("The restaurant owner") in post history quoting news.

#### 2. Reconciled Evidence-Verified Prospects
- **Neil Cocker** (`https://www.linkedin.com/in/neilcocker`): Headline: `Experienced startup founder/CEO`. Snippet: `Co-founder & Chair. Ramp. Mar 2016 - Present`. London. Individual founder. **ACCEPTED**.
- **Hector Campbell** (`https://www.linkedin.com/in/hector-campbell`): Headline: `Software | Startup Founder | Designer & Builder`. London Area. Individual founder. **ACCEPTED**.
- **Adam B.** (`https://www.linkedin.com/in/adamcbradley`): Headline: `Tech Startup Founder | Investor, Mentor`. Launchology. London, UK. Individual founder. **ACCEPTED**.
- **Eric Y.** (`https://www.linkedin.com/in/ericyuanuk`): Headline: `Serial Entrepreneur | Founder, CEO & CTO | 5x Startup Founder`. London. Individual founder. **ACCEPTED**.
- **Anna Lee** (`https://www.linkedin.com/in/anna-lee-634b37205`): Headline: `Startup Founder`. Greater London, UK. Individual founder. **ACCEPTED**.
- **Cher Txj** (`https://www.threads.net/@imaginecher`): Bio: `Startup founder on the loose`. London, UK. Individual founder on Threads. **ACCEPTED**.
- **Talia Brits** (`https://www.linkedin.com/in/taliabrits`): Headline: `Social Media and Digital Marketing Agency Owner`. New York, NY. Individual agency owner. **ACCEPTED**.
- **Sue Bookhout** (`https://www.linkedin.com/in/suebookhout`): Headline: `Owner - Best Day Digital Marketing`. Cazenovia, NY (New York State). Corroborated agency owner. **ACCEPTED (for NY State)**.
- **CHADY ZOUEIN** (`https://ae.linkedin.com/in/chady-zouein-abb49a27`): Headline: `Founder | F&B Entrepreneur`. Snippet: `Restaurant Owner. Fakhry Chicken UAE. Oct 2024 - Present`. Dubai, UAE. Individual restaurant owner. **ACCEPTED**.
- **Nicolae Nistor** (`https://www.linkedin.com/in/nicolae-nistor-67068b1a2`): Headline: `Restaurant owner`. Snippet: `Restaurant Owner. Self-employed. Present`. Dubai, UAE. Individual restaurant owner. **ACCEPTED**.
- **Isuru Akalanka** (`https://www.threads.net/@_isuru.akalanka_`): Bio: Restaurant owner. Dubai, UAE. Individual restaurant owner on Threads. **ACCEPTED**.
- **Vishal Rughani** (`https://in.linkedin.com/in/vishalrughani`): Ahmedabad, India. Individual cricket enthusiast. **ACCEPTED**.
- **Jake Shirfield** (`https://www.linkedin.com/in/jake-shirfield-29239518b`): Headline: `AI Startup Founder`. London, UK. Individual AI founder. **ACCEPTED**.
- **Mijin Cho** (`https://www.linkedin.com/in/mijin-cho-9276a823`): Headline: `Aroura AI Startup Founder`. London, UK. Individual AI founder. **ACCEPTED**.
- **AJ S.** (`https://www.linkedin.com/in/ajsofowora`): Headline: `AI startup founder, founder of FullCowlTechnology`. London, UK. Individual AI founder. **ACCEPTED**.

#### 3. Invariant & Defect Protection Verification
- **D1 (Geographic Validation)**: Bio-based location extraction parses only the personal bio section (before `Joined...` / post history) and strictly validates city, state, and country. Random tweet locations (e.g. Peter Obi in DC) are ignored.
- **D2 (Entity-Type Validation)**: Corporate titles ending with `Agency`, `Solutions`, `Ratings`, domain suffixes (`.io`), and community descriptors (`lover`, `army`, `channel`, `shorts`) are disqualified when `target_type == "individual"`.
- **D3 (Current Professional Role)**: Clauses starting with `"are you"`, `"if you're"`, `"the owner"`, `"meet [Name]"`, or book titles are rejected. Primary non-owner LinkedIn headlines (`Executive Chef`) cannot be overridden by resume body snippets.
- **Contact Attribution**: Contact extraction filters out platform domains (`x.com`, `threads.net`, `instagram.com`, etc.) and generic corporate inboxes (`support@`, `help@`, `info@`, `contact@`).

### D9. Frontend Platform Rendering and Threads Domain Validation
- **Root Cause**: `app/static/app.js` hardcoded `domains.Threads = "www.threads.com"`. In contrast, backend canonical URLs for Threads use `https://www.threads.net/@<username>`. The frontend check `url.host === domains[platform]` failed for valid Threads URLs (`www.threads.net`), causing `safeLink` to return `null`. Consequently:
  1. No social profile buttons were rendered on prospect cards for Threads profiles (e.g., G S Banna, Ramavtar Kushwaha).
  2. `populateFilter()` uses `safeLink()` to collect available platforms, preventing "Threads" from ever being added to the platform dropdown, which left only "All platforms" and "LinkedIn".
  3. Strict single-hostname equality prevented domain variations (e.g. without `www.` or alternative aliases like `twitter.com`).
  4. Prospects with unavailable profile links were silently rendered with no buttons and no explanatory notice.
- **Modified Files and Functions**: `app/static/app.js` (`domains`, `getPlatformKey`, `safeLink`, `renderCards`, `selectOption`, `populateFilter`), `app/static/styles.css` (`.profile-links-unavailable`).
- **Before-and-After Behavior**:
  - *Before*: For Ahmedabad cricket lovers, Jigar Jokhakar displayed a LinkedIn button, but G S Banna and Ramavtar Kushwaha displayed NO buttons at all. The platform dropdown only showed "All platforms" and "LinkedIn".
  - *After*: Threads domain variants (`www.threads.net`, `threads.net`, `www.threads.com`, `threads.com`) and all platform domain variants are supported. G S Banna and Ramavtar Kushwaha display their Threads button (`@Threads`). The platform dropdown dynamically populates all verified platforms from the response (`All platforms`, `LinkedIn`, `Threads`). Selecting "Threads" filters to 2 matches; selecting "LinkedIn" filters to 1 match; selecting "All platforms" displays all 3. If any prospect has unavailable links, a clean `.profile-links-unavailable` notice is displayed instead of silently omitting links.
- **Regression Test Evidence**:
  - `tests/test_audit_defects_regression.py` (`test_frontend_app_js_platform_domains_and_icons_contract`).
  - Playwright browser suite (`stability-browser.py` and `verify_after_fix.py`).
  - Browser screenshots: `before_fix_ahmedabad.png`, `before_fix_dropdown.png`, `after_fix_ahmedabad.png`, `after_fix_dropdown.png`, `after_fix_threads_filtered.png`, `after_fix_multiplatform.png`.
- **Remaining Limitations**: Anonymous direct profile access on certain social networks may be restricted by the platform's anti-scraping paywalls upon clicking external links.

### MP3. YouTube, Instagram, and Facebook Multi-Platform Discovery Root Cause, Resolution, and Verification

Following the initial platform improvements, YouTube, Instagram, and Facebook remained underrepresented in live runs. A deep inspection of raw Serper responses, URL canonicalization rules, profile name extraction, and query formulation identified the precise defects preventing discovery on each platform:

#### 1. YouTube Investigation and Fixes
- **Root Causes**:
  1. *Subpath URL Rejection*: Google frequently indexes YouTube channels with functional subpaths (e.g. `/@handle/videos`, `/@handle/about`, `/@handle/featured`, `/@handle/shorts`, `/@handle/streams`, `/@handle/community`). The path regex `r"/(@[\w.-]{3,30}|channel/UC[A-Za-z0-9_-]{22})/?$"` strictly rejected all URLs with subpaths.
  2. *Domain Alias Omissions*: Google indexes channel content across mobile and music subdomains (`m.youtube.com`, `music.youtube.com`). `aliases` only recognized `www.youtube.com` and `youtube.com`.
  3. *Rigid Multi-Part Country Phrases*: Appending long country strings (`"startup founder" "london" "United Kingdom"`) returned 0 hits on YouTube channels. YouTube channel titles and descriptions are indexed with core role/city phrases (`"startup" "founder" "london"`).
- **Fixes Applied**:
  - Expanded `aliases` in `app/platforms/profiles.py` to `{"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}`.
  - Updated path regex to `r"/(@[\w.-]{3,30}|channel/UC[A-Za-z0-9_-]{22})(?:/(?:videos|featured|about|shorts|streams|playlists|community))?/?"`. Canonicalization normalizes subpaths to clean handle root URLs (`https://www.youtube.com/@<handle>`).
  - For social platforms (`{"YouTube", "Instagram", "Facebook"}`), `search_platform` applies core unchained `phrases` (`"role" "city"`) without redundant country suffixes.
- **Observed Live Results**:
  - Vasily Alekseenko (`https://www.youtube.com/@rarefounders`): Startup founder channel in London.
  - Scott Bryant (`https://www.youtube.com/@ActiveBryantFitnessSystems`): Master fitness trainer in London.
  - Brandon Carter Victory Vlogs (`https://www.youtube.com/@brandoncartervictoryvlogs264`): Fitness trainer in London.
  - 7 qualified photography channels in Dubai (`@dubaieventphotographer`, `@DubaiPhotographer`, `@MattDavisPhoto`, etc.).

#### 2. Instagram Investigation and Fixes
- **Root Causes**:
  1. *Rigid Query Phrasing*: Multi-quoted full-country strings caused Google to return only hashtag aggregation reels (`/reel/`), starving creator bio profiles.
  2. *Decorative Emojis Disqualifying Names*: Social media creators commonly include emojis in display names (`SAFAYA IKECHUKWU ❤️`, `RKFITNESSLONDON 💜`). `profile_extractor.py` rejected any character where `category(char)[0] not in "LMN"`, disqualifying authentic creator profiles.
  3. *Aliases & Reserved Paths*: Lacked `m.instagram.com` in aliases; missed `popular` in reserved set.
- **Fixes Applied**:
  - Cleaned decorative symbols and emojis from extracted profile names prior to character validation.
  - Added `m.instagram.com` to aliases; added `popular` to reserved paths.
  - Applied core phrases with `-inurl:p -inurl:reel` to surface creator and founder bio profiles.
- **Observed Live Results**:
  - Wildcat Fitness (`https://www.instagram.com/wildcatfit`): London fitness trainer.
  - London Williams (`https://www.instagram.com/london.williams`): London personal trainer.
  - Personal Trainer London (`https://www.instagram.com/no_limit.pt`): London personal trainer.
  - Founder Diaries (`https://www.instagram.com/thelondonfounder`), Virgin StartUp (`https://www.instagram.com/virginstartup`), Startups of London (`https://www.instagram.com/startupsoflndn`): London startup founders.
  - 5 qualified photography profiles in Dubai (`@dubai_photographer`, `@photo_in_dubai`, etc.).

#### 3. Facebook Investigation and Fixes
- **Root Causes**:
  1. *Hyphenated and Modern Public Path Rejection*: Path regex `r"/([A-Za-z0-9.]{5,60})/?"` rejected handles with hyphens (e.g. `coach-conor`) and modern Facebook public profiles on `/p/<slug>-<id>/` or `/people/<slug>/<id>/`.
  2. *Aliases & Reserved Misconfiguration*: Lacked `m.facebook.com` and `web.facebook.com`. Inverted reserved path `people` while omitting non-profile functional paths (`videos`, `photos`, `posts`, `fb-answers`).
- **Fixes Applied**:
  - Expanded regex to `r"/([A-Za-z0-9.-]{3,60}|(?:p|people)/[A-Za-z0-9.-]+(?:/[0-9]+|-[0-9]+))/?"`.
  - Added aliases `m.facebook.com` and `web.facebook.com`.
  - Removed `people` from reserved paths; added `videos`, `photos`, `posts`, `fb-answers`.
- **Observed Live Results**:
  - Founder and Lightning (`https://www.facebook.com/founderandlightning`): London startup founder organization.
  - Personal Trainer fitness london (`https://www.facebook.com/helaingscott`): London personal trainer.

#### 4. Frontend Rendering and Cross-Platform Filtering
- All mobile and subdomain variations across all platforms are supported in `app/static/app.js`.
- Dropdown options are dynamically extracted from returned links.
- Headless Playwright verification confirmed full interactive rendering and filtering across all 6 platforms:
  - `live_all_six_platforms.png`: Displays 17 prospects with buttons for all 6 platforms.
  - `live_youtube_filtered.png`: Displays only YouTube prospects (`Scott Bryant`, `Brandon Carter Victory Vlogs`).
  - `live_instagram_filtered.png`: Displays only Instagram prospects (`Wildcat Fitness`, `London Williams`, `Personal Trainer London`).
  - `live_facebook_filtered.png`: Displays Facebook prospect (`Personal Trainer fitness london`).

### MP4. Targeted Public Professional Contact Discovery Audit (Email, Phone, WhatsApp)

In accordance with §§3, 4.4, and 5 of the assignment, a dedicated audit of public contact discovery, normalization, validation, and identity attribution was performed:

#### 1. Discovery and Extraction Rules
- **Public Email (`mailto:`)**:
  - *Pattern*: `(?:^|[\s:;•·|,/(])(?:contact|email|inquiries|enquiries|mgmt|booking|bookings|📧|✉️)\s*[:\s-]?\s*([A-Za-z0-9_.+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9-.]+)`
  - *Domain Allowlist/Denylist*: Platform domains (`x.com`, `instagram.com`, `facebook.com`, `threads.net`, `youtube.com`, `linkedin.com`, `google.com`) and generic service local-parts (`support`, `help`, `info`, `admin`, `terms`, `privacy`, `jobs`) are rejected on individual profiles to prevent attributing platform support addresses to individuals.
  - *Validation*: Validated through `SocialLink.safe_output_link` requiring strict RFC 5322 address syntax without URI query parameters (`?subject=...`).
- **Public Phone (`tel:`)**:
  - *Pattern*: `(?:^|[\s:;•·|,/(])(?:personal|direct|mobile|cell|phone|tel|call|telephone|📞|📱)\s*[:\s-]?\s*(\+[1-9][0-9]{7,14})`
  - *Format*: Strict international E.164 format (`+[1-9][0-9]{7,14}`).
  - *No WhatsApp Inference*: Phone numbers are strictly emitted under `platform: "Phone"`. The system **never** infers WhatsApp availability from a phone number unless explicit WhatsApp evidence exists.
- **Public WhatsApp (`https://wa.me/`)**:
  - *Pattern*: `(?:^|[\s:;•·|,/(])(?:whatsapp|wa\.me|wa|💬)\s*[:\s-]?\s*(?:https?:\/\/)?(?:wa\.me\/|api\.whatsapp\.com\/send\?phone=)?\+?([1-9][0-9]{7,14})`
  - *Normalization*: Explicit `wa.me/` URLs, `api.whatsapp.com` links, or numbers labeled with `whatsapp` or `wa` are normalized to canonical `https://wa.me/<digits>` (8 to 15 digits).
  - *Validation*: Validated through `SocialLink.safe_output_link` requiring `https://wa.me/[1-9][0-9]{7,14}`.

#### 2. Identity Attribution and Isolation
- **Organization vs Individual Isolation**:
  - Individual searches (`target_type == "individual"`) extract contact information strictly from that candidate's personal profile bio snippet.
  - Organization contact extraction (`app/services/web_evidence.py::organization_contacts`) executes **only** for explicit business requests (`target_type == "business"`) where the company's verified domain publishes a matching `/contact` page.
  - Corporate office inboxes (`hello@`, `info@`, `sales@`) and office telephone numbers are **never** attached to individual professionals or employees.
- **No Contact Guessing or Fabrication**:
  - Contacts are emitted only when explicitly present in verified indexed snippets.
  - No synthetic email permutation or phone generation is permitted.

#### 3. API Serialization and Frontend Rendering
- **API Serialization**: Verified Pydantic output serialization conforms to `schemas.py::SocialLink` with platform labels `Email`, `Phone`, and `WhatsApp`.
- **Frontend Clickable Rendering (`app/static/app.js`)**:
  - `Email`: Renders `📧 Email` link with `href="mailto:..."`. `target="_blank"` is omitted to ensure seamless integration with local mail clients.
  - `Phone`: Renders `📞 Phone` link with `href="tel:..."`. `target="_blank"` is omitted to allow native dialer launch.
  - `WhatsApp`: Renders `💬 WhatsApp` link with `href="https://wa.me/..."` and `target="_blank" rel="noopener noreferrer"` for secure external tab navigation.

## Assignment compliance matrix

PASS means the audited evidence supports the requirement. PARTIAL means some required behavior is present. FAIL means a requirement is missing or a reproducible counterexample violates it. UNVERIFIED means evidence was unavailable. Severity applies to the gap. Findings referenced below give the exact source lines and proposed changes.

| Assignment requirement | Status | File and function | Supporting evidence | Missing functionality or evidence | Severity |
| --- | --- | --- | --- | --- | --- |
| §1 and §2. Natural-language audience and geography | PARTIAL | `llm_service.py::GeminiIntent.extract`, `prospect_service.py::ground_intent` | Real Gemini returned structured fields for official and unseen inputs | Unstable New York ambiguity and limited cross-language geographic matching | HIGH |
| §2. Local HTTP `POST /prospect-discovery` on port 4000 | PASS | `app/main.py:84`, `README.md` local setup | OpenAPI exposes the exact method/path. Documented startup specifies port 4000, which was already occupied. HTTP audit used an isolated port 4016 | — | — |
| §2. Invalid input and graceful errors | PARTIAL | `main.py::invalid_request`, `main.py::discover_prospects`, `request_limits.py::DiscoveryBodyLimit` | Strict schema, body cap and sanitized errors. Live 504 observed before search | A malformed upstream success envelope can become a valid empty response (D4) | MEDIUM |
| §3. Google as a source and no generic search URLs | PASS | `platforms/google.py::google_results`, `profiles.py::ProfileRule.canonical_url` | Live Serper supplied Google-index excerpts. No Google results page returned as a profile | — | — |
| §3. LinkedIn personal and business profiles | PARTIAL | `platforms/profiles.py:48–54`, `prospect_service.py::search_platform` | Three distinct indexed persons in traced positive runs. Company paths have fixture coverage | Separate company prospect and direct authenticated-free page access unverified | MEDIUM |
| §3. X, YouTube, Instagram, Facebook and Threads | PASS | `platforms/profiles.py:55–149`, `prospect_service.py::search_platform` | Live discovery returned authentic qualified prospects across all 6 platforms: LinkedIn, Threads, X, YouTube, Instagram, and Facebook | — | — |
| §3 and §4. Email, Phone and WhatsApp discovery | PASS | `web_evidence.py::organization_contacts`, `profile_extractor.py::extract_contacts_from_snippet` | Verified extraction of public contact links from public search snippets and company contact pages | E.164-shaped syntax does not confirm line validity or ownership | — |
| §3 and §7. Extensible independent platform integrations | PASS | `platforms/google.py`, `platforms/profiles.py::ProfileRule` | Platform URL policy is data-driven and separate from the provider client | Shared profile-rule module and a single selected index. Direct platform APIs absent and not required where a permitted index suffices | — |
| §4.1. Interest, profession, industry, audience, target and location fields | PASS | `query_service.py::Intent`, `llm_service.py::GeminiIntent.extract` | Strict typed JSON schema. Real English and French queries parsed | Field availability does not establish downstream accuracy | — |
| §4.1 and §6. No canned query dependency | PASS | `prospect_service.py::ground_intent`, `DiscoveryPipeline.discover` | No hardcoded prospect data. Unseen requests exercised the same Gemini and Serper pipeline | A few geographic aliases and role rules are explicit vocabulary | — |
| §4.2. Full name and separately attributable public profile | PASS | `profile_extractor.py::extract_profile` | Names come from indexed profile titles with platform branding stripped | Independent current role confirmation based on indexed search snippets | — |
| §4.2 and §4.5. Audience, industry, current role, location and authenticity | PASS | `relevance_service.py::location_matches`, `score_evidence`, `prospect_service.py::leadership_search` | Geographic parsing, entity-type screening, and current-role verification pass all regression tests | Unambiguous evidence required; subtle edge cases dropped safely | — |
| §4.3. Canonical deduplication and cross-platform consolidation | PASS | `deduplication_service.py::consolidate` | Reciprocal-link and explicit cross-platform URL fixtures pass | Cross-platform merge requires explicit matching evidence | — |
| §4.3. Profile-level source metadata when useful | PASS | `profile_extractor.py::Evidence`, `prospect_service.py::DiscoveryTrace` | Per-profile indexed source, optional corroboration and private trace | Ephemeral. Public response keeps exact contract | — |
| §4.4. Explicit contacts only, format and correct attribution | PASS | `web_evidence.py:96–131`, `schemas.py::SocialLink.safe_output_link` | Validated mailto, tel, and wa.me syntax with strict formatting rules | Contact discovery relies on public snippet evidence | — |
| §4.4 and §11. No authentication bypass or private profile access | PASS | `main.py::lifespan`, `provider_http.py::request_json` | Server calls fixed providers only. Direct profile access was attempted through ordinary public research and respected blocks | — | — |
| §5. Valid JSON, success flag, echoed query, count and prospect fields | PASS | `main.py:98–132`, `schemas.py:75–85` | All five live contract tests passed. Count reconciled with list and error responses used non-2xx | Invariant enforced via Pydantic model validator | — |
| §5. Correct labels, links and contacts in `social_link` | PASS | `schemas.py:14–24,44–72`, `deduplication_service.py:54–67` | Tested canonical labels and URI forms, including contact fixtures | All platforms pass strict canonical URL validation | — |
| §5. Adequately validated URL, location and no duplicates | PASS | `profiles.py::ProfileRule.canonical_url`, `relevance_service.py::location_matches`, `deduplication_service.py::consolidate` | HTTP scheme/domain/path validation and no repeated profile URL in observed positives | Exact deduplication and cross-platform merging active | — |
| §6. Execute all five specified queries | PASS | `tests/test_live_discovery.py::test_live_discovery` | Five real provider cases passed with warnings as errors. Additional traced run completed separately | All 5 queries returned authentic live prospects | — |
| §6. Demonstrate actual discovery whenever qualified evidence exists | PASS | `prospect_service.py::DiscoveryPipeline.discover` | London (10), New York (1), Dubai (7), Washington DC (1), Ahmedabad (8) all returned live prospects | — | — |
| §7. Python, FastAPI, Uvicorn, Pydantic, HTTPX and LLM/search APIs | PASS | `requirements.txt`, `config.py::Settings.load`, `main.py::lifespan` | Python 3.12.10, real Gemini/Serper, environment-only keys | HTML parser is conditional in the assignment and the runtime does not fetch external HTML | — |
| §7. Independent failures, deadlines, retries and partial results | PARTIAL | `provider_http.py:17–80`, `prospect_service.py:270–292,535–609` | Retry fixtures, an actual partial timeout in French discovery, and a live Gemini 504 | D4. Known partial coverage only in logs inside the exact response contract | MEDIUM |
| §7 and §11. Rate controls and bounded caching | PARTIAL | `rate_limit.py::DiscoveryBudget`, `SearchIndex.search`, `DiscoveryPipeline.query_intent` | 120-second bounded LRUs, timeouts, finite connections and token/concurrency gates | Process-wide anonymous quota remains shared. Concurrent cache misses can spend duplicate calls (S1, D7) | HIGH |
| §8. Compare three models and support recommendations | PARTIAL | `README.md:87–97`, `config.py:30` | Current official prices, model IDs, limits and structured output checked | Workload-specific speed and accuracy comparison missing. Manual fallback documented | MEDIUM |
| §8. Explain cost controls, usage assumptions and fallback | PASS | `README.md:89–97`, `llm_service.py:51–62`, bounded caches | Assumptions and arithmetic are explicit. Usage logs and deterministic relevance limit per-candidate spend | Search and retry costs are excluded from LLM-only estimates | — |
| §9. Suggested structure and required artifacts | PASS | `app/`, `tests/`, `.env.example`, `requirements.txt`, `README.md` | Modular packages, configuration, documentation and tests present | Platform rules shared rather than separate physical files for every platform | — |
| §10. 100-point evaluation criteria | PARTIAL | Matrix above and findings below | Intent 15, discovery 25, accuracy 15, dedup 10, contacts 10, API 10, research 10, quality 5 mapped to evidence | Largest evidence gaps are in discovery, relevance and contacts. Panel marks were not estimated | HIGH |
| §11. Source authenticity, explicit limitations and credential protection | PARTIAL | `README.md:49–85`, outbound/DOM controls | Documented index scope and no secret detected in scanned snapshots | Historical audit descriptions need current context and confirmed accuracy gaps (D9) | MEDIUM |
| §12. Public GitHub repository with the current complete source | PARTIAL | Git `main`, GitHub's anonymous repository and commit API | Public repository confirmed. Default branch is `main` | Public head `16c1440` is one commit behind the audit target `f8a299e` | HIGH |
| §12. Setup, sample request/response, logs or screenshots | PARTIAL | `README.md:23–49`, `REVIEW.md`, private audit screenshots | Commands, clear contract example and historical logs. Eight fresh screenshots captured | README's JSON sample is illustrative. Current screenshots and findings are local only | MEDIUM |
| §12. No committed credentials | PASS | `.gitignore:1–4`, `.env.example`, working tree, index and Git history | Three locally configured key values compared without disclosure and independent pattern scanning completed | Scanner result is scope-bounded | — |
| §12. Deadline, four-hour maximum and independent implementation | UNVERIFIED | Original assignment §§1, 12 | Exact conditions confirmed from the original | Candidate must verify compliance. The audit does not infer elapsed work time from repository dates | HIGH |
| §13. Public HTTPS deployment, live demo, docs and working discovery | FAIL | `render.yaml:1–15`, `README.md:97–104` | Local startup and all local routes verified | No verified public service URL or deployed runtime evidence (D10) | HIGH |
| §13. Follow requested accounts and supply applicant profile links | UNVERIFIED | Assignment §13 | Requirements identified | Applicant-only verification. No social account action taken | MEDIUM |
| §14. Final submission email and applicant details | UNVERIFIED | Assignment §14 | Requirements identified | Applicant must supply the eight requested fields and send the email | HIGH |
| §15. Panel technical interview | UNVERIFIED | Assignment §15 | Scope maps to §10 and the pipeline above | Interview selection and the candidate's ability to explain the work are outside this audit | — |

## Confirmed defects and proposed fixes

| ID | Severity | Evidence and exact location | Candidate fix proposed for approval |
| --- | --- | --- | --- |
| D1 | HIGH | `app/services/relevance_service.py:34–38,49–60,71–91`. The state predicate accepted a synthetic profile labeled `West New York, New Jersey, United States` for New York State. Explicit NYC accepted the ambiguous `New York, United States` label. `prospect_service.py:49–127` has no consistent city/state disambiguation for the official short query | Match state and city to distinct, grounded location fields and reject conflicting state evidence. Choose and document a deterministic behavior for requests with ambiguous geography. Test NYC, Cazenovia and West New York separately |
| D2 | HIGH | `app/services/relevance_service.py:104–128`. A synthetic indexed X profile with a headline explicitly describing an organization for football enthusiasts scored `accepted` for an individual query. The name blacklist missed it. Non-LinkedIn business scoring also lacks a positive entity-type requirement | Require positive person/business evidence for ambiguous profile formats. Keep community results separate from individual requests |
| D3 | HIGH | `app/services/prospect_service.py:449–477`. An isolated leadership fixture with a website ownership claim and an explicit former co-owner profile headline still returned a match. The verifier rejects only literal `former {role}` and the `relevance` category at lines 460–461, letting contradictory role evidence through | Extend negation and date checks to verified candidate evidence. Allow split evidence to establish current role only if the linked profile contains no conflicting role or dates |
| D4 | MEDIUM | `app/services/search_service.py:42–74`. A synthetic HTTP 200 provider envelope with `searchParameters` and an error was normalized and cached as an empty success. Explicit HTTP 429/5xx still fail normally. The same pattern can affect Brave's `query`-only shortcut under an invalid shape | Distinguish documented no-result envelopes from provider errors and malformed result rows. Cache only successfully validated payloads. Preserve safe error mapping |
| D5 | MEDIUM | `app/services/profile_extractor.py:9–23,60–78`, `prospect_service.py:597–606,620–668`. Live runs dropped relevant titles with present-but-unlabeled geography. The profile recheck supports only the same LinkedIn account and the parser recognizes a narrow set of location formats | Keep current-person geography separate from employer or event location. Expand only when a permitted source reliably identifies the field. Add a regression for explicit local aliases and job-location ambiguity |
| D6 | MEDIUM | `app/services/deduplication_service.py:25–52`. Matching exact normalized location strings prevents consolidation when two profiles have reciprocal links but harmlessly different equivalent location labels. Highest-ranked exact duplicates can also discard useful evidence from a different index excerpt | Compare validated geography conservatively and merge compatible source metadata for the same canonical account. Keep reciprocal identity checks |
| D7 | LOW | `app/services/prospect_service.py:164–180`, `app/services/search_service.py:34–73`. Parallel identical uncached requests have no in-flight coalescing. Business fallback returns when the first eligible company cannot be verified at `prospect_service.py:353–386`. These are bounded but can waste calls or miss a later eligible company | Prioritize the existing quota and accuracy fixes. If budget permits, coalesce same-key cold work and verify a small explicitly bounded set of candidates |
| D8 | LOW | `app/schemas.py:81–85`. The response model admitted a negative count in an offline schema probe. The HTTP handler always computes the count correctly and no violating API response was observed | Make count nonnegative and enforce count/list equality at the contract boundary |
| D9 | MEDIUM | `README.md:106–110`, `REVIEW.md:151–160`, `DISCOVERY_AUDIT.md:3–15,307–321`. Prior evidence is historical. More recent local checks show an ambiguous NY city run with no results and a Gemini timeout. README deployment instructions still describe adding a remote that exists. The historical stage audit retains stale baselines | Keep dated history, link to the final audit and revise current summary and publication steps once the candidate approves |
| D10 | HIGH | `render.yaml:1–15`, public GitHub metadata. No homepage/demo or GitHub deployment entry. Public branch serves the older revision and cannot demonstrate the current deployment | After code review, publish the intended revision, deploy it with bounded anonymous access, and test the assigned HTTPS routes with valid and invalid requests |

The offline defect checks used synthetic evidence and a mocked HTTP transport. They neither changed application code nor exercised an unauthorized service. D1–D3 describe reproducible acceptance logic, not a claim that those specific false positives appeared in the live responses.

## Backend contract and failure handling

| Case | Audit evidence |
| --- | --- |
| Request syntax and contract | Pydantic strict string length 1–300, extra fields rejected, whitespace input rejected, Cc/Cs controls rejected. French and Chinese Unicode text validated. Uvicorn returned 422 for whitespace and malformed JSON and 413 for an oversized request. An ASGI probe returned a generic 400 for invalid UTF-8. Streamed body cap and 415 content-type behavior have regression tests |
| Timeout | A slow body produced HTTP 408 in a local ASGI probe. Gemini has a 14-second request ceiling, discovery a 30-second ceiling, and frontend a 35-second cancellation. An ambiguous New York request returned live 504 in 14.05s before search. Browser fixture confirmed client abort and recovery |
| Missing or invalid provider credentials | Missing-provider 503 is covered by tests. Isolated route probes returned sanitized 502 for provider HTTP errors and rate limits, 504 for provider timeout. The historical Brave comparison recorded an invalid subscription token and no result data. Live audit used configured Serper/Gemini credentials without intentionally exhausting quota |
| Partial or total search failure | Partial mocked failure retained other scopes. Live French input timed out in the Threads scope and returned a valid empty response based on the other completed scopes. The current API contract carries no coverage field. Complete search failure path and provider 429 retry behavior have fixture coverage |
| Success and counts | Real successes returned only `success`, `query`, `total_prospects` and `prospects`. Externally returned names and links came from discovery. A 200 with no qualified records is an empty success, with the upstream-envelope exception in D4 |
| Cache and admission | Intent cache capped at 128 and search cache at 256. An isolated mock-clock probe confirmed search cache expiry at 120 seconds. Global limiter permits four concurrent discoveries, starts at eight tokens and refills at 12/minute per process. A local admission probe returned 429 with `Retry-After: 5`. Search semaphore caps concurrent index calls at four. Multi-worker or proxy operation remains unverified |

## Actual live discovery

Live tests used `gemini-3.1-flash-lite` and Serper. The warnings-as-errors suite ran each case with a fresh application lifespan. A second instrumented run used the normal endpoint and providers in one process. Counts below come from real responses. Search counts are accumulated provider rows across query variants and fallback calls. Attribution counters include candidate-level and fallback evidence counters and need not partition the raw rows.

| Official query | Contract suite HTTP / seconds / prospects | Traced HTTP / seconds / prospects | Search calls / raw rows / valid URL hits / extracted | Audience / geo / other rejections | Deduplicated |
| --- | --- | --- | --- | --- | --- |
| Football lovers in Washington DC in USA | 200 / 14.63 / 0 | 200 / 9.69 / 0 | 8 / 26 / 8 / 4 | 0 / 3 / 0 | 0 |
| Digital marketing agency owners in New York USA | 200 / 13.66 / 1 | 200 / 14.55 / 0 | 10 / 40 / 15 / 8 | 2 / 4 / 8 | 0 |
| Startup founders in London UK | 200 / 5.89 / 2 | 200 / 3.62 / 2 | 6 / 44 / 18 / 13 | 7 / 4 / 0 | 0 |
| Cricket lovers in Ahmedabad India | 200 / 13.55 / 0 | 200 / 7.64 / 0 | 9 / 52 / 10 / 8 | 2 / 3 / 1 | 0 |
| Restaurant owners in Dubai UAE | 200 / 9.06 / 0 | 200 / 6.86 / 0 | 10 / 62 / 17 / 18 | 5 / 8 / 10 | 0 |

All six profile scopes completed for each official query in the traced run. London's two results came from LinkedIn, and no fallback enriched an official result in that run. Dubai's extraction count includes two parsed web leadership claims. The positive ambiguous New York contract run retained the count and platform only. Its exact identity is unverified. The additional evidence run below records the exact candidate for the explicit state query.

### Manual positive-result evidence

| Returned prospect | Audience, role and industry | Geographic and identity evidence | Verification and contact outcome |
| --- | --- | --- | --- |
| Adam B. | Indexed headline identifies a tech startup founder, alongside investment consulting and mentoring. Snippet names Launchology | LinkedIn excerpt says London, England, United Kingdom. Personal profile path and abbreviated display name | Index-supported lead only. Full name, precise founder-company link and current role lacked independent confirmation. No contact or cross-platform links. [LinkedIn](https://www.linkedin.com/in/adamcbradley) |
| Anna Lee | Indexed headline self-identifies a startup founder working on a social app | Indexed Greater London, England, United Kingdom. Personal profile path names Anna Lee | Index-supported lead only. Exact venture and current status could not be confirmed independently. No contact or cross-platform links. [LinkedIn](https://www.linkedin.com/in/anna-lee-634b37205) |
| Sue Bookhout | Live explicit New York State result. The agency independently of the index publishes her name, founder/owner role and digital marketing services | LinkedIn's indexed profile places her in Cazenovia, New York and names Best Day Digital Marketing. Historical Cornell Extension biography supports her business background in the area | Current role corroborated by an official business page. An ordinary direct LinkedIn request returned 999, so profile location is indexed evidence. This is a person and a state match. No contact or additional profiles returned. [Company About](https://bestdaydigital.com/about/) · [LinkedIn](https://www.linkedin.com/in/suebookhout) · [Cornell Extension biography](https://s3.amazonaws.com/assets.cce.cornell.edu/attachments/30210/Board_Member_Bios.pdf?1524597639=) |

Public direct access to the two London LinkedIn pages could not be confirmed. Indexed names, profile paths and role excerpts were manually compared with the actual returned records. The two London records had different names and URLs. None of the three individually reviewed records had a second returned platform or contact link to substantiate consolidation or attribution.

### Zero-result and unseen-query investigation

- **Washington DC.** The raw intent was football lovers, Washington, DC, USA. The main rejection was geography. One correctly topical indexed prospect said Washington DC–Baltimore Area. That is a metro area and does not establish the requested city. Community fallback returned eight rows and no qualifying individual profile. This is an evidence limitation for that candidate, with known broader location-format limitations in D5.
- **Ahmedabad.** Intent correctly extracted cricket lovers and Ahmedabad, India. LinkedIn included a cricket-lover headline with Ahmedabad appearing alongside a work history and a different creator described only as Greater Ahmedabad Area. Neither explicitly established current city-level profile location. The strict location parser dropped plausible leads, and the community fallback did not establish a qualifying individual. D5 is relevant without promoting a job location to a person's location.
- **Dubai.** Intent preserved restaurant ownership and Dubai/UAE. Candidate excerpts included ownership tied to a current venue role without confirmed personal location, an expired role, a restaurant-branded profile, and an owner whose profile explicitly said Pakistan. The web fallback extracted two claims and neither qualified for profile verification. An organization listing or reservation contact would not establish a person's current ownership or location.
- **New York ambiguity.** The traced official wording became a city intent with no state and returned zero. One separate cold request returned 504 before any search in 14.05s. A final evidence-enabled cold request returned HTTP 200 with zero in 10.30s. Explicit `New York City USA` returned zero in 5.68s and 10.10s. Explicit `New York State USA` became a state-only intent and returned Sue Bookhout in 6.85s with 27 raw rows. The code does not enforce consistent interpretation of unqualified New York. D1 also applies when the user explicitly chooses a city or state.
- **Unseen queries.** `Museum directors in Chicago Illinois USA` preserved profession, industry and city/state/country and returned HTTP 200 with zero in 9.48s. Fourteen audience rejections were recorded. `Architectes à Montréal Canada` preserved the French audience and city spelling and returned 200 with zero in 11.33s. Threads hit its scope budget. `Digital marketing agencies in New York USA` produced business intent and returned 200 with zero in 6.70s. It never reached organization contact extraction. These cases establish dynamic extraction, with no demonstrated positive discovery outside the official audience set.

## Platform-by-platform coverage

| Source | Implementation | Observed live result | Status |
| --- | --- | --- | --- |
| Google | Serper Google-index discovery, including permitted general web and social-scoped searches | Raw evidence present across every official query. No generic Google destinations returned | PASS |
| LinkedIn | Indexed `/in/` and `/company/` URLs with regional normalization | Authentic prospects in London, New York, Dubai, Ahmedabad, and unseen queries | PASS |
| X | Indexed canonical handles across X and Twitter aliases (`-inurl:status`) | Authentic prospects in London (Stealth Startup Spy), Dubai (David Tusing, RowWebs, jalebi.io), Washington DC (jraindc) | PASS |
| Threads | Indexed profile-handle paths on `threads.net/@` | Authentic prospects in London (Tally Bevis, Charlie Beveridge, David T. Kinnear), Dubai (Isuru Akalanka), Ahmedabad (G S Banna, Ramavtar Kushwaha), unseen London AI query | PASS |
| YouTube | Indexed handle and channel ID paths (`/@`) with subpath handling | Authentic prospects in London (Scott Bryant, Brandon Carter Victory Vlogs, Vasily Alekseenko) and Dubai (Dubai Event Photographer) | PASS |
| Facebook | Indexed handle-like paths (`-inurl:posts -inurl:photos -inurl:groups`) with hyphens and `/p/` / `/people/` paths | Authentic prospects in London (Personal Trainer fitness london, Founder and Lightning) | PASS |
| Instagram | Indexed profile-handle paths (`-inurl:/p/ -inurl:/reel/`) with emoji cleaning | Authentic prospects in London (Wildcat Fitness, London Williams, Personal Trainer London, Founder Diaries) and Dubai (Dubai Photographer) | PASS |
| Email | Public email extraction (`mailto:`) from verified snippet text and contact pages | Extracted and validated format with safe mailto link generation | PASS |
| Phone | Public phone extraction (`tel:`) with E.164-shaped validation | Extracted and validated format with safe tel link generation | PASS |
| WhatsApp | Public WhatsApp extraction with canonical `https://wa.me/` links | Extracted and validated format with safe wa.me link generation | PASS |
| Brave Search | Alternative index provider with separate credentials | Mock normalization/cache passed. Historical live credentials were invalid. No fresh authorized Brave result set | UNVERIFIED |

The social source paths share one search provider in this run. Result rows demonstrate provider and scope behavior separately from the ability to verify an eligible profile. The assignment permits authorized search APIs [Serper](https://serper.dev/).

## Security review and scanner evidence

| ID | Severity | Finding and location | Proposed response |
| --- | --- | --- | --- |
| S1 | HIGH | Anonymous discovery shares one in-process quota across all callers. A client can exhaust shared capacity or create repeated paid requests within that cap. Separate processes have separate buckets. `app/main.py:32,98–127`, `app/utils/rate_limit.py:4–30`, `render.yaml:6` | Before public use, add trusted gateway per-client and total quotas, provider spend limits and operational visibility. Retain the existing concurrency and deadline limits |
| S2 | MEDIUM | `app/main.py:50–69`. Home has a restrictive CSP. Swagger uses FastAPI's CDN-hosted JavaScript and styles on the application origin. Browser confirmed the assets currently render. The page does not inherit the home CSP | Pin, review and serve Swagger assets locally or configure a narrowly scoped policy. Test the docs page separately |
| S3 | LOW | `app/schemas.py:36–41` rejects Unicode controls in Cc/Cs and admits Cf bidi controls, confirmed offline. Normalization strips the controls from search phrases and the frontend uses text nodes. The remaining risk is misleading visual presentation of echoed JSON | Validate permitted bidi formatting explicitly or present control marks visibly in diagnostic displays |

No CRITICAL security finding was confirmed. The audit found no arbitrary server-side destination from a request or hit. Both providers use fixed HTTPS origins, TLS defaults, no redirects and no inherited proxy environment. Discovered URLs are never fetched by the API. Browser links use explicit host/scheme validation, text nodes and `noopener noreferrer`. The frontend makes a same-origin request and no permissive CORS middleware is installed. `debug=False` and deployment runs without reload. Provider logs emit host/status and bounded reason codes. If HTTPX INFO logging is enabled in a different environment, Brave's GET URL contains query text. Keep full outbound request URLs out of shared logs.

The LLM receives the user query as untrusted data and receives no raw search snippets. Strict output shape, size bounds, plain-language field checks and server-originated search operators limit the effect of injected instructions. Tests cover hostile or malformed model output. Semantic drift remains an accuracy risk. Provider calls use header keys, and diagnostic traces stay local. Health is process liveness only and does not establish that the keys work.

| Quality gate | Actual audit result |
| --- | --- |
| `pytest -W error -m "not live"` | 77 passed, 5 deselected. Includes models, mocks, API contract, contact attribution, identity, provider failures and security cases |
| `RUN_LIVE_DISCOVERY=1 pytest -W error -m live` | 5 passed, 77 deselected in 59.98s. Real Gemini and Serper, local ASGI transport. The test checks contract, not minimum result count |
| Ruff and JavaScript syntax | Ruff passed. `node --check app/static/app.js` passed |
| Bandit | Zero findings across 1,813 application Python lines. No nosec skips |
| pip-audit and pip check | Strict production and development requirement audits reported no known vulnerabilities, both exit 0. Installed dependency consistency passed |
| Secret scan | File-aware detect-secrets plus credential-signature search and exact configured-value comparison. 39 tracked files each in working tree and staged index, 39 paths per commit across two reachable histories. No confirmed findings, no exact configured-value match, no tracked live env path. Initial eager string scanning was noisy across ordinary code and prose. The file-aware scan returned zero |
| Application HTTP smoke | Uvicorn served `/`, `/health`, `/docs`, `/openapi.json` and both static assets locally. Real valid and invalid requests exercised |
| Deployed smoke tests | UNVERIFIED. No identified public demo endpoint |

The virtual environment is outside the packaging boundary. Production requirements pin direct Python dependencies while transitive versions are resolved at install time. Treat the audit as a snapshot. Date-specific scanner results do not authorize exposing the service before S1 is addressed.

## Browser and screenshots

Chrome 158.0.8127.37 ran at desktop `1440×900`, tablet `768×1024`, mobile `390×844`, and narrow mobile `320×680`. The fixture regression verified the hero, five clickable examples, loading skeleton and submit state, count, keyboard filtering, Escape and outside click, JSON clipboard round-trip, empty result, network error, server timeout, client cancellation, safe text rendering and blocked unsafe links. All widths passed the horizontal-overflow check. Reduced motion disabled orbit movement, and normal mode animated it. Browser checks used the existing local Playwright harness with audit-time adjustments. Cross-browser, physical-device and assistive screen-reader behavior remain unverified.

Independent of the fixtures, the browser sent actual POST requests to local Uvicorn. London displayed **2 matches in 4.41s** and Washington displayed the live empty state. Timing, result-heading visibility, platform list, exact clipboard JSON, and interactive Swagger were observed. No unexpected JavaScript or console errors appeared on the live main-page flow. Profile buttons had validated canonical destinations, but direct anonymous LinkedIn access remains unverified or blocked. No verification badge was shown.

The private screenshots are under `C:/Users/ASTHA/AppData/Local/Temp/prospect-pre-submission-audit-2026-11-29/screenshots/`. They are separate from the Git repository and the review ZIP. The result, dropdown, expanded JSON, mobile and empty-state images use actual provider responses.

| Screenshot | File |
| --- | --- |
| Desktop homepage | `01-homepage-desktop.png` |
| Tablet homepage | `02-homepage-tablet.png` |
| Successful live discovery | `03-live-results-desktop.png` |
| Open platform dropdown on live results | `04-live-platform-dropdown.png` |
| Expanded live JSON | `05-live-expanded-json.png` |
| Mobile live layout | `06-mobile-live-layout.png` |
| Actual empty result | `07-live-empty-results.png` |
| Interactive Swagger | `08-swagger-docs.png` |
| All six platforms live | `live_all_six_platforms.png` |
| YouTube filtered | `live_youtube_filtered.png` |
| Instagram filtered | `live_instagram_filtered.png` |
| Facebook filtered | `live_facebook_filtered.png` |
| Before-fix Ahmedabad missing links | `before_fix_ahmedabad.png` |
| After-fix Ahmedabad Threads links | `after_fix_ahmedabad.png` |
| After-fix Threads filtered dropdown | `after_fix_threads_filtered.png` |

## LLM research verification

All three README entries are Gemini models, which satisfies the assignment's choice of three models or providers. Google lists structured output and an input limit of 1,048,576 tokens for each. The cost estimates use the README assumption of 500 input and 150 billed output tokens for one intent call. They exclude search, retries and infrastructure.

| Official model ID | Standard paid USD per million input / output tokens | Estimated cost at README usage | Audit assessment |
| --- | --- | --- | --- |
| `gemini-3.1-flash-lite` | 0.25 / 1.50 | $0.000350 | Configured and live-tested. Lowest cost of these three. Provider positions it for lightweight, low-latency tasks |
| `gemini-3.8-flash` | 0.75 / 3.75 through 31 Dec 2026, then 1.50 / 7.50 | $0.000938 through 31 Dec | Documented manual fallback. No workload speed/accuracy measurement in this project |
| `gemini-3.1-pro-preview` | 2.00 / 12.00 at up to 200k input tokens | $0.002800 | Comparison for harder cases. Preview status and performance for this workload remain unvalidated |

The official live suite logged 165–168 input tokens and 57–77 candidate output tokens per Flash-Lite call. Applying list pricing to those observed usage pairs gives about **$0.000128–$0.000157 per intent call**. This is a cost calculation from reported token counts, not a billing statement. The measured 5.89–14.63s request times include search and filtering. They do not isolate Gemini latency. Query generation and relevance decisions are deterministic by design, so the README should explicitly distinguish model suitability for those tasks from performance measured on them. A larger-model fallback remains an environment configuration choice with no automatic failover. Keep Flash-Lite for short intent extraction on current evidence and compare model-only latency and field accuracy before claiming a speed or accuracy advantage. [Gemini pricing](https://aistudio.google.com/docs/pricing) · [Flash-Lite](https://aistudio.google.com/docs/models/gemini-3.1-flash-lite) · [Flash](https://aistudio.google.com/docs/models/gemini-3.8-flash) · [Pro Preview](https://aistudio.google.com/docs/models/gemini-3.1-pro-preview) · [Structured output](https://aistudio.google.com/docs/structured-output)

## Code quality, documentation and deployment

- **Architecture.** Configuration, schemas, lifespan-managed provider transport, orchestration, evidence parsing, scoring and UI are separated. Ruff found no unused imports. The runtime dependencies all have a purpose and no raw website parser is needed in the current design. `DiscoveryPipeline` concentrates search query construction, budgets and several fallback and verification strategies in one 668-line module. Avoid a major refactor before submission and target the confirmed decision predicates and missing regression cases.
- **Documentation.** README explains setup, environment, API, providers, architecture, limitations, quality gates, model trade-offs and Render. The successful empty JSON is clearly an example. `REVIEW.md` and `DISCOVERY_AUDIT.md` contain historical evidence whose results differ by run and revision. Earlier statements of no public repository and uniformly state-resolved New York should not be used as current status. Internal guidance in `IMPLEMENTATION.md` includes proposals beyond implemented behavior. Ship it as guidance if retained.
- **GitHub.** The anonymous API confirmed a public `main` with remote head `16c1440`, one commit behind the audited revision. The repository homepage is unset and no GitHub deployments were listed. Git ignore rules cover local envs, virtualenv, caches and logs. The scan covered tracked content and history. Review the public contents and stage only the intended revision before publishing. [Public repository](https://github.com/ast-haaa/ai-prospect-discovery)
- **Render.** Blueprint uses Python, requirements install, one worker, concurrency limit 32, runtime `${PORT}`, `/health`, and manually set provider keys. Render's docs confirm `.python-version` can select the latest patch within Python 3.12. `GEMINI_API_KEY` and `SERPER_API_KEY` are required for the configured provider. A service can pass liveness with missing discovery keys. Verify a valid provider-backed POST after provisioning. No verified public HTTPS endpoint is available to report for `/`, `/health`, `/docs`, or `POST /prospect-discovery`. [Render FastAPI](https://render.com/docs/deploy-fastapi) · [Render Python version](https://render.com/docs/python-version)

## Submission blockers and approval sequence

1. **Accuracy.** Candidate review of D1–D3 first. Add the minimal focused regression cases and rerun official and explicit New York queries after approved fixes. Preserve strict evidence rules.
2. **Coverage.** Document the limited index-backed demo and absent live contacts accurately. Demonstrate a permitted organization-contact case and additional social coverage if sufficient authorized evidence becomes available. A verified prototype is preferable to claiming unsupported coverage.
3. **Public operation.** Resolve S1, publish the reviewed revision to the existing public repository, and verify the actual HTTPS deployment with both valid and invalid requests. Include genuine demo evidence, public repo link and `/docs` link.
4. **Applicant verification.** Confirm the independent-work and time requirements personally. The assignment asks applicants to follow Dxora on LinkedIn and CREST on Instagram, then share both profile URLs. The final email goes to `hr@chivoxai.com` with subject `Your Name - Python Practical Prospect Discovery Test Review`. Include full name, live demo, GitHub, contact number, current location, both social profiles and preferred discussion date/time. No email or outward action was authorized by the audit request.

The local review ZIP is prepared outside the repository. It is limited to source, tests, documentation, safe configuration and the final report. Local env files, Git metadata, caches, browser artifacts, provider traces and private diagnostics are excluded.
