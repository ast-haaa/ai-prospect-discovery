import re
from dataclasses import dataclass
from unicodedata import category

from app.platforms.profiles import ProfileRule
from app.schemas import Platform, SocialLink
from app.services.search_service import SearchHit

LOCATION = re.compile(
    r"(?:^|[·|;\n.!?]\s*)(?:location\s*:\s*|الموقع\s*:\s*|based in\s+|located in\s+)"
    r"([^·|;\n!?]{2,120}?)(?=\s+[·|;]|[!?\n]|\.(?:\s|$)|$)",
    re.IGNORECASE,
)
NAME_SUFFIX = re.compile(r"\s+(?:[-–—|·])\s+")
LINKEDIN_LOCATION = re.compile(
    r"(?:^|\.\s+)([^\d.,;·|!?\n]{2,45}(?:,\s*[^\d.,;·|!?\n]{2,45}){1,2})"
    r"\.\s+(?:[\d,.]+[KM]?\+?\s+(?:followers?|connections?)\b|"
    r"see your (?:mutual|shared) connections\b|view mutual connections\b)",
    re.IGNORECASE,
)
LINKEDIN_ARABIC_LOCATION = re.compile(
    r"(?:^|\.\s+)([\u0600-\u06ff، ]{2,100})\.\s+[\d,.]+\+?\s+متابع"
)
INDEX_FORMATTING = str.maketrans("", "", "\u200b\u200e\u200f\u061c")


@dataclass(frozen=True)
class Evidence:
    name: str
    location: str
    platform: Platform
    url: str
    hit: SearchHit
    topical_text: str
    headline: str
    corroboration: tuple[SearchHit, ...] = ()
    business_contacts: tuple[SocialLink, ...] = ()


def extract_profile(rule: ProfileRule, hit: SearchHit) -> Evidence | None:
    url = rule.canonical_url(hit.url)
    if not url:
        return None
    title_items = NAME_SUFFIX.split(hit.title.translate(INDEX_FORMATTING), maxsplit=1)
    name = title_items[0].strip()
    name = re.sub(r"\s*\(@[\w.]+\)$", "", name).strip()
    if not 2 <= len(name) <= 100 or not any(char.isalpha() for char in name):
        return None
    if any(category(char)[0] not in "LMN" and char not in " .,'’&-()" for char in name):
        return None
    if name.casefold() in {
        "linkedin",
        "instagram",
        "facebook",
        "threads",
        "youtube",
        "log in",
    }:
        return None
    snippet = hit.snippet.translate(INDEX_FORMATTING)
    location = LOCATION.search(snippet)
    if location is None and rule.platform == "LinkedIn":
        candidates = [
            match
            for pattern in (LINKEDIN_LOCATION, LINKEDIN_ARABIC_LOCATION)
            for match in pattern.finditer(snippet)
        ]
        if len(candidates) == 1:
            location = candidates[0]
    observed = location[1].strip(" .").replace("،", ",") if location else ""
    if any(category(char)[0] == "C" for char in observed):
        observed = ""
    headline = (
        title_items[1].removesuffix(" | LinkedIn") if len(title_items) > 1 else ""
    )
    topical_text = " ".join(
        [headline, snippet[: location.start()] if location else snippet]
    )
    return Evidence(name, observed, rule.platform, url, hit, topical_text, headline)
