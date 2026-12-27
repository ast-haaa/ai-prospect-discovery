import re
from urllib.parse import urlsplit

from app.platforms.profiles import PROFILE_RULES
from app.schemas import Prospect, SocialLink
from app.services.profile_extractor import Evidence
from app.services.relevance_service import normalized

OWN_LINK = re.compile(
    r"(?:^|[·|;\n])\s*(?:my|our)\s+(?:linkedin|x|twitter|youtube|instagram|facebook|threads)"
    r"\s*:\s*(https://[^\s·|;<>]+)",
    re.IGNORECASE,
)
CROSS_PLATFORM_URL = re.compile(
    r"https?://(?:www\.)?(?:"
    r"linkedin\.com/(?:in|company)/[A-Za-z0-9_-]+"
    r"|x\.com/[A-Za-z0-9_]+"
    r"|twitter\.com/[A-Za-z0-9_]+"
    r"|instagram\.com/[A-Za-z0-9_.]+"
    r"|threads\.net/@[A-Za-z0-9_.]+"
    r"|youtube\.com/@[\w.-]+"
    r"|facebook\.com/[A-Za-z0-9.]+"
    r")",
    re.IGNORECASE,
)


def explicit_links(profile: Evidence) -> set[str]:
    links = set()
    text = f"{profile.hit.snippet} {profile.topical_text}"
    for raw in OWN_LINK.findall(text):
        for rule in PROFILE_RULES:
            if canonical := rule.canonical_url(raw):
                links.add(canonical)
    for raw in CROSS_PLATFORM_URL.findall(text):
        for rule in PROFILE_RULES:
            if canonical := rule.canonical_url(raw):
                links.add(canonical)
    return links


def evidence_hosts(profile: Evidence) -> set[str]:
    hosts = set()
    for hit in (profile.hit, *profile.corroboration):
        try:
            host = urlsplit(hit.url).hostname
        except ValueError:
            continue
        if host:
            hosts.add(host.lower().removeprefix("www."))
    return hosts


def consolidate(
    ranked: list[tuple[int, Evidence]],
    trace=None,
) -> list[Prospect]:
    exact: dict[str, Evidence] = {}
    for _, profile in sorted(ranked, key=lambda item: -item[0]):
        exact.setdefault(profile.url, profile)
    references = {url: explicit_links(profile) for url, profile in exact.items()}
    seen: set[str] = set()
    prospects = []
    for profile in exact.values():
        if profile.url in seen:
            continue
        group = [profile]
        for other_url in sorted(references[profile.url]):
            other = exact.get(other_url)
            if (
                other is None
                or other_url in seen
                or other.platform in {p.platform for p in group}
            ):
                continue
            if normalized(other.name) != normalized(profile.name):
                continue
            if normalized(other.location) != normalized(profile.location):
                if trace is not None:
                    trace.identity_decisions.append({
                        "identity_a": profile.url,
                        "identity_b": other.url,
                        "decision": "separate",
                        "reason": "Conflicting or inconsistent location evidence.",
                    })
                continue
            role_text_a = normalized(f"{profile.headline} {profile.topical_text}")
            role_text_b = normalized(f"{other.headline} {other.topical_text}")
            roles = ("founder", "owner", "ceo", "director", "partner", "photographer")
            conflicting_roles = {
                role for role in roles
                if (
                    (" " + role + " ") in f" {role_text_a} "
                    and role not in role_text_b
                )
                or (
                    (" " + role + " ") in f" {role_text_b} "
                    and role not in role_text_a
                )
            }
            temporal_a = re.search(
                r"\b(?:former|previous|past|ex[- ]?)\b", role_text_a
            )
            temporal_b = re.search(
                r"\b(?:former|previous|past|ex[- ]?)\b", role_text_b
            )
            if bool(temporal_a) != bool(temporal_b):
                conflicting_roles.add("temporal_role")
            if conflicting_roles:
                if trace is not None:
                    trace.identity_decisions.append({
                        "identity_a": profile.url,
                        "identity_b": other.url,
                        "decision": "separate",
                        "reason": "Conflicting professional role evidence.",
                    })
                continue
            reciprocal = all(
                member.url in references[other.url]
                and other.url in references[member.url]
                for member in group
            )
            shared_official_host = bool(
                evidence_hosts(profile) & evidence_hosts(other)
                - {"linkedin.com", "x.com", "twitter.com", "instagram.com",
                   "threads.net", "youtube.com", "facebook.com"}
            )
            if reciprocal or shared_official_host:
                group.append(other)
                if trace is not None:
                    trace.identity_decisions.append({
                        "identity_a": profile.url,
                        "identity_b": other.url,
                        "decision": "merged",
                        "reason": (
                            "Reciprocal cross-platform profile links"
                            if reciprocal
                            else "Matching official website evidence"
                        ) + " plus matching name, location, and compatible role evidence.",
                    })
        seen.update(member.url for member in group)
        prospects.append(
            Prospect(
                name=profile.name,
                location=profile.location,
                social_link=[
                    SocialLink(platform=member.platform, link=member.url)
                    for member in group
                ]
                + list(
                    {
                        (link.platform, link.link): link
                        for member in group
                        for link in member.business_contacts
                    }.values()
                ),
            )
        )
    return prospects
