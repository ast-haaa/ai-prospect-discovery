"""Bounded parsing of evidence supplied by the existing search provider."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from pydantic import ValidationError

from app.schemas import SocialLink
from app.services.relevance_service import matches_place, normalized, terms
from app.services.search_service import SearchHit

NAME = r"[A-Z][^\W\d_]+(?:[-'’][A-Z]?[^\W\d_]+)*(?:\s+[A-Z][^\W\d_]+(?:[-'’][A-Z]?[^\W\d_]+)*){1,3}"
ROLE = r"(?i:(?:co[- ]?)?(?:founder|owner))"
RELATION = re.compile(
    rf"(?<!\w)(?P<name>{NAME})\s*,\s*(?P<role>{ROLE})(?:\s*&\s*CEO)?\s+(?i:of|at)\s+"
    r"(?P<organization>[^.!?…·|,;]{2,75}?)(?=\s+(?:in|based in)\s|[.!?…·|,;]|$)"
)
FIRST_PARTY_ROLE = re.compile(
    rf"(?<!\w)(?P<name>{NAME})\s*[,–—]\s*(?P<role>{ROLE})(?=\s*[,.;·|]|$)"
)
UNSUITABLE_HOSTS = (
    "linkedin.com",
    "facebook.com",
    "instagram.com",
    "youtube.com",
    "youtu.be",
    "x.com",
    "twitter.com",
    "threads.net",
    "threads.com",
    "reddit.com",
    "google.com",
)


@dataclass(frozen=True)
class LeadershipEvidence:
    name: str
    role: str
    organization: str
    hit: SearchHit


def web_host(url: str) -> str | None:
    if len(url) > 2048 or any(char.isspace() for char in url) or "\\" in url:
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme != "https" or parts.netloc.lower() != host:
            return None
    except ValueError:
        return None
    if not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,63}", host):
        return None
    if any(
        host == domain or host.endswith(f".{domain}") for domain in UNSUITABLE_HOSTS
    ):
        return None
    return host.removeprefix("www.")


def organization_matches(organization: str, text: str) -> bool:
    label = normalized(organization)
    return len(label) >= 4 and f" {label} " in f" {normalized(text)} "


def website_reference(snippet: str, host: str) -> bool:
    for token in re.findall(r"\bwebsite\s*:\s*([^\s·<>]+)", snippet, re.I):
        address = token.rstrip(".,;")
        if "://" not in address:
            address = f"https://{address}"
        if web_host(address) == host:
            return True
    return False


def official_organization(hit: SearchHit) -> tuple[str, str] | None:
    host = web_host(hit.url)
    if not host:
        return None
    path = urlsplit(hit.url).path
    if not re.fullmatch(r"/?(?:(?:about(?:-us)?|team|leadership)/?)?", path):
        return None
    title = re.split(r"\s+[|–—]\s+|\s+-\s+", hit.title, maxsplit=1)[0]
    organization = re.sub(r"(?i)^(?:about|meet the team at)\s+", "", title).strip()
    label = normalized(organization).replace(" ", "")
    if len(label) >= 5 and any(
        part.replace("-", "") == label for part in host.split(".")[:-1]
    ):
        return organization, host
    return None


def organization_contacts(
    hit: SearchHit, organization: str, host: str
) -> tuple[SocialLink, ...]:
    path = urlsplit(hit.url).path
    if (
        web_host(hit.url) != host
        or not re.search(r"/(?:contact(?:-us)?|get-in-touch)(?:\.html)?/?$", path)
        or not organization_matches(organization, hit.title)
    ):
        return ()
    links: list[SocialLink] = []
    # Email
    email_match = re.search(
        rf"\b(?:business email|contact email|general enquiries|reservations email|email|e-mail|contact)\s*[:\s-]\s*"
        rf"((?:info|contact|hello|office|sales|reservations|support|enquiries|inquiries)@{re.escape(host)})(?![\w.-])",
        hit.snippet,
        re.I,
    )
    if email_match:
        try:
            links.append(SocialLink(platform="Email", link=f"mailto:{email_match.group(1)}"))
        except ValidationError:
            pass
    # Phone
    phone_match = re.search(
        r"\b(?:business phone|office phone|reservations phone|phone|tel|telephone)\s*[:\s-]\s*"
        r"(\+?[0-9\s().-]{7,20}[0-9])(?=\s*[.·;|!?\n]|\s+[A-Za-z]|$)",
        hit.snippet,
        re.I,
    )
    if phone_match:
        digits = re.sub(r"[^\d+]", "", phone_match.group(1).strip())
        if digits.startswith("00"):
            digits = "+" + digits[2:]
        elif not digits.startswith("+"):
            if len(digits) == 10:
                digits = "+1" + digits
            elif len(digits) == 11 and digits.startswith("1"):
                digits = "+" + digits
        if re.fullmatch(r"\+[1-9][0-9]{7,14}", digits):
            try:
                links.append(SocialLink(platform="Phone", link=f"tel:{digits}"))
            except ValidationError:
                pass
    # WhatsApp
    wa_match = re.search(
        r"\b(?:business whatsapp|reservations whatsapp|whatsapp|wa\.me)\s*[:\s-]?\s*"
        r"(?:https?:\/\/)?(?:wa\.me\/|api\.whatsapp\.com\/send\?phone=)?\+?([0-9\s().-]{7,20}[0-9])",
        hit.snippet,
        re.I,
    )
    if wa_match:
        wa_digits = re.sub(r"\D", "", wa_match.group(1))
        if wa_digits.startswith("00"):
            wa_digits = wa_digits[2:]
        if re.fullmatch(r"[1-9][0-9]{7,14}", wa_digits):
            try:
                links.append(SocialLink(platform="WhatsApp", link=f"https://wa.me/{wa_digits}"))
            except ValidationError:
                pass
    return tuple(links)


def leadership_evidence(
    hit: SearchHit, *, role: str, industry: str, city: str
) -> list[LeadershipEvidence]:
    host = web_host(hit.url)
    if not host:
        return []
    topic = f"{hit.title}. {hit.snippet}"
    if not terms(industry) <= terms(topic):
        return []
    # A mention of a city in an author's title, client list, or event is
    # insufficient. Require an explicit business-location phrase.
    local = re.compile(
        rf"\b(?:based in|located in|(?:agenc(?:y|ies)|restaurants?|compan(?:y|ies)|business(?:es)?|startups?) in)"
        rf"\s+{re.escape(normalized(city))}\b"
    )
    if not local.search(normalized(topic)):
        return []
    rows = []
    for match in RELATION.finditer(topic):
        if role not in terms(match["role"].replace("cofounder", "founder")):
            continue
        organization = match["organization"].strip()
        if terms(organization) - {
            "business",
            "company",
            "agency",
            "restaurant",
            "startup",
        }:
            rows.append(LeadershipEvidence(match["name"], role, organization, hit))
    # On an apparent official team/about page, the title must actually identify
    # the organization and its name must agree with the site's domain label.
    path = urlsplit(hit.url).path
    title = re.split(r"\s+[|–—]\s+|\s+-\s+", hit.title, maxsplit=1)[0]
    organization = re.sub(r"(?i)^(?:about|meet the team at)\s+", "", title).strip()
    label = normalized(organization).replace(" ", "")
    if (
        re.search(r"/(?:about(?:-us)?|team|leadership)(?:/|$)", path)
        and len(label) >= 5
        and any(part.replace("-", "") == label for part in host.split(".")[:-1])
        and matches_place(city, topic)
    ):
        rows.extend(
            LeadershipEvidence(match["name"], role, organization, hit)
            for match in FIRST_PARTY_ROLE.finditer(topic)
            if role in terms(match["role"].replace("cofounder", "founder"))
        )
    return list(dict.fromkeys(rows))
