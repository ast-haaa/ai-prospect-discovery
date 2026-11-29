# Live discovery stage audit

## Raw-response follow-up

The comparison used the same previously observed Gemini intents for both live Serper runs. Search ranking, result counts, and timeouts can vary across requests, so this is a matched-intent comparison rather than a frozen-response benchmark. The endpoint column is a separate full run with live Gemini after the fixes.

| Query | Serper raw rows before → after | Serper prospects before → after | Full endpoint after fixes |
| --- | ---: | ---: | --- |
| Startup founders in London UK | 47 → 37 | 2 → 2 | HTTP 200, 0 prospects, 6.50 s |
| Digital marketing agency owners in New York USA | 23 → 31 | 1 → 0 | HTTP 504 before search, 14.00 s |
| Restaurant owners in Dubai UAE | 62 → 64 | 0 → 0 | HTTP 200, 0 prospects, 10.40 s |
| Football lovers in Washington DC in USA | 28 → 35 | 0 → 0 | HTTP 200, 0 prospects, 14.02 s |
| Cricket lovers in Ahmedabad India | 49 → 53 | 0 → 0 | HTTP 200, 0 prospects, 6.70 s |

The New York baseline hit was a marketing specialist with no agency ownership evidence. Rechecking the identical captured provider row with the updated scorer produced an audience rejection. The after replay retained London's two indexed leads. The full endpoint run returned no positive results. A separate New York retry on 29 November 2026 completed with HTTP 200 and zero prospects in 7.50 seconds. Dubai's Places probe returned business listing data, but the snippets and listings did not establish individual identity, active ownership, and geography for a returned prospect. All five Brave queries failed before yielding raw search rows. A minimal probe isolated the error to `SUBSCRIPTION_TOKEN_INVALID`.

The raw-response snapshots are local diagnostic files inside the ignored virtual environment. See [REVIEW.md](REVIEW.md) for the exact code defects, evidence limitations, and structured-source findings.

Measured with Gemini and Serper on 27 November 2026. Baseline is an instrumented direct pipeline run. After is the final FastAPI endpoint run. Raw counts count organic rows, including repeats across scopes. URL rejects equal normalized minus valid. Baseline counted missing location as extraction failure and evaluated location before audience. The updated pipeline extracts partial candidates and checks audience first. Rejection counts reflect each stage order. Follow-up scopes are additional evidence lookups, not new candidates.

| Query | Run | Raw | Normalized | URL valid | URL rejected | Extracted | Audience rejected | Location rejected | Other relevance rejected | Enriched | Dedup removed | Final | Seconds |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Startup founders in London UK | Baseline | 45 | 42 | 20 | 22 | 3 | 1 | 1 | 0 | 0 | 0 | 1 | 12.12 |
| Startup founders in London UK | Updated HTTP 200 | 31 | 28 | 11 | 17 | 9 | 3 | 4 | 0 | 0 | 0 | 2 | 15.46 |
| Digital marketing agency owners in New York USA | Baseline | 50 | 49 | 30 | 19 | 3 | 0 | 3 | 0 | 0 | 0 | 0 | 8.93 |
| Digital marketing agency owners in New York USA | Updated HTTP 200 | 16 | 15 | 5 | 10 | 5 | 0 | 5 | 0 | 0 | 0 | 0 | 16.49 |
| Restaurant owners in Dubai UAE | Baseline | 56 | 56 | 36 | 20 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 9.96 |
| Restaurant owners in Dubai UAE | Updated HTTP 200 | 55 | 50 | 20 | 30 | 17 | 5 | 11 | 0 | 0 | 0 | 0 | 9.31 |
| Football lovers in Washington DC in USA | Baseline | 48 | 47 | 30 | 17 | 3 | 0 | 3 | 0 | 0 | 0 | 0 | 5.87 |
| Football lovers in Washington DC in USA | Updated HTTP 200 | 15 | 15 | 7 | 8 | 4 | 0 | 4 | 0 | 0 | 0 | 0 | 9.52 |
| Cricket lovers in Ahmedabad India | Baseline | 46 | 38 | 17 | 21 | 3 | 0 | 3 | 0 | 0 | 0 | 0 | 10.08 |
| Cricket lovers in Ahmedabad India | Updated HTTP 200 | 41 | 36 | 5 | 31 | 3 | 1 | 2 | 0 | 0 | 0 | 0 | 5.76 |

## Startup founders in London UK

### Baseline

Gemini intent

`{"audience": "founders", "interest": null, "profession": null, "industry": "startups", "location": {"city": "London", "state": null, "country": "UK"}, "target_type": "individual"}`

| Platform | Search query | Raw | URL valid | Extracted | Audience rejected | Location rejected | Other rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Facebook | `site:facebook.com "startups" "london"` | 7 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "startups" "london"` | 8 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "startup founder" "london" "united kingdom"` | 8 | 8 | 3 | 1 | 1 | 0 | 1 | 0 | ? |
| Threads | `site:threads.com "startups" "london"` | 8 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| X | `site:x.com "startups" "london"` | 7 | 7 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "startups" "london"` | 7 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |

### Updated

Gemini intent

`{"audience": "founders", "interest": null, "profession": null, "industry": "startups", "location": {"city": "London", "state": null, "country": "UK"}, "target_type": "individual"}`

| Platform | Search query | Raw | URL valid | Extracted | Audience rejected | Location rejected | Other rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Facebook | `site:facebook.com "startups" "founder" "london"` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | timeout |
| Instagram | `site:instagram.com "startups" "founder" "london"` | 8 | 1 | 1 | 1 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "startup founder" "london" "united kingdom"` | 8 | 8 | 8 | 2 | 4 | 0 | 2 | 0 | ? |
| Threads | `site:threads.com "startups" "founder" "london"` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | timeout |
| X | `site:x.com "startups" "founder" "london"` | 8 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "startups" "founder" "london"` | 7 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |


## Digital marketing agency owners in New York USA

### Baseline

Gemini intent

`{"audience": "agency owners", "interest": "digital marketing", "profession": null, "industry": "digital marketing", "location": {"city": "New York", "state": null, "country": "USA"}, "target_type": "individual"}`

| Platform | Search query | Raw | URL valid | Extracted | Audience rejected | Location rejected | Other rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Facebook | `site:facebook.com "digital" "marketing" "new york"` | 8 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "digital" "marketing" "new york"` | 8 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "digital marketing agency owner" "new york" "united states"` | 2 | 2 | 1 | 0 | 1 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "digital" "marketing" "new york"` | 8 | 8 | 2 | 0 | 2 | 0 | 0 | 0 | ? |
| Threads | `site:threads.com "digital" "marketing" "new york"` | 8 | 3 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| X | `site:x.com "digital" "marketing" "new york"` | 8 | 7 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "digital" "marketing" "new york"` | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |

### Updated

Gemini intent

`{"audience": "owners", "interest": null, "profession": null, "industry": "digital marketing", "location": {"city": "New York", "state": null, "country": "USA"}, "target_type": "individual"}`

| Platform | Search query | Raw | URL valid | Extracted | Audience rejected | Location rejected | Other rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Facebook | `site:facebook.com "digital" "marketing" "owner" "new york"` | 8 | 2 | 2 | 0 | 2 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "digital" "marketing" "owner" "new york"` | 4 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "digital marketing owner" "new york" "united states"` | 2 | 2 | 2 | 0 | 2 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "digital" "marketing" "owner" "new york"` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | timeout |
| LinkedIn | `site:linkedin.com/in/deyaneiragarcia location` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/hannahmtebo location` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Threads | `site:threads.com "digital" "marketing" "owner" "new york"` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| X | `site:x.com "digital" "marketing" "owner" "new york"` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "digital" "marketing" "owner" "new york"` | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |


## Restaurant owners in Dubai UAE

### Baseline

Gemini intent

`{"audience": "owners", "interest": null, "profession": null, "industry": "restaurant", "location": {"city": "Dubai", "state": null, "country": "UAE"}, "target_type": "individual"}`

| Platform | Search query | Raw | URL valid | Extracted | Audience rejected | Location rejected | Other rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Facebook | `site:facebook.com "restaurant" "dubai"` | 8 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "restaurant" "dubai"` | 8 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "restaurant owner" "dubai" "united arab emirates"` | 8 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "restaurant" "dubai"` | 8 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Threads | `site:threads.com "restaurant" "dubai"` | 8 | 7 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| X | `site:x.com "restaurant" "dubai"` | 8 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "restaurant" "dubai"` | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |

### Updated

Gemini intent

`{"audience": "owners", "interest": null, "profession": null, "industry": "restaurant", "location": {"city": "Dubai", "state": null, "country": "UAE"}, "target_type": "individual"}`

| Platform | Search query | Raw | URL valid | Extracted | Audience rejected | Location rejected | Other rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Facebook | `site:facebook.com "restaurant" "owner" "dubai"` | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "restaurant" "owner" "dubai"` | 8 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "restaurant owner" "dubai" "united arab emirates"` | 8 | 8 | 8 | 2 | 6 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "restaurant" "owner" "dubai"` | 7 | 7 | 7 | 3 | 4 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/chady-zouein-abb49a27 location` | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/teri-rippeto-5a52a1133 location` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Threads | `site:threads.com "restaurant" "owner" "dubai"` | 7 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| X | `site:x.com "restaurant" "owner" "dubai"` | 8 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "restaurant" "owner" "dubai"` | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |


## Football lovers in Washington DC in USA

### Baseline

Gemini intent

`{"audience": "football lovers", "interest": "football", "profession": null, "industry": null, "location": {"city": "Washington", "state": "DC", "country": "USA"}, "target_type": "individual"}`

| Platform | Search query | Raw | URL valid | Extracted | Audience rejected | Location rejected | Other rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Facebook | `site:facebook.com "football" "washington"` | 8 | 5 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "football" "washington"` | 8 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "football" "washington"` | 8 | 8 | 3 | 0 | 3 | 0 | 0 | 0 | ? |
| Threads | `site:threads.com "football" "washington"` | 8 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| X | `site:x.com "football" "washington"` | 8 | 7 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "football" "washington"` | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |

### Updated

Gemini intent

`{"audience": "football lovers", "interest": "football", "profession": null, "industry": null, "location": {"city": "Washington DC", "state": null, "country": "USA"}, "target_type": "individual"}`

| Platform | Search query | Raw | URL valid | Extracted | Audience rejected | Location rejected | Other rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Facebook | `site:facebook.com "football" "lover" "washington dc"` | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "football" "lover" "washington dc"` | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "football" "lover" "washington dc"` | 1 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | ? |
| Threads | `site:threads.com "football" "lover" "washington dc"` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| X | `site:x.com "football" "lover" "washington dc"` | 8 | 6 | 3 | 0 | 3 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "football" "lover" "washington dc"` | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |


## Cricket lovers in Ahmedabad India

### Baseline

Gemini intent

`{"audience": "Cricket lovers", "interest": "Cricket", "profession": null, "industry": null, "location": {"city": "Ahmedabad", "state": null, "country": "India"}, "target_type": "individual"}`

| Platform | Search query | Raw | URL valid | Extracted | Audience rejected | Location rejected | Other rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Facebook | `site:facebook.com "cricket" "ahmedabad"` | 8 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "cricket" "ahmedabad"` | 8 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "cricket" "ahmedabad"` | 7 | 6 | 3 | 0 | 3 | 0 | 0 | 0 | ? |
| Threads | `site:threads.com "cricket" "ahmedabad"` | 7 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| X | `site:x.com "cricket" "ahmedabad"` | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "cricket" "ahmedabad"` | 8 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | ? |

### Updated

Gemini intent

`{"audience": "Cricket lovers", "interest": "cricket", "profession": null, "industry": null, "location": {"city": "Ahmedabad", "state": null, "country": "India"}, "target_type": "individual"}`

| Platform | Search query | Raw | URL valid | Extracted | Audience rejected | Location rejected | Other rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Facebook | `site:facebook.com "cricket" "lover" "ahmedabad"` | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "cricket" "lover" "ahmedabad"` | 7 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "cricket" "lover" "ahmedabad"` | 2 | 2 | 2 | 0 | 2 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/girish-bhoge-6a4590213 location` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/vishalrughani location` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Threads | `site:threads.com "cricket" "lover" "ahmedabad"` | 8 | 1 | 1 | 1 | 0 | 0 | 0 | 0 | ? |
| X | `site:x.com "cricket" "lover" "ahmedabad"` | 8 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "cricket" "lover" "ahmedabad"` | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |

## Hybrid strategy on 27 November 2026

These are separate live endpoint requests following the prior audit above. Provider results vary between runs. Raw counts are organic result rows. Audience, location, and relevance are stage-specific diagnostics. Web-evidence rejection counts include excerpts that do not support an explicit leadership claim. A 504 without search rows means Serper did not run. A budget entry marks a cancelled lookup. The profile and web evidence branches use the same authorized index provider.

| Query | HTTP | Seconds | Search scopes completed / started | Raw | Qualified prospects |
| --- | ---: | ---: | ---: | ---: | ---: |
| Startup founders in London UK | 200 | 18.93 | 6 / 6 | 41 | 2 |
| Digital marketing agency owners in New York USA | 200 | 13.60 | 10 / 10 | 33 | 0 |
| Restaurant owners in Dubai UAE | 200 | 18.73 | 10 / 10 | 53 | 0 |
| Football lovers in Washington DC in USA | 200 | 8.75 | 7 / 7 | 25 | 0 |
| Cricket lovers in Ahmedabad India | 200 | 11.03 | 9 / 9 | 49 | 0 |

### Startup founders in London UK

Gemini intent `{"audience": "startup founders", "interest": null, "profession": "founder", "industry": null, "location": {"city": "London", "state": null, "country": "UK"}, "target_type": "individual"}`

| Strategy or platform | Query | Raw | Valid profiles | Extracted | Audience rejected | Location rejected | Other relevance rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| LinkedIn | `site:linkedin.com/in/ "startup founder" "london" "united kingdom"` | 8 | 8 | 8 | 2 | 4 | 0 | 2 | 0 | ? |
| X | `site:x.com "founder" "startup" "founder" "london"` | 7 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "founder" "startup" "founder" "london"` | 7 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "founder" "startup" "founder" "london"` | 4 | 2 | 2 | 2 | 0 | 0 | 0 | 0 | ? |
| Facebook | `site:facebook.com "founder" "startup" "founder" "london"` | 8 | 6 | 6 | 6 | 0 | 0 | 0 | 0 | ? |
| Threads | `site:threads.com "founder" "startup" "founder" "london"` | 7 | 3 | 0 | 0 | 0 | 0 | 0 | 0 | ? |

Dedup removed 0 profile occurrences.

### Digital marketing agency owners in New York USA

Gemini intent `{"audience": "owners", "interest": null, "profession": null, "industry": "digital marketing", "location": {"city": "New York", "state": null, "country": "USA"}, "target_type": "individual"}`

| Strategy or platform | Query | Raw | Valid profiles | Extracted | Audience rejected | Location rejected | Other relevance rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| LinkedIn | `site:linkedin.com/in/ "digital marketing owner" "new york" "united states"` | 2 | 2 | 2 | 0 | 2 | 0 | 0 | 0 | ? |
| X | `site:x.com "digital" "marketing" "owner" "new york"` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "digital" "marketing" "owner" "new york"` | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "digital" "marketing" "owner" "new york"` | 3 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | ? |
| Facebook | `site:facebook.com "digital" "marketing" "owner" "new york"` | 8 | 2 | 2 | 0 | 2 | 0 | 0 | 0 | ? |
| Threads | `site:threads.com "digital" "marketing" "owner" "new york"` | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "digital" "marketing" "owner" "new york"` | 7 | 6 | 6 | 4 | 2 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/hannahmtebo location` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/deyaneiragarcia location` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Business evidence | `"digital marketing agency" "owner" "new york" (leadership OR about OR interview)` | 8 | 0 | 0 | 0 | 0 | 7 | 0 | 0 | ? |

Dedup removed 0 profile occurrences.

### Restaurant owners in Dubai UAE

Gemini intent `{"audience": "restaurant owners", "interest": null, "profession": null, "industry": "restaurant", "location": {"city": "Dubai", "state": null, "country": "UAE"}, "target_type": "individual"}`

| Strategy or platform | Query | Raw | Valid profiles | Extracted | Audience rejected | Location rejected | Other relevance rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| LinkedIn | `site:linkedin.com/in/ "restaurant owner" "dubai" "united arab emirates"` | 4 | 4 | 4 | 0 | 4 | 0 | 0 | 0 | ? |
| X | `site:x.com "restaurant" "owner" "dubai"` | 8 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "restaurant" "owner" "dubai"` | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "restaurant" "owner" "dubai"` | 8 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | ? |
| Facebook | `site:facebook.com "restaurant" "owner" "dubai"` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Threads | `site:threads.com "restaurant" "owner" "dubai"` | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "restaurant" "owner" "dubai"` | 8 | 8 | 8 | 0 | 7 | 1 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/alexandra-huth-378802163 location` | 1 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/chady-zouein-abb49a27 location` | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | ? |
| Business evidence | `"restaurant" "owner" "dubai" (leadership OR about OR interview)` | 7 | 0 | 0 | 0 | 0 | 7 | 0 | 0 | ? |

Dedup removed 0 profile occurrences.

### Football lovers in Washington DC in USA

Gemini intent `{"audience": "Football lovers", "interest": "Football", "profession": null, "industry": null, "location": {"city": "Washington DC", "state": null, "country": "USA"}, "target_type": "individual"}`

| Strategy or platform | Query | Raw | Valid profiles | Extracted | Audience rejected | Location rejected | Other relevance rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| X | `site:x.com "football" "lover" "washington dc"` | 8 | 5 | 1 | 0 | 1 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "football" "lover" "washington dc"` | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "football" "lover" "washington dc"` | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "football" "lover" "washington dc"` | 1 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | ? |
| Facebook | `site:facebook.com "football" "lover" "washington dc"` | 3 | 2 | 2 | 2 | 0 | 0 | 0 | 0 | ? |
| Threads | `site:threads.com "football" "lover" "washington dc"` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Community evidence | `"football" "washington dc" (club OR community OR creator)` | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |

Dedup removed 0 profile occurrences.

### Cricket lovers in Ahmedabad India

Gemini intent `{"audience": "cricket lovers", "interest": "cricket", "profession": null, "industry": null, "location": {"city": "Ahmedabad", "state": null, "country": "India"}, "target_type": "individual"}`

| Strategy or platform | Query | Raw | Valid profiles | Extracted | Audience rejected | Location rejected | Other relevance rejected | Accepted | Enriched | Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| X | `site:x.com "cricket" "lover" "ahmedabad"` | 8 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| YouTube | `site:youtube.com "cricket" "lover" "ahmedabad"` | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Instagram | `site:instagram.com "cricket" "lover" "ahmedabad"` | 7 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/ "cricket" "lover" "ahmedabad"` | 2 | 2 | 2 | 0 | 2 | 0 | 0 | 0 | ? |
| Facebook | `site:facebook.com "cricket" "lover" "ahmedabad"` | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Threads | `site:threads.com "cricket" "lover" "ahmedabad"` | 8 | 1 | 1 | 1 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/vishalrughani location` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| LinkedIn | `site:linkedin.com/in/girish-bhoge-6a4590213 location` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | ? |
| Community evidence | `"cricket" "ahmedabad" (club OR community OR creator)` | 8 | 2 | 2 | 0 | 0 | 2 | 0 | 0 | ? |

Dedup removed 0 profile occurrences.

### Search-only diagnostic replay

This separate diagnostic replaced only Gemini with its last observed live intent for each query. All search calls used live Serper and the final hybrid verification rules. These are search-pipeline measurements, not end-to-end endpoint passes.

| Query | Seconds | Scopes completed / started | Raw | Audience rejections | Location rejections | Other relevance rejections | Final |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Startup founders in London UK | 5.69 | 6 / 6 | 47 | 3 | 5 | 0 | 2 |

| Digital marketing agency owners in New York USA | 11.58 | 9 / 9 | 46 | 13 | 3 | 7 | 0 |

| Restaurant owners in Dubai UAE | 9.43 | 10 / 10 | 64 | 5 | 12 | 7 | 0 |

| Football lovers in Washington DC in USA | 7.99 | 8 / 8 | 21 | 0 | 3 | 1 | 0 |

| Cricket lovers in Ahmedabad India | 4.81 | 9 / 9 | 51 | 1 | 5 | 2 | 0 |


**Startup founders in London UK**

- LinkedIn, site:linkedin.com/in/ "startup founder" "london" "united kingdom" ? raw 8, extracted 8, enriched 0, outcome completed.
- X, site:x.com "startups" "founder" "london" ? raw 8, extracted 0, enriched 0, outcome completed.
- YouTube, site:youtube.com "startups" "founder" "london" ? raw 8, extracted 0, enriched 0, outcome completed.
- Instagram, site:instagram.com "startups" "founder" "london" ? raw 7, extracted 1, enriched 0, outcome completed.
- Facebook, site:facebook.com "startups" "founder" "london" ? raw 8, extracted 0, enriched 0, outcome completed.
- Threads, site:threads.com "startups" "founder" "london" ? raw 8, extracted 1, enriched 0, outcome completed.
- Public result [LinkedIn](https://www.linkedin.com/in/adamcbradley).
- Public result [LinkedIn](https://www.linkedin.com/in/anna-lee-634b37205).

**Digital marketing agency owners in New York USA**

- LinkedIn, site:linkedin.com/in/ "digital marketing agency owner" "new york" "united states" ? raw 7, extracted 7, enriched 0, outcome completed.
- X, site:x.com "owner" "digital" "marketing" "agency" "owner" "new york" ? raw 1, extracted 0, enriched 0, outcome completed.
- YouTube, site:youtube.com "owner" "digital" "marketing" "agency" "owner" "new york" ? raw 8, extracted 0, enriched 0, outcome completed.
- Instagram, site:instagram.com "owner" "digital" "marketing" "agency" "owner" "new york" ? raw 3, extracted 0, enriched 0, outcome completed.
- Facebook, site:facebook.com "owner" "digital" "marketing" "agency" "owner" "new york" ? raw 7, extracted 3, enriched 0, outcome completed.
- Threads, site:threads.com "owner" "digital" "marketing" "agency" "owner" "new york" ? raw 4, extracted 0, enriched 0, outcome completed.
- LinkedIn, site:linkedin.com/in/ "owner" "digital" "marketing" "agency" "owner" "new york" ? raw 7, extracted 6, enriched 0, outcome completed.
- LinkedIn, site:linkedin.com/in/juliajornsaysilverberg location ? raw 1, extracted 1, enriched 0, outcome completed.
- Business evidence, "digital marketing agency" "owner" "new york" (leadership OR about OR interview) ? raw 8, extracted 0, enriched 0, outcome completed.

**Restaurant owners in Dubai UAE**

- LinkedIn, site:linkedin.com/in/ "restaurant owner" "dubai" "united arab emirates" ? raw 8, extracted 8, enriched 0, outcome completed.
- X, site:x.com "restaurant" "owner" "dubai" ? raw 8, extracted 0, enriched 0, outcome completed.
- YouTube, site:youtube.com "restaurant" "owner" "dubai" ? raw 8, extracted 0, enriched 0, outcome completed.
- Instagram, site:instagram.com "restaurant" "owner" "dubai" ? raw 8, extracted 1, enriched 0, outcome completed.
- Facebook, site:facebook.com "restaurant" "owner" "dubai" ? raw 8, extracted 0, enriched 0, outcome completed.
- Threads, site:threads.com "restaurant" "owner" "dubai" ? raw 8, extracted 0, enriched 0, outcome completed.
- LinkedIn, site:linkedin.com/in/ "restaurant" "owner" "dubai" ? raw 7, extracted 7, enriched 0, outcome completed.
- LinkedIn, site:linkedin.com/in/teri-rippeto-5a52a1133 location ? raw 0, extracted 0, enriched 0, outcome completed.
- LinkedIn, site:linkedin.com/in/alexandra-huth-378802163 location ? raw 1, extracted 1, enriched 0, outcome completed.
- Business evidence, "restaurant" "owner" "dubai" (leadership OR about OR interview) ? raw 8, extracted 1, enriched 0, outcome completed.

**Football lovers in Washington DC in USA**

- X, site:x.com "football" "lover" "washington dc" ? raw 4, extracted 1, enriched 0, outcome completed.
- YouTube, site:youtube.com "football" "lover" "washington dc" ? raw 4, extracted 0, enriched 0, outcome completed.
- Instagram, site:instagram.com "football" "lover" "washington dc" ? raw 1, extracted 0, enriched 0, outcome completed.
- LinkedIn, site:linkedin.com/in/ "football" "lover" "washington dc" ? raw 2, extracted 2, enriched 0, outcome completed.
- Facebook, site:facebook.com "football" "lover" "washington dc" ? raw 1, extracted 0, enriched 0, outcome completed.
- Threads, site:threads.com "football" "lover" "washington dc" ? raw 1, extracted 0, enriched 0, outcome completed.
- LinkedIn, site:linkedin.com/in/loic-besong-105681316 location ? raw 0, extracted 0, enriched 0, outcome completed.
- Community evidence, "football" "washington dc" (club OR community OR creator) ? raw 8, extracted 1, enriched 0, outcome completed.

**Cricket lovers in Ahmedabad India**

- X, site:x.com "cricket" "lover" "ahmedabad" ? raw 8, extracted 0, enriched 0, outcome completed.
- YouTube, site:youtube.com "cricket" "lover" "ahmedabad" ? raw 8, extracted 0, enriched 0, outcome completed.
- Instagram, site:instagram.com "cricket" "lover" "ahmedabad" ? raw 6, extracted 0, enriched 0, outcome completed.
- LinkedIn, site:linkedin.com/in/ "cricket" "lover" "ahmedabad" ? raw 4, extracted 4, enriched 0, outcome completed.
- Facebook, site:facebook.com "cricket" "lover" "ahmedabad" ? raw 8, extracted 0, enriched 0, outcome completed.
- Threads, site:threads.com "cricket" "lover" "ahmedabad" ? raw 8, extracted 1, enriched 0, outcome completed.
- LinkedIn, site:linkedin.com/in/girish-bhoge-6a4590213 location ? raw 0, extracted 0, enriched 0, outcome completed.
- LinkedIn, site:linkedin.com/in/pravinsinh-parmar-b6050763 location ? raw 1, extracted 1, enriched 0, outcome completed.
- Community evidence, "cricket" "ahmedabad" (club OR community OR creator) ? raw 8, extracted 2, enriched 0, outcome completed.
