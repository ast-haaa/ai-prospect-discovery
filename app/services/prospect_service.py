import asyncio
import logging
import re
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from time import monotonic, perf_counter
from typing import Protocol
from unicodedata import normalize
from urllib.parse import urlsplit

from pydantic import ValidationError

from app.platforms.profiles import PROFILE_RULES, ProfileRule
from app.schemas import Prospect, SocialLink
from app.services.agent_planner import AgentPlanner
from app.services.deduplication_service import consolidate
from app.services.llm_service import GeminiIntent
from app.services.profile_extractor import (
    Evidence,
    extract_contacts_from_snippet,
    extract_profile,
)
from app.services.provider_http import ProviderError
from app.services.query_service import Intent, validate_phrase
from app.services.relevance_service import (
    country_name,
    location_matches,
    matches_city,
    matches_place,
    normalized,
    relevance,
    score_evidence,
    terms,
)
from app.services.search_service import SearchHit, SearchIndex
from app.services.web_evidence import (
    LeadershipEvidence,
    leadership_evidence,
    official_organization,
    organization_contacts,
    organization_matches,
    web_host,
    website_reference,
)

logger = logging.getLogger(__name__)


class ProspectService(Protocol):
    async def discover(self, query: str) -> list[Prospect]: ...


class UnsupportedQuery(Exception):
    pass


def ground_intent(query: str, intent: Intent) -> Intent:
    """Preserve the literal qualifiers in a recognizable audience/location clause."""
    if intent.target_type == "unsupported" or not intent.audience:
        raise UnsupportedQuery
    text = normalized(query)
    location = intent.location

    # Consistent geographical disambiguation for New York queries
    q_lower = text.lower()
    if "new york" in q_lower:
        if "new york state" in q_lower or "nys" in q_lower.split():
            location = location.model_copy(update={"city": None, "state": "New York", "country": location.country or "USA"})
        elif "new york city" in q_lower or "nyc" in q_lower.split():
            location = location.model_copy(update={"city": "New York City", "state": "New York", "country": location.country or "USA"})
        else:
            location = location.model_copy(update={"city": "New York City", "state": "New York", "country": location.country or "USA"})

    stated = location.city or location.state or location.country
    if stated and not matches_place(stated, query):
        label = normalized(stated)
        if not label.endswith(" city") or not matches_place(
            label.removesuffix(" city"), query
        ):
            raise UnsupportedQuery
    if location.city and location.state and not matches_place(location.state, query):
        location = location.model_copy(update={"state": None})
    updates = {"location": location}
    for executive_role in (
        "ceo", "cto", "cfo", "cio", "cmo", "coo", "president",
        "director", "head", "recruiter", "founder", "owner",
        "cofounder", "executive",
    ):
        if (
            executive_role in terms(intent.profession or "")
            or executive_role in terms(intent.audience or "")
            or executive_role in terms(query)
        ):
            updates["profession"] = executive_role
            break
    for divider in re.finditer(r"\s+in\s+", query, re.I):
        if not stated:
            continue
        raw_subject = query[: divider.start()].strip()
        subject, tail = normalized(raw_subject), normalized(query[divider.end() :])
        if not tail:
            continue
        # Use the requested country when an explicit suffix disambiguates it.
        country = location.country
        country_labels = {
            "us": "USA",
            "usa": "USA",
            "united states": "USA",
            "united states of america": "USA",
            "uk": "UK",
            "united kingdom": "UK",
            "uae": "UAE",
            "united arab emirates": "UAE",
            "india": "India",
        }
        local = tail
        for label in sorted(country_labels, key=len, reverse=True):
            if tail.endswith(f" {label}"):
                country = country_labels[label]
                local = tail.removesuffix(f" {label}").removesuffix(" in")
                break
        city_label = local
        if (
            location.state
            and matches_place(location.state, local)
            and not matches_place(stated, local)
        ):
            city_label = local.removesuffix(f" {normalized(location.state)}")
        if location.city and not (
            matches_city(location.city, location.state, city_label)
            or matches_place(location.city, city_label)
            and len(city_label.split()) <= len(normalized(location.city).split()) + 1
        ):
            continue
        if not location.city and normalized(stated) != local and not (location.state and matches_place(location.state, local)):
            continue
        if len(subject) > 100 or not terms(subject) & terms(intent.audience):
            continue
        try:
            audience = validate_phrase(raw_subject)
        except ValueError:
            continue
        updates["audience"] = audience
        updates["location"] = location.model_copy(update={"country": country})
        last = subject.split()[-1]
        role = last.removesuffix("s")
        if role in {
            "owner", "founder", "cofounder", "ceo", "cto", "cfo", "cio",
            "cmo", "coo", "president", "director", "head", "recruiter",
        } and intent.target_type == "individual":
            updates["profession"] = role
            industry = subject.rpartition(" ")[0]
            if industry and not industry.endswith(" co"):
                updates["industry"] = validate_phrase(industry)
        break
    industry = normalized(updates.get("industry", intent.industry) or "")
    if industry and len(industry) <= 93 and f" {industry} agency " in f" {text} ":
        updates["industry"] = f"{industry} agency"
    return intent.model_copy(update=updates)


def semantic_search_terms(text: str, location: str | None = None) -> str:
    words: list[str] = []
    for word in normalized(text).split():
        if word not in words:
            words.append(word)
    if location:
        for word in normalized(location).split():
            if word not in words and word not in {"city", "state", "country"}:
                words.append(word)
    return " ".join(words[:20])


@dataclass
class SearchTrace:
    platform: str
    query: str
    provider: str = ""
    round: int = 1
    raw: int = 0
    normalized: int = 0
    valid_urls: int = 0
    extracted: int = 0
    audience: int = 0
    location: int = 0
    relevance: int = 0
    accepted: int = 0
    enriched: int = 0
    error: str | None = None
    provider_status: int | None = None
    provider_category: str | None = None
    candidate_decisions: list[dict[str, object]] = field(default_factory=list)


@dataclass
class DiscoveryTrace:
    original_query: str = ""
    intent: Intent | None = None
    effective_intent: Intent | None = None
    intent_cached: bool = False
    searches: list[SearchTrace] = field(default_factory=list)
    candidate_evaluations: list[dict[str, object]] = field(default_factory=list)
    relevance_evaluator_error: str | None = None
    contact_enrichment: list[dict[str, object]] = field(default_factory=list)
    identity_decisions: list[dict[str, object]] = field(default_factory=list)
    deduplicated: int = 0
    final: int = 0
    duration_ms: int = 0
    provider_request_usage: int = 0
    estimated_cost_status: str = "not_measured"
    initial_plan: dict[str, object] | None = None
    search_rounds: list[dict[str, object]] = field(default_factory=list)
    replanning_reasons: list[str] = field(default_factory=list)
    geographic_coverage: list[str] = field(default_factory=list)
    needs_verification: list[dict[str, object]] = field(default_factory=list)
    final_stopping_reason: str = ""
    token_usage: dict[str, int] = field(default_factory=dict)


class DiscoveryPipeline:
    def __init__(
        self,
        gemini: GeminiIntent,
        search: SearchIndex,
        relevance_evaluator=None,
        contact_enrichment=None,
        agent_planner: AgentPlanner | None = None,
        discovery_timeout: float = 30,
        max_search_requests: int = 50,
    ) -> None:
        self.gemini = gemini
        self.search = search
        self.relevance_evaluator = relevance_evaluator
        self.contact_enrichment = contact_enrichment
        self.agent_planner = agent_planner
        self.discovery_timeout = discovery_timeout
        self.max_search_requests = max_search_requests
        self.intent_cache: OrderedDict[str, tuple[float, Intent, Intent]] = (
            OrderedDict()
        )

    async def query_intent(self, query: str, trace: DiscoveryTrace | None) -> Intent:
        key = " ".join(normalize("NFKC", query).split())
        cached = self.intent_cache.get(key)
        if cached and cached[0] > monotonic():
            self.intent_cache.move_to_end(key)
            raw, effective = cached[1:]
            if trace is not None:
                trace.intent_cached = True
        else:
            raw = await self.gemini.extract(query)
            if trace is not None:
                trace.intent = raw
            effective = ground_intent(query, raw)
            self.intent_cache[key] = (monotonic() + 120, raw, effective)
            self.intent_cache.move_to_end(key)
            if len(self.intent_cache) > 128:
                self.intent_cache.popitem(last=False)
        if trace is not None:
            trace.intent, trace.effective_intent = raw, effective
        return effective

    async def discover(
        self, query: str, trace: DiscoveryTrace | None = None
    ) -> list[Prospect]:
        started = perf_counter()
        if trace is not None:
            trace.original_query = query
        deadline = (
            asyncio.get_running_loop().time() + self.discovery_timeout
        )
        async with asyncio.timeout_at(deadline):
            intent = await self.query_intent(query, trace)
            plan = None
            if self.agent_planner is not None:
                try:
                    plan = await self.agent_planner.plan(query, intent)
                    if trace is not None:
                        trace.initial_plan = plan.model_dump(mode="json")
                        trace.geographic_coverage = plan.geographic_scope
                        trace.token_usage = dict(self.gemini.last_usage)
                except (ProviderError, TimeoutError) as exc:
                    if trace is not None:
                        trace.replanning_reasons.append(
                            "initial_plan_failed:"
                            + (
                                "timeout"
                                if isinstance(exc, TimeoutError)
                                else str(exc)
                            )
                        )
                    plan = self.agent_planner.deterministic_fallback(
                        query, intent
                    )
                    if trace is not None:
                        trace.initial_plan = plan.model_dump(mode="json")
                        trace.geographic_coverage = plan.geographic_scope
            primary_place = (
                intent.location.city or intent.location.state or intent.location.country
            )
            state = intent.location.state
            search_place = primary_place
            if (
                primary_place
                and normalized(primary_place) == "washington"
                and state
                and matches_place("DC", state)
            ):
                search_place = "Washington DC"
            # Quote phrases so only server-defined search operators are interpreted.
            topic = " ".join(
                filter(None, (intent.profession, intent.industry or intent.interest))
            )
            topic_words = list(
                dict.fromkeys(
                    word.removesuffix("s") if word.endswith("ers") else word
                    for word in normalized(f"{topic} {intent.audience}").split()
                )
            )[:12]
            phrases = " ".join(
                f'"{word}"'
                for word in dict.fromkeys(topic_words)
                if word
            )
            if search_place:
                place_terms = dict.fromkeys(
                    term
                    for term in normalized(search_place).split()
                    if term not in {word for word in topic_words}
                )
                for term in place_terms:
                    phrases += f' "{term}"'
            if (
                intent.location.country
                and search_place
                and normalized(intent.location.country)
                not in normalized(search_place)
            ):
                country = normalized(intent.location.country)
                if country not in normalized(phrases):
                    phrases += f' "{country}"'
            professional_phrase = ""
            if intent.profession or intent.industry:
                domain = normalized(intent.industry or intent.interest or "").split()
                audience = normalized(intent.audience).split()
                role = [
                    word.removesuffix("s") if word.endswith("ers") else word
                    for word in normalized(intent.profession or "").split()
                ]
                role_terms = terms(intent.profession or "")
                original = set(normalized(query).split())
                domain = [
                    word.removesuffix("s")
                    if word.endswith("s") and word.removesuffix("s") in original
                    else word
                    for word in domain
                ]
                words = (
                    domain
                    + [
                        word.removesuffix("s")
                        if not role and word.endswith("ers")
                        else word
                        for word in audience
                        if not terms(word) & role_terms
                    ]
                    + role
                )
                profile_phrase = " ".join(dict.fromkeys(words[:12]))
                professional_phrase = f'"{profile_phrase}"'
                if search_place:
                    professional_phrase += (
                        f' "{normalized(search_place)}"'
                    )
                if (
                    intent.location.country
                    and primary_place != intent.location.country
                ):
                    professional_phrase += (
                        f' "{country_name(intent.location.country)}"'
                    )
            interest_only = (
                intent.interest and not intent.profession and not intent.industry
            )
            preferred = (
                ("X", "YouTube", "Instagram") if interest_only else ("LinkedIn",)
            )
            if plan is not None:
                preferred = tuple(plan.platforms)
            rules = sorted(
                (
                    rule
                    for rule in PROFILE_RULES
                    if plan is None or rule.platform in preferred
                ),
                key=lambda rule: rule.platform not in preferred,
            )
            rules = rules[: min(len(rules), self.max_search_requests)]
            initial_phrases = phrases
            initial_professional_phrase = professional_phrase
            if plan is not None and plan.query_variants:
                initial_phrases = semantic_search_terms(
                    plan.query_variants[0],
                    normalized(search_place or ""),
                )
                initial_professional_phrase = initial_phrases
            tasks = [
                asyncio.create_task(
                    self.search_platform(
                        rule,
                        initial_phrases,
                        intent,
                        initial_professional_phrase,
                        trace,
                    )
                )
                for rule in rules
            ]
            try:
                done, _ = await asyncio.wait(tasks, timeout=11)
                results = [task.result() for task in tasks if task in done]
            finally:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            available = [result for result in results if result is not None]
            logger.info(
                "discovery_coverage available=%s total=%s", len(available), len(tasks)
            )
            ranked = [profile for result in available for profile in result]
            if plan is not None and trace is not None:
                trace.search_rounds.append({
                    "round": 1,
                    "strategies": plan.strategies,
                    "queries": list(dict.fromkeys(
                        audit.query
                        for audit in trace.searches
                        if audit.round == 1
                    )),
                    "unique_before": 0,
                    "unique_after": len({
                        profile.url for _, profile in ranked
                    }),
                    "reason": plan.reason,
                })
            if not ranked:
                try:
                    async with asyncio.timeout_at(
                        min(deadline - 0.1, asyncio.get_running_loop().time() + 8)
                    ):
                        ranked = await self.fallback(intent, query, search_place, trace)
                except TimeoutError:
                    logger.info("discovery_fallback_budget_exhausted")
            if not available and not ranked:
                if trace is not None:
                    trace.final_stopping_reason = "all_primary_sources_failed"
                raise ProviderError("all_searches_failed")
            if plan is not None:
                target = min(plan.target_count, 20)
                if len(ranked) < target:
                    round_number = 2
                    reasons = (
                        f"initial_round_returned_{len(ranked)}_of_{target}"
                    )
                    if trace is not None:
                        trace.replanning_reasons.append(reasons)
                    strategy_queries = plan.query_variants[: plan.max_rounds]
                    adaptive_results = []
                    adaptive_queries = []
                    if "company_first" in plan.strategies and search_place:
                        for role_name in (
                            intent.profession,
                            "ceo",
                            "cto",
                            "founder",
                        ):
                            if not role_name:
                                continue
                            industry_name = intent.industry or intent.interest
                            if industry_name:
                                company_results = await self.leadership_search(
                                    intent,
                                    query,
                                    search_place,
                                    role_name,
                                    industry_name,
                                    trace,
                                )
                                adaptive_results.extend(company_results)
                    for variant in strategy_queries:
                        if len({profile.url for _, profile in ranked}) >= target:
                            break
                        for rule in rules[:2]:
                            query_variant = semantic_search_terms(
                                variant,
                                normalized(search_place or ""),
                            )
                            adaptive_queries.append(
                                f"{rule.platform}:{variant}"
                            )
                            try:
                                result = await asyncio.wait_for(
                                    self.search_platform(
                                        rule,
                                        query_variant,
                                        intent,
                                        query_variant,
                                        trace,
                                        round_number,
                                    ),
                                    timeout=max(
                                        1,
                                        deadline
                                        - asyncio.get_running_loop().time(),
                                    ),
                                )
                            except (TimeoutError, ProviderError):
                                continue
                            if result:
                                adaptive_results.extend(result)
                    for _, profile in adaptive_results:
                        if profile.url not in {
                            existing.url for _, existing in ranked
                        }:
                            ranked.append((1, profile))
                    if trace is not None:
                        trace.search_rounds.append({
                            "round": round_number,
                            "strategies": plan.strategies,
                            "queries": list(dict.fromkeys(adaptive_queries)),
                            "unique_before": len(
                                {profile.url for _, profile in ranked}
                            ) - len(
                                {profile.url for _, profile in adaptive_results}
                            ),
                            "unique_after": len(
                                {profile.url for _, profile in ranked}
                            ),
                            "reason": reasons,
                        })
            if ranked and self.relevance_evaluator is not None:
                ranked = await self.evaluate_ranked(
                    query, intent, ranked, trace
                )
            if ranked and self.contact_enrichment is not None:
                ranked = await self.enrich_ranked(ranked, trace)
            if ranked and asyncio.get_running_loop().time() < deadline - 2:
                try:
                    enrich_deadline = min(
                        deadline - 0.5, asyncio.get_running_loop().time() + 4
                    )
                    async with asyncio.timeout_at(enrich_deadline):
                        to_enrich = [
                            p
                            for _, p in ranked
                            if not p.business_contacts and p.platform != "LinkedIn"
                        ][:4]
                        if to_enrich:
                            enriched_results = await asyncio.gather(
                                *(
                                    self.enrich_candidate_contacts(p, trace)
                                    for p in to_enrich
                                ),
                                return_exceptions=True,
                            )
                            enriched_map = {
                                orig.url: res
                                for orig, res in zip(
                                    to_enrich, enriched_results, strict=False
                                )
                                if isinstance(res, Evidence) and res.business_contacts
                            }
                            if enriched_map:
                                ranked = [
                                    (score, enriched_map.get(p.url, p))
                                    for score, p in ranked
                                ]
                except (TimeoutError, asyncio.CancelledError):
                    logger.info("contact_enrichment_budget_exhausted")
            unified = consolidate(ranked, trace)
            if trace is not None:
                trace.deduplicated = len(ranked) - len(unified)
                trace.final = min(len(unified), 20)
                trace.duration_ms = round((perf_counter() - started) * 1000)
                trace.provider_request_usage = len(trace.searches) + sum(
                    int(item.get("search_requests", 0))
                    + int(item.get("scrape_requests", 0))
                    + int(item.get("llm_calls", 0))
                    for item in trace.contact_enrichment
                )
                if len(unified) >= getattr(plan, "target_count", 20):
                    trace.final_stopping_reason = "target_count_reached"
                elif (
                    plan is not None
                    and len(trace.search_rounds) >= plan.max_rounds
                ):
                    trace.final_stopping_reason = "adaptive_round_budget_exhausted"
                elif asyncio.get_running_loop().time() >= deadline:
                    trace.final_stopping_reason = "discovery_deadline_exhausted"
                else:
                    trace.final_stopping_reason = "insufficient_new_results"
            return unified[:20]

    async def enrich_ranked(
        self,
        ranked: list[tuple[int, Evidence]],
        trace: DiscoveryTrace | None,
    ) -> list[tuple[int, Evidence]]:
        limit = self.contact_enrichment.max_enrichment_candidates
        selected = ranked[:limit]
        outcomes = await asyncio.gather(
            *(
                self.contact_enrichment.enrich(candidate)
                for _, candidate in selected
            ),
            return_exceptions=True,
        )
        updated: dict[str, Evidence] = {}
        for (_score, candidate), outcome in zip(
            selected, outcomes, strict=False
        ):
            if isinstance(outcome, BaseException):
                if trace is not None:
                    trace.contact_enrichment.append({
                        "candidate_id": candidate.url,
                        "contacts": [],
                        "search_requests": 0,
                        "scrape_requests": 0,
                        "llm_calls": 0,
                        "errors": [type(outcome).__name__],
                    })
                continue
            new_contacts: list[SocialLink] = []
            for contact in outcome.contacts:
                try:
                    if contact.contact_type == "email":
                        link = SocialLink(
                            platform="Email",
                            link=f"mailto:{contact.contact_value}",
                        )
                    elif contact.contact_type == "phone":
                        link = SocialLink(
                            platform="Phone",
                            link=f"tel:{contact.contact_value}",
                        )
                    elif contact.contact_type == "whatsapp":
                        link = SocialLink(
                            platform="WhatsApp",
                            link=contact.contact_value,
                        )
                    else:
                        continue
                    new_contacts.append(link)
                except ValidationError:
                    continue
            merged = tuple({
                (link.platform, link.link): link
                for link in (*candidate.business_contacts, *new_contacts)
            }.values())
            updated[candidate.url] = replace(
                candidate,
                business_contacts=merged,
            )
            if trace is not None:
                trace.contact_enrichment.append({
                    "candidate_id": candidate.url,
                    "contacts": [
                        contact.model_dump(mode="json")
                        for contact in outcome.contacts
                    ],
                    "search_requests": outcome.search_requests,
                    "scrape_requests": outcome.scrape_requests,
                    "llm_calls": outcome.llm_calls,
                    "errors": list(outcome.errors),
                    "providers": list(outcome.providers),
                })
        return [
            (score, updated.get(candidate.url, candidate))
            for score, candidate in ranked
        ]

    async def evaluate_ranked(
        self,
        query: str,
        intent: Intent,
        ranked: list[tuple[int, Evidence]],
        trace: DiscoveryTrace | None,
    ) -> list[tuple[int, Evidence]]:
        try:
            evaluations = await self.relevance_evaluator.evaluate(
                query, intent, ranked
            )
        except (ProviderError, TimeoutError) as exc:
            if trace is not None:
                trace.relevance_evaluator_error = (
                    "timeout"
                    if isinstance(exc, TimeoutError)
                    else str(exc)
                )
            logger.warning("relevance_evaluation_failed reason=%s", exc)
            for _score, candidate in ranked:
                reason, deterministic_score = score_evidence(intent, candidate)
                if deterministic_score > 0 and location_matches(intent, candidate):
                    record = {
                        "candidate_id": candidate.url,
                        "decision": "needs_verification",
                        "accepted": False,
                        "entity_type": "unknown",
                        "reasons": [
                            "AI relevance validation timed out; deterministic evidence is insufficient for acceptance."
                        ],
                        "missing_or_uncertain": [
                            "Independent AI role, industry, and evidence verification"
                        ],
                        "match_explanation": "Potential match retained for bounded verification.",
                        "role_evidence": candidate.headline or candidate.topical_text,
                        "location_evidence": candidate.location,
                        "industry_evidence": candidate.topical_text,
                        "source_urls": list(dict.fromkeys([
                            candidate.hit.url,
                            *(item.url for item in candidate.corroboration),
                        ])),
                    }
                    if trace is not None:
                        trace.candidate_evaluations.append(record)
                        trace.needs_verification.append(record)
                else:
                    record = {
                        "candidate_id": candidate.url,
                        "decision": "rejected",
                        "accepted": False,
                        "entity_type": "unknown",
                        "reasons": [
                            f"Deterministic validation rejected candidate: {reason}."
                        ],
                        "missing_or_uncertain": [],
                        "match_explanation": "",
                        "role_evidence": candidate.headline or candidate.topical_text,
                        "location_evidence": candidate.location,
                        "industry_evidence": candidate.topical_text,
                        "source_urls": list(dict.fromkeys([
                            candidate.hit.url,
                            *(item.url for item in candidate.corroboration),
                        ])),
                    }
                    if trace is not None:
                        trace.candidate_evaluations.append(record)
            if trace is not None:
                trace.replanning_reasons.append(
                    "relevance_evaluator_timeout_or_failure"
                )
            return []

        filtered: list[tuple[int, Evidence]] = []
        selected_ids = {
            candidate.url
            for _, candidate in ranked[: self.relevance_evaluator.max_candidates]
        }
        for score, candidate in ranked:
            evaluation = evaluations.get(candidate.url)
            if candidate.url not in selected_ids:
                filtered.append((score, candidate))
                continue
            if evaluation is None:
                if trace is not None:
                    trace.candidate_evaluations.append({
                        "candidate_id": candidate.url,
                        "decision": "needs_verification",
                        "accepted": False,
                        "reasons": ["The evaluator did not return a result for this candidate."],
                        "missing_or_uncertain": ["AI relevance validation"],
                        "match_explanation": "Potential match retained for bounded verification.",
                    })
                    trace.needs_verification.append(
                        trace.candidate_evaluations[-1]
                    )
                continue
            record = evaluation.model_dump(mode="json")
            record["decision"] = evaluation.decision
            record["role_evidence"] = candidate.headline or candidate.topical_text
            record["location_evidence"] = candidate.location
            record["industry_evidence"] = candidate.topical_text
            record["source_urls"] = list(dict.fromkeys([
                candidate.hit.url,
                *(item.url for item in candidate.corroboration),
            ]))
            if trace is not None:
                trace.candidate_evaluations.append(record)
                if evaluation.decision == "needs_verification":
                    trace.needs_verification.append(record)
            if not candidate.location:
                record["decision"] = "needs_verification"
                record["accepted"] = False
                record["reasons"] = [
                    "Professional evidence is present, but location evidence was not independently verified."
                ]
                record["missing_or_uncertain"] = ["Verified geographic location"]
                if trace is not None:
                    trace.needs_verification.append(record)
                continue
            if not location_matches(intent, candidate):
                record["decision"] = "rejected"
                record["accepted"] = False
                record["reasons"] = [
                    "Observed location is inconsistent with the requested geographic scope."
                ]
                if trace is not None:
                    trace.candidate_evaluations[-1] = record
                continue
            if evaluation.accepted or evaluation.decision == "needs_verification":
                filtered.append((score, candidate))
        return filtered

    async def enrich_candidate_contacts(
        self, candidate: Evidence, trace: DiscoveryTrace | None
    ) -> Evidence:
        if candidate.business_contacts or candidate.platform == "LinkedIn":
            return candidate
        clean_url = (
            candidate.url.removeprefix("https://")
            .removeprefix("http://")
            .removeprefix("www.")
            .rstrip("/")
        )
        query = f"site:{clean_url} (email OR contact OR inquiries OR whatsapp OR phone)"
        hits, audit = await self.audited_search(
            query, f"{candidate.platform} contact evidence", trace
        )
        if not hits:
            return candidate
        rule = next(
            (r for r in PROFILE_RULES if r.platform == candidate.platform), None
        )
        contacts: list[SocialLink] = []
        for hit in hits:
            canonical = rule.canonical_url(hit.url) if rule else None
            is_own_account = False
            if canonical == candidate.url:
                is_own_account = True
            elif rule:
                try:
                    parts = urlsplit(hit.url)
                    if (
                        parts.netloc.lower() in rule.aliases
                        and hit.url.startswith(candidate.url.rstrip("/") + "/")
                    ):
                        is_own_account = True
                except ValueError:
                    pass
            if is_own_account:
                contacts.extend(
                    extract_contacts_from_snippet(f"{hit.title}. {hit.snippet}")
                )
        if contacts:
            audit.enriched += 1
            unique_contacts = tuple(
                {(c.platform, c.link): c for c in contacts}.values()
            )
            return replace(candidate, business_contacts=unique_contacts)
        return candidate

    async def audited_search(
        self, query: str, label: str, trace: DiscoveryTrace | None
    ) -> tuple[tuple[SearchHit, ...], SearchTrace]:
        audit = SearchTrace(
            label,
            query,
            provider=getattr(self.search, "provider", ""),
        )
        if trace is not None:
            trace.searches.append(audit)
        try:
            hits = await self.search.search(query)
        except ProviderError as exc:
            audit.error = str(exc)
            audit.provider_status = getattr(exc, "status_code", None)
            audit.provider_category = getattr(exc, "category", "provider_error")
            return (), audit
        except asyncio.CancelledError:
            audit.error = "budget"
            raise
        audit.raw = self.search.raw_count(query)
        audit.normalized = len(hits)
        return hits, audit

    async def fallback(
        self,
        intent: Intent,
        original: str,
        place: str | None,
        trace: DiscoveryTrace | None,
    ) -> list[tuple[int, Evidence]]:
        if not place:
            return []
        roles = terms(original) & terms(
            f"{intent.profession or ''} {intent.audience or ''}"
        )
        role = next(
            (
                item
                for item in (
                    "owner", "founder", "cofounder", "ceo", "cto", "cfo",
                    "cio", "cmo", "coo", "president", "director", "head",
                    "recruiter", "executive",
                )
                if item in roles
            ),
            None,
        )
        if role and intent.target_type == "individual":
            industry = normalized(intent.industry or "") or " ".join(
                word
                for word in normalized(intent.audience or "").split()
                if (terms(word) - {role}) & terms(original)
            )
            if industry:
                return await self.leadership_search(
                    intent, original, place, role, industry, trace
                )
        if intent.target_type == "business" and intent.industry:
            return await self.business_search(intent, place, trace)
        if intent.interest and not intent.profession and not intent.industry:
            return await self.community_search(intent, place, trace)
        return []

    async def business_search(
        self, intent: Intent, place: str, trace: DiscoveryTrace | None
    ) -> list[tuple[int, Evidence]]:
        industry = normalized(intent.industry or "")
        query = f'"{industry}" "{normalized(place)}" company official website about'
        hits, audit = await self.audited_search(query, "Business evidence", trace)
        rule = next(rule for rule in PROFILE_RULES if rule.platform == "LinkedIn")
        for hit in hits:
            identity = official_organization(hit)
            if identity is None or not terms(industry) <= terms(
                f"{hit.title} {hit.snippet}"
            ):
                audit.relevance += 1
                audit.candidate_decisions.append({
                    "source_url": hit.url,
                    "name": hit.title,
                    "stage": "business_entity",
                    "decision": "rejected",
                    "reason": "The result was not a verifiable official organization for the requested industry.",
                })
                continue
            organization, host = identity
            audit.extracted += 1
            profiles, check = await self.audited_search(
                f'site:linkedin.com/company/ "{normalized(organization)}" "{host}"',
                "Business verification",
                trace,
            )
            verified = {}
            for candidate in profiles:
                check.valid_urls += bool(rule.canonical_url(candidate.url))
                profile = extract_profile(rule, candidate)
                if profile is None:
                    continue
                check.extracted += 1
                if (
                    "/company/" not in profile.url
                    or normalized(profile.name) != normalized(organization)
                    or not website_reference(candidate.snippet, host)
                ):
                    check.relevance += 1
                    continue
                if not location_matches(intent, profile):
                    check.location += 1
                    continue
                verified[profile.url] = profile
            if len(verified) != 1:
                return []
            profile = next(iter(verified.values()))
            check.enriched += 1
            contact_hits, _ = await self.audited_search(
                f"site:{host} contact business email telephone whatsapp",
                "Business contact evidence",
                trace,
            )
            supported = [
                (source, organization_contacts(source, organization, host))
                for source in contact_hits
            ]
            contact_sources = tuple(source for source, links in supported if links)
            contacts = tuple(link for _, links in supported for link in links)
            return [
                (
                    8,
                    replace(
                        profile,
                        corroboration=(hit, *contact_sources),
                        business_contacts=contacts,
                    ),
                )
            ]
        return []

    async def leadership_search(
        self,
        intent: Intent,
        original: str,
        place: str,
        role: str,
        industry: str,
        trace: DiscoveryTrace | None,
    ) -> list[tuple[int, Evidence]]:
        if f" {industry} agency " in f" {normalized(original)} ":
            industry += " agency"
        lookup = f'"{industry}" "{role}" "{normalized(place)}" (leadership OR about OR interview)'
        hits, audit = await self.audited_search(lookup, "Business evidence", trace)
        claims: dict[tuple[str, str], list[LeadershipEvidence]] = {}
        for hit in hits:
            claim_count = 0
            for claim in leadership_evidence(
                hit, role=role, industry=industry, city=place
            ):
                claim_count += 1
                key = (normalized(claim.name), normalized(claim.organization))
                claims.setdefault(key, []).append(claim)
            if claim_count == 0:
                audit.candidate_decisions.append({
                    "source_url": hit.url,
                    "name": hit.title,
                    "stage": "business_evidence",
                    "decision": "rejected",
                    "reason": (
                        "Relevant business evidence did not contain a safely "
                        "extractable named individual with current role and location."
                    ),
                })
        audit.extracted = len(claims)
        audit.relevance = len(hits) - min(
            len(hits), len({claim.hit for group in claims.values() for claim in group})
        )
        rule = next(rule for rule in PROFILE_RULES if rule.platform == "LinkedIn")

        async def verify(
            group: list[LeadershipEvidence],
        ) -> tuple[int, Evidence] | None:
            claim = group[0]
            query = (
                f'site:{rule.search_site}/in/ "{normalized(claim.name)}" '
                f'"{normalized(claim.organization)}"'
            )
            profiles, confirmation = await self.audited_search(
                query, "Leadership verification", trace
            )
            verified: dict[str, tuple[int, Evidence]] = {}
            for hit in profiles:
                confirmation.valid_urls += bool(rule.canonical_url(hit.url))
                profile = extract_profile(rule, hit)
                if profile is None:
                    continue
                confirmation.extracted += 1
                temporal_role = re.search(
                    r"\b(?:former|ex[- ]?|previous|past|prior)\s+(?:co[- ]?)?(?:owner|founder|"
                    + re.escape(claim.role)
                    + r")\b",
                    profile.headline,
                    re.I,
                )
                score_reason, score_val = score_evidence(intent, profile)
                if (
                    normalized(profile.name) != normalized(claim.name)
                    or normalized(profile.name) == normalized(claim.organization)
                    or not organization_matches(claim.organization, profile.headline)
                    or temporal_role
                    or score_reason == "relevance"
                ):
                    confirmation.relevance += 1
                    continue
                # Keep the profile's observed location. An organization's office
                # or venue location does not resolve the individual's location.
                if not location_matches(intent, profile):
                    confirmation.location += 1
                    continue
                verified[profile.url] = (
                    8,
                    replace(
                        profile,
                        corroboration=tuple(dict.fromkeys(item.hit for item in group)),
                    ),
                )
            if len(verified) == 1:
                confirmation.enriched += 1
                return next(iter(verified.values()))
            if verified:
                confirmation.relevance += len(verified)
            return None

        groups = []
        for group in claims.values():
            official = any(
                normalized(identity[0]) == normalized(claim.organization)
                for claim in group
                if (identity := official_organization(claim.hit)) is not None
            )
            domains = {
                ".".join(host.split(".")[-2:])
                for claim in group
                if (host := web_host(claim.hit.url))
            }
            if official or len(domains) >= 2:
                groups.append(group)
            else:
                audit.relevance += 1
        checks = await asyncio.gather(*(verify(group) for group in groups[:2]))
        return [check for check in checks if check is not None]

    async def community_search(
        self, intent: Intent, place: str, trace: DiscoveryTrace | None
    ) -> list[tuple[int, Evidence]]:
        query = f'"{normalized(intent.interest or "")}" "{normalized(place)}" (club OR community OR creator)'
        hits, audit = await self.audited_search(query, "Community evidence", trace)
        ranked = []
        for hit in hits:
            for rule in PROFILE_RULES:
                if not rule.canonical_url(hit.url):
                    continue
                audit.valid_urls += 1
                profile = extract_profile(rule, hit)
                if profile is None:
                    break
                audit.extracted += 1
                reason, score = score_evidence(intent, profile)
                if score:
                    ranked.append((score, profile))
                    audit.accepted += 1
                elif reason == "audience":
                    audit.audience += 1
                elif reason == "location":
                    audit.location += 1
                else:
                    audit.relevance += 1
                break
        return ranked

    async def search_platform(
        self,
        rule: ProfileRule,
        phrases: str,
        intent: Intent,
        professional_phrase: str,
        trace: DiscoveryTrace | None,
        round_number: int = 1,
    ) -> list[tuple[int, Evidence]] | None:
        scope = rule.search_site
        suffix = ""
        if rule.platform == "LinkedIn":
            scope += "/company/" if intent.target_type == "business" else "/in/"
        elif rule.platform in {"Threads", "YouTube"}:
            scope += "/@"
        elif rule.platform == "X":
            suffix = " -inurl:status -inurl:statuses"
        elif rule.platform == "Instagram":
            suffix = " -inurl:p -inurl:reel -inurl:reels -inurl:stories"
        elif rule.platform == "Facebook":
            scope = "facebook.com/p/ OR site:facebook.com/people/"

        ranked = []
        completed = False
        missing: dict[str, Evidence] = {}
        scope_deadline = asyncio.get_running_loop().time() + 10
        social_platforms = {"YouTube", "Instagram", "Facebook"}
        selected_variant = (
            phrases if rule.platform in social_platforms else (professional_phrase or phrases)
        )
        for variant in (selected_variant,):
            query = f"site:{scope} {variant}{suffix}"
            audit = SearchTrace(
                rule.platform,
                query,
                provider=getattr(self.search, "provider", ""),
                round=round_number,
            )
            if trace is not None:
                trace.searches.append(audit)
            try:
                async with asyncio.timeout_at(scope_deadline):
                    hits = await self.search.search(query)
            except TimeoutError:
                audit.error = "scope_budget"
                break
            except ProviderError as exc:
                audit.error = str(exc)
                audit.provider_status = getattr(exc, "status_code", None)
                audit.provider_category = getattr(exc, "category", "provider_error")
                logger.warning(
                    "search_failed platform=%s reason=%s", rule.platform, exc
                )
                continue
            except asyncio.CancelledError:
                audit.error = "budget"
                raise
            completed = True
            audit.raw = self.search.raw_count(query)
            audit.normalized = len(hits)
            for hit in hits:
                if not rule.canonical_url(hit.url):
                    audit.candidate_decisions.append({
                        "source_url": hit.url,
                        "name": hit.title,
                        "stage": "url_validation",
                        "decision": "rejected",
                        "reason": "URL does not match a supported canonical profile path.",
                    })
                    continue
                audit.valid_urls += 1
                profile = extract_profile(rule, hit)
                if profile is None:
                    audit.candidate_decisions.append({
                        "source_url": hit.url,
                        "name": hit.title,
                        "stage": "extraction",
                        "decision": "rejected",
                        "reason": "Profile identity or role evidence could not be extracted safely.",
                    })
                    continue
                audit.extracted += 1
                reason, score = score_evidence(intent, profile)
                if score:
                    audit.accepted += 1
                    audit.candidate_decisions.append({
                        "source_url": hit.url,
                        "name": profile.name,
                        "stage": "deterministic_relevance",
                        "decision": "needs_ai_verification",
                        "reason": "Deterministic role, entity, and location checks passed.",
                    })
                    ranked.append((score, profile))
                elif reason == "audience":
                    audit.audience += 1
                    audit.candidate_decisions.append({
                        "source_url": hit.url,
                        "name": profile.name,
                        "stage": "audience_role",
                        "decision": "rejected",
                        "reason": "Professional role or industry evidence did not match the requested audience.",
                    })
                elif reason == "location":
                    audit.location += 1
                    if not profile.location:
                        missing.setdefault(profile.url, profile)
                    audit.candidate_decisions.append({
                        "source_url": hit.url,
                        "name": profile.name,
                        "stage": "geographic_validation",
                        "decision": "needs_verification" if not profile.location else "rejected",
                        "reason": (
                            "Location evidence is missing and requires bounded verification."
                            if not profile.location
                            else "Observed location is inconsistent with the requested geography."
                        ),
                    })
                else:
                    audit.relevance += 1
                    audit.candidate_decisions.append({
                        "source_url": hit.url,
                        "name": profile.name,
                        "stage": "entity_or_relevance",
                        "decision": "rejected",
                        "reason": "Candidate was disqualified as an unsupported entity or unrelated profile.",
                    })
            if ranked:
                break
        if not completed:
            return None
        if not ranked and missing:
            try:
                async with asyncio.timeout_at(scope_deadline):
                    checks = await asyncio.gather(
                        *(
                            self.verify_location(rule, intent, p, trace)
                            for p in list(missing.values())[:2]
                        )
                    )
                    ranked.extend(check for check in checks if check is not None)
                    accepted_urls = {
                        evidence.url
                        for check in checks
                        if check is not None
                        for _, evidence in [check]
                    }
                    for candidate in missing.values():
                        if candidate.url not in accepted_urls:
                            audit.candidate_decisions.append({
                                "source_url": candidate.url,
                                "name": candidate.name,
                                "stage": "location_verification",
                                "decision": "needs_verification",
                                "reason": "Missing location evidence was not confirmed within the bounded verification queue.",
                            })
            except TimeoutError:
                logger.info("location_verification_budget platform=%s", rule.platform)
        return ranked

    async def verify_location(
        self,
        rule: ProfileRule,
        intent: Intent,
        candidate: Evidence,
        trace: DiscoveryTrace | None,
    ) -> tuple[int, Evidence] | None:
        # Request a second excerpt for the same canonical account. Search hits and
        # excerpts never select a server-side network destination.
        place = intent.location.city or intent.location.state or intent.location.country
        scope = rule.search_site
        if rule.platform == "LinkedIn":
            scope += "/in/"
        elif rule.platform in {"Threads", "YouTube"}:
            scope += "/@"
        query = f'site:{scope} "{normalized(candidate.name)}"'
        if place:
            query += f' "{normalized(place)}"'
        query += " location"
        audit = SearchTrace(
            rule.platform,
            query,
            provider=getattr(self.search, "provider", ""),
        )
        if trace is not None:
            trace.searches.append(audit)
        try:
            hits = await self.search.search(query)
        except ProviderError as exc:
            audit.error = str(exc)
            audit.provider_status = getattr(exc, "status_code", None)
            audit.provider_category = getattr(exc, "category", "provider_error")
            return None
        audit.raw = self.search.raw_count(query)
        audit.normalized = len(hits)
        observed: dict[str, Evidence] = {}
        for hit in hits:
            canonical = rule.canonical_url(hit.url)
            if canonical:
                audit.valid_urls += 1
            if canonical != candidate.url:
                continue
            evidence = extract_profile(rule, hit)
            if evidence is None:
                continue
            audit.extracted += 1
            if (
                normalized(evidence.name) != normalized(candidate.name)
                or not evidence.location
            ):
                continue
            if "working on opening" in normalized(hit.snippet) and "owner" in terms(
                f"{intent.audience or ''} {intent.profession or ''}"
            ):
                return None
            observed.setdefault(normalized(evidence.location), evidence)
        if len(observed) != 1:
            return None
        location_evidence = next(iter(observed.values()))
        merged_contacts = tuple(
            {
                (c.platform, c.link): c
                for c in (
                    *candidate.business_contacts,
                    *location_evidence.business_contacts,
                )
            }.values()
        )
        enriched = replace(
            candidate,
            location=location_evidence.location,
            corroboration=(*candidate.corroboration, location_evidence.hit),
            business_contacts=merged_contacts,
        )
        if score := relevance(intent, enriched):
            audit.enriched += 1
            return score, enriched
        audit.location += 1
        return None
