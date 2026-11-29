# Technical review

Reviewed on 27 November 2026. Scope covers the API and provider clients, evidence pipeline, platform URL rules, frontend, dependencies, tests, and deployment configuration. Live accuracy and deployed behavior still require external verification.

## Findings and fixes

- The clean virtual environment initially could not download packages under default network restrictions. Installation via the approved PyPI connection succeeded.
- The initial health tests produced a Starlette deprecation warning in the clean environment. The tests now use HTTPX ASGI transport directly and pass with warnings treated as errors.
- The first installed-environment audit flagged pip 25.0.1 and pytest 8.4.2. Upgraded the local pip to 26.3 and pinned pytest 9.0.3 in the development requirements. The rerun reported no known vulnerabilities.
- Bandit found four B101 findings when tests were included. All four are ordinary pytest assertions in `tests/test_health.py`. The application uses no assertions for runtime checks. The unfiltered runtime scan passed.
- Liveness only confirms that the app process serves HTTP. Readiness and provider status will need separate verification when the integrations are added.
- Initial provider integration surfaced a malformed Python string, a misplaced import, and a Bandit finding on the retry-jitter generator. Corrected the string and import and used `secrets.randbelow` for jitter. The final runtime scan included all Python files with zero disabled checks.
- Added a five-second inbound body deadline and capped provider payloads. Redirects and environment proxies are disabled and TLS verification stays enabled. A redirect to loopback was explicitly rejected by the fixture.
- Added strict Gemini intent validation, quoted lexical search terms, restricted search destinations, and source-only candidate extraction. Raw provider responses, keys, contact values, and snippets are excluded from normal logs.
- Tightened relevance to require a separate topical excerpt and explicit location evidence. Same-name matching alone cannot merge two profiles. Indexed cross-platform merges require matching name and location plus reciprocal ownership links.
- Moved the HTML entry point outside the static mount so it is always served with the frontend CSP. The UI inserts untrusted strings as text and checks links before assigning their URLs.
- Live snippets exposed two gaps. LinkedIn sometimes lists a location immediately before its connection or follower count, and broad owner searches returned advisers and people in other cities. Added bounded extraction for that specific summary format, regional LinkedIn URL canonicalization, role-sensitive queries, and checks for the subject's own role and the requested industry. Regression fixtures cover a marketing-agency owner, an adviser, a person in Buffalo, and a profile whose role does not establish agency ownership.
- Gemini intermittently returned 503 or timed out. The client now gives Gemini up to three attempts within a 14-second budget. Provider failure logs contain the fixed host and status without response bodies. The live test suppresses routine HTTPX request logs so it can be used with providers that put search terms in the URL.
- Live London intent sometimes included an industry and audience while leaving profession empty. The precise search now uses those fields together, and the relevance check still requires both. Added a regression test for this intent shape. Inferred subregions no longer become extra mandatory constraints when the query already specifies a city.
- Added output validation for canonical platform links and safe `mailto:`, `tel:`, and `wa.me` forms. Syntax validation does not establish contact ownership or permission to use it.

## Observed checks

| Gate | Result |
| --- | --- |
| pytest | 55 passed, 5 opt-in live cases skipped in the default run |
| pytest with warnings as errors | 55 passed, 5 opt-in live cases skipped on Python 3.12.10 |
| Ruff | All checks passed |
| Bandit on `app` | Zero findings, no disabled checks |
| Initial Bandit on `app tests` | Four low-severity setup test assertions, zero medium or high findings |
| pip-audit on runtime requirements | No known vulnerabilities found |
| Prior pip-audit on installed virtual environment | No known vulnerabilities found after upgrading pip and pytest. Final `pip check` passed |
| Working-tree secret scan | detect-secrets reported zero source files with findings. The local credentials file and virtual environment were excluded |
| Git history secret scan | No Git repository or history exists in this workspace |
| Local HTTP smoke | Uvicorn on port 4000 served the homepage, docs, health, and JS with HTTP 200. With live credentials, London discovery returned HTTP 200 with zero results in the smoke run; whitespace returned 422 |
| Frontend verification | Node syntax check and HTTP/CSP checks passed. Browser layout and interactions were not exercised |
| Production HTTP smoke | No deployed service |
| Live provider tests | Latest suite passed all five exact response contract checks. Every response contained zero prospects |

## Assignment checklist

- [x] FastAPI process boots locally on port 4000 and serves docs.
- [x] Requirements, safe environment template, Render template, setup documentation, and model pricing comparison are present.
- [x] Discovery request boundary and exact success response tested with an injected service. Live discovery remains pending.
- [x] Configurable Gemini structured intent and an async Serper or Brave index client implemented and tested with synthetic provider responses.
- [x] LinkedIn, X, YouTube, Instagram, Facebook, and Threads indexed profile URL rules and conservative evidence and identity filtering implemented.
- [x] Frontend served by FastAPI and wired to the real API.
- [x] Gemini intent extraction and Serper searches exercised with live requests. Provider reliability and positive end-to-end accuracy remain open.
- [ ] First-party business contact extraction and direct profile verification. Indexed snippets can be stale or unattributable, so the pipeline omits contacts.
- [x] Local adversarial tests for response bounds, unsafe redirects and URLs, schema violations, provider timeouts, rate limits, and skip behavior.
- [ ] Browser interaction and layout verification.
- [x] All five official queries executed and outcomes recorded. Positive endpoint evidence remains unverified.
- [ ] Public GitHub repository, history scan, sanitized demo evidence, and public deployment verified.

The model comparison uses official text prices and token limits. Its cost figures are estimates. Model latency and accuracy for the workload still require measurement.

## Live assessment queries

All five official queries ran with Gemini 3.1 Flash-Lite and Serper. Times below are end-to-end wall times for the latest full run. The pytest suite requires HTTP 200 and exact success JSON. Empty responses passed the contract check and supply no positive prospect evidence.

| Query | HTTP | Time | Prospects | Provider coverage and accuracy observation |
| --- | ---: | ---: | ---: | --- |
| Football lovers in Washington DC in USA | 200 | 9.11 s | 0 | Six scopes completed. No candidate passed both audience and location checks |
| Digital marketing agency owners in New York USA | 200 | 8.19 s | 0 | Six scopes completed. Diagnostic results included advisers, an owner in Buffalo, and a specialist whose headline did not establish agency ownership |
| Startup founders in London UK | 200 | 7.85 s | 0 | Six scopes completed. A separate targeted Serper search found supporting indexed evidence for a profile, but this endpoint run did not return it |
| Cricket lovers in Ahmedabad India | 200 | 11.44 s | 0 | Six scopes completed. No candidate passed both audience and location checks |
| Restaurant owners in Dubai UAE | 200 | 13.43 s | 0 | Six scopes completed. Diagnostic snippets included an owner whose indexed profile location was Pakistan and restaurant mentions without adequate subject-location evidence |

Earlier runs recorded a Gemini 503 surfaced as API 502, a Washington timeout surfaced as 504 after 14.03 seconds, and an upstream failure for London. These errors were distinct from successful empty responses. The targeted London diagnostic returned [a LinkedIn profile](https://www.linkedin.com/in/adamcbradley) with an indexed headline identifying a tech startup founder and a location of London, England, United Kingdom. Direct profile access could not be corroborated. This is index evidence from a diagnostic search and does not count as a successful endpoint result.

## Known limitations

- Strict geographic and lexical matching can produce empty results for genuine candidates. Index snippets can misattribute text or be out of date. Manual evidence review remains part of live acceptance.
- Platform coverage is search-index-based. Access to direct profile metadata and explicitly published professional contacts has not been established. YouTube's developer policies restrict API data aggregation and exposing API data through a downstream API. [YouTube Developer Policies](https://developers.google.com/youtube/terms/developer-policies)
- The process-wide limiter and cache are single-worker. There is no shared limit across deployments. No public repository, deployment URL, screenshots, or production smoke run are available yet.
- Local checks used the installed Python 3.12.10. Render is configured to select the latest supported patch of Python 3.12. The dependency audit does not cover the interpreter. [Render Python version selection](https://render.com/docs/python-version)

## Discovery investigation

The earlier HTTP 200 responses demonstrated connectivity and response shape. The instrumented baseline reran the existing pipeline and found one London profile on a later request, despite the previous all-empty run. This establishes inconsistent recall across live searches, with additional losses in extraction and evidence checks. The per-scope intent, queries, and counts are recorded in [DISCOVERY_AUDIT.md](DISCOVERY_AUDIT.md).

- The baseline extracted only 12 candidates from 133 valid profile URL occurrences across the five queries. Dubai lost all 36 valid URL occurrences before relevance because extraction required a location in the same excerpt as the identity. Candidate extraction now keeps partial identities. Search makes at most two LinkedIn follow-up lookups for audience-relevant candidates with missing location. It requires the same canonical profile URL and normalized name and rejects conflicting location labels. It uses Serper excerpts throughout and makes no network request to a candidate URL.
- Baseline queries dropped requested audience terms when Gemini supplied an industry but omitted a profession. Candidate queries now include both. Profile evaluation reports distinct audience, location, and profile-type rejection counts. Profession matching ignores text after wording such as `at` or `for` when determining the subject's actual role. Added tests for `cofounder`, Greater London, the Arabic label for Dubai, conflicting country evidence, and wrong or ambiguous identity links.
- Broader web research found first-party role and organization evidence that social snippets can miss. An NYC agency's own site identifies its founder and owner and gives its NYC office location. Dubai's tourism authority identifies a restaurant founder/owner and the restaurant's official site confirms the founder and published business contact. Those are useful sources for future organization-scoped corroboration. An office or restaurant location does not establish an individual's location. Automated cross-site attribution and contact extraction remain pending. [Advernation](https://advernation.com/about/) · [Visit Dubai](https://www.visitdubai.com/en/things-to-do/eat-and-drink/made-in-dubai) · [Trèsind team](https://tresind.com/home/about-us/) · [Trèsind business contact](https://tresind.com/dubai/contact/)
- Validated formatting for Email, Phone, and WhatsApp remains in place. A venue's business inbox or phone should be attached only to that verified business, unless an authorized source explicitly publishes it as that individual's business contact. This investigation did not verify an attributable WhatsApp contact, and the discovery pipeline emits no contact links.
- Manual review caught two Dubai false positives. COCO Dubai and Tsampa Dubai used individual-looking LinkedIn URLs, but the returned identities were restaurant brands. Prospective individual owners with city-bearing display names are now excluded as ambiguous until the person can be distinguished from the business. Added regression variants with and without the employer repeated in the headline. A genuine individual whose name contains the city can also require corroboration under this rule. The restaurants' published contacts were never attributed to individual owners. [COCO Dubai account](https://ae.linkedin.com/in/coco-dubai-186667343) · [COCO Dubai company page](https://www.linkedin.com/company/coco-dubai) · [Tsampa Restaurant listing](https://www.talabat.com/uae/tsampa-restaurant)
- The final full run returned two London results in 15.46 seconds. A targeted Serper follow-up confirmed that the indexed headlines identify Adam B. as a tech startup founder and Anna Lee as a startup founder working on a social app. Indexed location evidence was London and Greater London, respectively. Adam's display name is abbreviated. Direct profile access and independent corroboration were unavailable. [Adam B. profile](https://www.linkedin.com/in/adamcbradley) · [Anna Lee profile](https://www.linkedin.com/in/anna-lee-634b37205)
- New York, Dubai, Washington DC, and Ahmedabad returned no qualified results. An earlier Dubai run returned HTTP 504 before Serper was called. In the final run, the Dubai query returned HTTP 200 with 55 raw hits and zero accepted prospects. Two London scopes and one New York LinkedIn variant timed out, so those endpoint responses had partial search coverage.
- The final five-case live suite passed all exact-contract checks. The London result is the only demonstrated positive discovery case. Independent identity and organization corroboration, owner discovery in New York and Dubai, and attributable contacts remain open. The tested enrichment path contributed zero candidates in the final live run.
- Final local regression run yielded 63 passed and five opt-in cases skipped. Ruff passed, Bandit found zero application issues, the runtime dependency audit reported no known vulnerabilities, and the source secret scan found zero flagged files. No deployment was attempted.

## Hybrid discovery follow-up

The profile search remains the first pass. An empty pass can now trigger one intent-specific fallback. Professional owner or founder searches can discover named leadership claims in public web excerpts. An apparent official page must match the organization label and domain. A directory or interview claim needs agreement across distinct domain suffix groups before the professional profile lookup. The profile must corroborate the exact person name, organization, and observed location. Conflicting or duplicate identities are excluded. An organization's address does not establish the individual's location. A founder title alone does not establish ownership.

Explicit business searches have a separate path for company identity and contacts. It requires a canonical LinkedIn company profile that names the same organization, publishes the exact official site host, and matches the requested location. It can attach clearly labeled business contacts from a matching contact-page excerpt. Generic inboxes are accepted only on the corroborated domain. No individual receives business contacts through this path. Interest-only searches prioritize creator-oriented scopes and may look for public communities, while clubs or organizations cannot satisfy an individual request.

The application still uses fixed authorized search endpoints and never fetches discovered URLs. Cache hits no longer queue behind network requests. The initial search phase has an 11-second budget with completed results retained, and fallback is limited to the smaller of eight seconds or the remaining request budget. A professional fallback performs one discovery lookup and at most two profile verification lookups. The business fallback performs at most one candidate verification and one contact lookup after discovery. No dependencies changed. The site and title checks are conservative heuristics over indexed excerpts, and domain diversity is not proof of independent editorial ownership.

Regression coverage includes a role corroborated across two sources, founder/owner mismatch, same-name ambiguity, another organization, missing or conflicting personal geography, community-vs-individual classification, deceptive website URLs, and organization-only contacts. Runtime egress, URL validation, and secret handling remain in place. See [DISCOVERY_AUDIT.md](DISCOVERY_AUDIT.md) for the hybrid live run and earlier checkpoints. No deployment was attempted.

### Final hybrid live verification

The final full suite passed all five exact-contract checks against Gemini and Serper. London returned two LinkedIn profiles from the initial profile strategy. Neither was promoted through the hybrid fallback. A targeted authorized lookup reproduced Alex Jones's self-described startup-founder headline and Greater London location. His indexed page names no verifiable venture. Adam B.'s abbreviated profile name and indexed headline support a startup-founder lead in London, with no independent person or company verification. These are provisional indexed leads. No restaurant or agency was represented as an individual owner. [Alex Jones profile](https://www.linkedin.com/in/alex-jones-0b1b09107) · [Adam B. profile](https://www.linkedin.com/in/adamcbradley)

The New York and Dubai public-web fallbacks returned eight and seven raw rows, respectively. Neither supplied a corroborated role claim eligible for profile verification. Broader manual research showed a concrete difference between founder evidence and ownership evidence. BusySeed identifies its founder, while its page alone does not establish ownership. Trèsind explicitly publishes reservation and marketing contacts for the business. Those contacts were not attributed to an owner, and none of the five individual-target queries emitted contacts. A live organization-contact success was not demonstrated. [BusySeed](https://busyseed.com/about) · [Trèsind contact](https://tresind.com/dubai/contact/)

An earlier full run was affected by Gemini 504 responses and a Windows Proactor socket cleanup warning that interrupted Dubai's setup. The live harness now uses a selector event loop through `asyncio.Runner` for per-case socket cleanup. Warnings remained errors and the final suite completed without that warning. The separate live-Serper replay with previously observed intents reproduced the same overall counts by query, with different London candidates. This confirms that the new fallback paths ran, while provider ranking and excerpt variation still affect recall.

Final local verification recorded 77 passed with warnings treated as errors. Ruff passed, Bandit reported zero findings, the runtime dependency audit reported no known vulnerabilities, and the source secret scan reported zero flagged files. The hybrid fallback did not improve the number of official queries with a positive result. Supporting more cases likely requires authorized structured company, association, or leadership data with stable identity relationships, rather than looser name or location matching.

## Raw-provider root-cause follow-up

Inspected bounded raw Serper responses for all five queries and compared two live Serper runs using the same previously observed Gemini intents. The application changes stayed within the existing search, parsing, and filtering stages. No new test cases or outbound hosts were added.

| File and function | Confirmed defect or remaining limitation |
| --- | --- |
| `relevance_service.py::score_evidence` | When Gemini left `profession` blank, a digital marketing specialist passed the ownership check because topical text included “Small Business Owner”. Recognized owner/founder audiences now require evidence of the subject's actual role. A LinkedIn excerpt explicitly formatted as a current position can corroborate a role missing from the headline. A role's workplace still does not establish individual location. |
| `prospect_service.py::discover` | Gemini sometimes reduced “digital marketing agency owners” to audience “owners” and industry “digital marketing”. The code now preserves an explicitly supplied “agency” qualifier for search and filtering. |
| `search_service.py::normalize_hits` | Provider rows with a usable title and URL were dropped when the snippet was absent. They are now retained with empty excerpt evidence and must still pass validation. |
| `profile_extractor.py::extract_profile`, `relevance_service.py::location_matches` | The English follower-count pattern missed Arabic LinkedIn summaries that explicitly gave Dubai and UAE. The parser now recognizes that layout and checks the complete location label. |
| `prospect_service.py::verify_location` | Exact URL-path searches often returned no corroborating excerpt. Searching by normalized name and requested city returned more relevant excerpts. Acceptance still requires the same canonical URL and name. Planning an opening is insufficient to establish current ownership. |
| `web_evidence.py::leadership_evidence` | The parser still needs a short excerpt to carry an explicit role, organization, industry, and local evidence. Dubai excerpts contained owner or founder claims without all of those fields. Broadening the parser to infer legal ownership from a founder title, quoted statement, or restaurant address would misattribute results. |

London had sufficient indexed role and location evidence in the matched-intent replay. New York's original single hit was the specialist false positive. Dubai excerpts surfaced named operators and owners, but professional activity in Dubai could not always be tied to a separately observed personal location. A football analyst's Washington DC–Baltimore metro label did not place that person in DC. Ahmedabad cricket enthusiasts appeared in the index, but the observed Ahmedabad text was a metro label or work-history context. Those cases remain unresolved.

**Structured-source check.** Live Serper Places returned 10 New York agency listings and 10 Dubai restaurant listings with business names, categories, addresses, website and phone fields. It returned no owner field. Google Places documents similar establishment fields. New York's public entity database can confirm company status and sometimes a named CEO, but it does not generally maintain LLC-member or corporate officer/director details. Dubai's tourism authority and company leadership pages can provide public relationship evidence, with variable coverage. Serper Places can seed a business lookup with the existing key. It cannot turn a company address or phone into an individual's details. [Serper](https://serper.dev/) · [Google Places fields](https://developers.google.com/maps/documentation/places/web-service/data-fields) · [New York Department of State](https://dos.ny.gov/faqs-corporations-business-entities) · [Visit Dubai](https://www.visitdubai.com/en/things-to-do/eat-and-drink/made-in-dubai)

**Provider comparison.** Both the minimal Brave request and the normal adapter request returned HTTP 422 with `SUBSCRIPTION_TOKEN_INVALID`. There was no Brave result set to compare. A valid Brave token is necessary only to finish a Brave quality comparison. No new credentials are required for the implemented fixes, Serper Places, or current Serper/Gemini path. A provider switch remains unsupported by evidence. The most useful next source experiment is to match structured business listings to authorized first-party leadership pages with explicit owner relationships and stable public profile links.

**Verification.** On identical captured New York evidence, the revised scorer rejected the original false positive. In fresh Serper searches driven by matching saved intents, London remained at two indexed leads and New York went from one false positive to zero. The full endpoint rerun had four successful empty responses and one Gemini timeout before search. The New York retry on 29 November 2026 returned HTTP 200 with zero prospects in 7.50 seconds. After the retry all five queries had produced valid responses, but this follow-up did not reproduce a positive full endpoint result. The existing 77 local tests passed with warnings treated as errors. Ruff, Bandit and the source secret scan reported zero findings. No deployment was attempted.

## Submission-readiness checkpoint on 29 November 2026

### Stability finding and fix

The previous empty London endpoint run received audience “founders”, no profession and no industry from Gemini. It searched LinkedIn for `"founder" "london"` and accepted none of eight hits. The earlier matched-intent replay supplied “startup founders” and profession “founder”. It searched for `"startup founder" "london" "united kingdom"` and accepted two of eight hits. This identifies loss of the explicit startup qualifier as a concrete cause of the mismatch. Rankings and snippets still vary between upstream calls.

Three uncached reads of the same London input returned “founders” as audience and no profession each time, with industry “startup”, “startup”, and “startups”. The revised prompt requests complete qualifiers. For a recognizable audience-and-location clause, deterministic grounding retains clean literal audience wording, canonicalizes explicitly named country aliases, and recovers the stated founder or owner role and industry qualifier. All three captured variants normalize to the same effective London intent. The new bounded in-memory intent cache keeps only validated intents for 120 seconds. Topic variants are deduplicated after normalization. An inner scope deadline preserves completed searches when a further lookup runs out of time. Existing evidence gates and fixed provider hosts remain in place.

### Final live local endpoint evidence

| Official query | HTTP | Completed scopes | Raw hits | Prospects | Time |
| --- | ---: | ---: | ---: | ---: | ---: |
| Startup founders in London UK | 200 | 6 | 42 | 2 | 7.18 s |
| Digital marketing agency owners in New York USA | 200 | 6 | 19 | 1 | 7.61 s |
| Restaurant owners in Dubai UAE | 200 | 10 | 62 | 0 | 7.07 s |
| Football lovers in Washington DC in USA | 200 | 8 | 24 | 0 | 15.90 s |
| Cricket lovers in Ahmedabad India | 200 | 8 | 49 | 0 | 8.74 s |

The three additional London requests in a fresh process lifespan returned the same two URLs at 5.11, 0.01 and 0.01 seconds. The first made live provider calls. The next two used cached intent and index results. The two observed cold London requests also returned the same two profile URLs. The role and location claims for Adam B. and Anna Lee are index evidence. Their companies and current founder status were not independently confirmed. [Adam B. profile](https://www.linkedin.com/in/adamcbradley) · [Anna Lee profile](https://www.linkedin.com/in/anna-lee-634b37205)

Gemini interpreted the geographically ambiguous New York query as a state query. The returned agency owner explicitly identifies herself on the agency site and her public professional profile locates her in Cazenovia, New York State. This does not demonstrate a New York City match. No results or contacts were added for the three empty queries. [Agency ownership statement](https://bestdaydigital.com/about/) · [Professional profile](https://www.linkedin.com/in/suebookhout)

### Browser, security and publication

- Headless Chrome 158.0.8127.37 exercised the actual frontend served by local Uvicorn at 1440×900 desktop and 390×844 mobile emulation. Both passed layout overflow, example selection, loading indicator and button state, timeout and network error states, empty results, platform filtering, and JSON clipboard readback. Controlled response fixtures demonstrated text-only rendering and rejection of an unsafe link. This was browser testing of UI behavior with fixtures, separate from the live API run.
- The manual security review confirmed fixed provider destinations, no server fetches of candidate URLs, capped input and responses, TLS certificate verification and disabled redirects. The scope and global request limits remain in place. The Windows workspace's old pytest cache had permission errors under a different execution identity. The final checks used a fresh ignored cache with warnings still treated as errors.
- Final gates passed with 77 local tests in both standard and warnings-as-errors runs, plus Ruff, Bandit, Node syntax validation, and `pip check`. The runtime dependency audit reported no known vulnerabilities and the source secret scan flagged zero files.
- The local Git repository was initialized on `main`. Local secrets, the virtual environment, and raw diagnostics are ignored. The supplied assessment brief remains local and unstaged. The Render Blueprint was checked locally. Initial commit, GitHub publication, Render provisioning, and deployed smoke tests remain pending. The deployment and verification sequence is in [README.md](README.md).
