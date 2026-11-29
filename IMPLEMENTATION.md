# Candidate implementation guide

Use this guide to review the implementation decisions and reproduce the checks yourself. The provider and frontend code now exists in the workspace. Use [README.md](README.md) for the maintained configuration and [REVIEW.md](REVIEW.md) for the current evidence and limitations. The examples below also describe stricter follow-on work that needs your review and an authorized source.

```text
app/
  main.py                   Existing app and health route
  config.py, schemas.py     Settings and public API contract
  services/
    query_service.py, llm_service.py
    search_service.py, prospect_service.py
    profile_extractor.py, relevance_service.py, deduplication_service.py
  platforms/
    google.py, linkedin.py, x_platform.py, youtube.py
    instagram.py, facebook.py, threads.py, whatsapp.py, email.py
  utils/
    validators.py, normalizers.py
  index.html
  static/
    app.js, styles.css
tests/
  test_health.py            Existing setup tests
  test_prospect_discovery.py
  test_live_discovery.py
```

For the first vertical slice, connect Gemini intent, a Google-results client, and one platform validator to the route. Keep the candidate evidence internal and use a small manually reviewed live sample before adding more platforms. Record which fields came from the index, which came from a direct source, and which were unavailable. In the interview, trace one accepted result and one rejected result through those same rules.

## 1. Request and response boundary

Add `app/config.py` for server settings, `app/schemas.py` for client models, and `app/services/prospect_service.py` for orchestration. Load environment settings at startup, keep provider keys in `SecretStr` fields, and unwrap them only at the HTTP header boundary. Set strict input types and forbid extra fields. Check the raw query length before stripping whitespace so padding cannot evade the limit. Use a streaming request-body cap before JSON parsing and return 413 when exceeded. Validate media type and turn validation errors into brief messages that omit rejected input.

```python
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints


class DiscoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=300)]
    # Add a validator for whitespace-only strings and control characters.
```

The repository now implements this boundary and tests it with an injected service. Review the request validator, body cap, and exact response tests before implementing the provider. The endpoint preserves the original query in the response and sends the trimmed value to the service.

Register `POST /prospect-discovery` with an explicit `response_model`. The success shape has exactly `success`, `query`, `total_prospects`, and `prospects`. Each record has `name`, `location`, and `social_link`, with `platform` and `link` on each link. Calculate the count from the final list. An empty successful result is `{"success":true,"query":"Startup founders in London UK","total_prospects":0,"prospects":[]}`. Use separate HTTP errors for invalid input, exhausted quota, and complete provider failure. Choose and document `Phone` with a `tel:` URI to cover the phone requirement, since the assignment gives no phone label or example.

## 2. Gemini intent and authorized search

In `query_service.py`, define a strict intent model with audience, interest, profession, industry, target type, and city/state/country. Let missing fields be null and use an explicit out-of-scope outcome. Put the extraction instructions in the system message and the bounded user query in a separate data message. Pass a JSON schema, disable tools, and validate the response locally even when the provider returns structured JSON. Reject unexpected keys, injected operators, and fields that introduce unsupported audience or geographic constraints. An invalid or blocked response should halt the run with a typed provider error. [Gemini structured output](https://ai.google.dev/gemini-api/docs/structured-output)

```python
# After extracting the provider's single structured text output:
intent = Intent.model_validate_json(output_text, strict=True)
# Timeout, blocked output, and schema failure should have distinct internal codes.
```

For an isolated Gemini experiment, build a body with `system_instruction`, a single `contents` turn, and `generationConfig` specifying JSON and the supported response schema. Send it to the fixed Gemini API host using the `x-goog-api-key` header. Read the candidate finish reason before parsing its text and capture only sanitized usage counts. Test these conditions before connecting the adapter to the public route. [GenerateContent reference](https://ai.google.dev/api/generate-content)

In `platforms/google.py`, use an authorized Google-results API such as Serper, after confirming its terms and the request contract in your account dashboard. Google Custom Search JSON API is closed to new customers. Use a fixed API origin and put credentials in the provider's authentication header. Parse only the organic response fields you need and bound the number and length of hits. Build platform searches from server-defined site filters and validated intent tokens. Google contributes evidence URLs, never Google result-page links. [Serper](https://serper.dev/) · [Google Custom Search availability](https://developers.google.com/custom-search/v1/overview)

```python
@dataclass(frozen=True)
class SearchHit:
    url: str
    title: str
    snippet: str
    source: str
```

Put LinkedIn, X, YouTube, Instagram, Facebook, and Threads path rules in separate platform modules. They can share the same authorized index client. Keep direct APIs distinct from index coverage. In `search_service.py`, use one lifespan-managed HTTPX client, finite connection limits and a semaphore, per-call and overall deadlines, streamed response caps, and redirects disabled. Retry transient failures only within the deadline, with bounded backoff and jitter. Preserve partial successes. Cap a monotonic TTL cache and avoid caching provider failures as successful empty results. Set deployment-level throttling or use a shared limiter across workers. Include both caller and global quota controls before enabling anonymous public use.

```python
async with httpx.AsyncClient(
    timeout=httpx.Timeout(6.0, connect=2.0),
    limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
    follow_redirects=False,
    trust_env=False,
) as client:
    # Lifetime spans the app. Wrap each provider job in its own total deadline.
    ...
```

In provider tests, inject a mock transport and assert the exact request host, that credentials are in the expected header, and that the JSON body contains only bounded search fields. Use dummy credentials for these assertions. Keep the HTTP client and the task semaphore shared across requests so traffic from several callers uses the same connection and concurrency budgets.

## 3. Profile validation, relevance, contacts, and identity

Start with LinkedIn and test accepted profile paths and rejected content paths before writing another adapter. For each candidate URL, require HTTPS, an exact allowlisted hostname, no credentials, the expected port, and a platform-specific identity path. Reject ambiguous encodings, backslashes, controls, and unknown hosts. Rebuild the canonical URL from validated fields. A search result's URL is data. Keep index-only discovery from fetching result URLs. If you add direct verification, use fixed official API origins and validated profile IDs. General page fetching should wait until you have a permitted egress path that validates destinations and pins the approved IP through connection and TLS verification, with redirects disabled. Resolving a hostname and then fetching it by name leaves a DNS rebinding race. [OWASP SSRF prevention](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html) · [Python URL parsing](https://docs.python.org/3/library/urllib.parse.html#url-parsing-security)

```python
match = re.fullmatch(r"/in/([A-Za-z0-9-]{1,100})/?", path)
# Use this path check only after validating the full URL and exact host.
```

Record source URL, evidence kind, identity, and the audience and geographic excerpts in an internal object. Require both topical and requested geographic support tied to the subject. A city name inside an event title or a list of offices provides weak evidence of residence or business location. Treat conflicting state or country evidence as a rejection. Preserve separate evidence kinds for index snippets and directly observed profile fields. Exclude records without a supported name.

Put Email and WhatsApp validation in separate adapters, and use a region-aware phone parser for `tel:` links. Only accept contact data explicitly published as professional or business contact on a source attributable to the candidate. A standalone search snippet, a plausible domain pattern, or syntactically valid text is insufficient. If an official public response or authorized page supplies a contact, parse the labeled field or link and store its source alongside the value. BeautifulSoup is suitable for parsing already-authorized HTML. Strip URL parameters and fragments from approved WhatsApp contact links and never convert a phone number into a WhatsApp link by guessing.

In `deduplication_service.py`, deduplicate exact canonical profile identities first. For cross-platform merges, require a first-party identity-bearing link or comparable strong evidence plus consistent name and geography. A shared business inbox or a matching name alone is insufficient. Require compatibility across the whole merged group so a weak middle record cannot bridge two distinct people.

Use this invariant to drive your first deduplication test. Give both test records the same name and city, distinct canonical URLs, and no cross-link evidence.

```python
assert len(consolidate([first_profile, second_profile])) == 2
assert len(consolidate([first_profile, first_profile])) == 1
```

For the relevance test, put the requested interest and a conflicting state in a fixture. The state conflict should eliminate the candidate even when its interest score is high. For contacts, use a syntactically valid address in a search snippet and assert that no Email link is emitted until a source attributable to the prospect explicitly labels it as a business contact.

## 4. UI, error handling, and operations

Serve the static frontend and API from one origin. Use an external script, a restrictive CSP on the frontend, and `textContent` for all result strings. Set links only after scheme and platform validation, and use `rel="noopener noreferrer"` when opening a new tab. Use a pending state while the request is in flight, then render the exact result count, platform filter, location, links, empty or error state, and copyable JSON. Label links according to the verification policy described in the documentation. Use filters on the existing response rather than repeating discovery calls.

```javascript
const name = document.createElement("h3");
name.textContent = prospect.name;
```

For the UI assignment, keep four visible states tied to actual events. Start with the form and examples, switch to pending while `fetch` is unresolved, render cards or an empty result after a successful API response, and render a plain error message after failure. Add an `aria-live` status element and use an abort controller so an older response cannot overwrite a newer search. Keep the response JSON in memory for the JSON viewer and copy button.

Use structured event names and status classes in logs. Keep API keys, request bodies, provider error bodies, and contact values out of logs. Set a bounded abuse policy before public deployment. If you serve Swagger, review its scripts and CSP separately from the main frontend.

## 5. Verification exercise

Use `httpx.MockTransport` for provider tests and fixed synthetic fixtures. Test valid, empty, whitespace, oversized, malformed, and extra-field requests. Verify that injected instructions cannot alter query operators or select destinations. Test unsafe URLs, redirect behavior, blocked endpoints, timeouts, oversized replies, retries, rate-limit exhaustion, malformed Gemini output, complete and partial search failure, empty results, unrelated cities, separate people with the same name, explicit identity links, and unsupported contact values. Assert exact key sets and prospect counts.

```python
assert set(body) == {"success", "query", "total_prospects", "prospects"}
assert body["total_prospects"] == len(body["prospects"])
```

Use a failing mock branch to test provider isolation. For example, return HTTP 503 for a LinkedIn-scoped search and a valid empty organic result for a YouTube-scoped search. Check that both calls were attempted and the service distinguishes partial success from total outage.

Keep live tests opt-in. With both provider keys configured, send each of the five queries from Section 6 of `assignment.txt`. Capture status, elapsed time, response schema outcome, returned count, provider coverage, and a manual audit of audience/location evidence. Record a successful empty response separately from any provider failure. Save sanitized demo evidence and keep raw contact data and credentials out of screenshots and logs.

```powershell
python -m pytest -m "not live"
python -m ruff check .
python -m bandit -r app
python -m pip_audit -r requirements.txt
detect-secrets scan --all-files --exclude-files '^([.]venv|[.]git|[.]pytest_cache|[.]ruff_cache)[/\\]'
```

Before publishing, scan Git history with a history-aware tool such as Gitleaks. After deploying, smoke-test `/health`, `/docs`, the frontend, and valid and invalid discovery requests. Keep both local and deployed results in `REVIEW.md`.
