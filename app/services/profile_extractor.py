import re
from dataclasses import dataclass
from unicodedata import category

from pydantic import ValidationError

from app.platforms.profiles import ProfileRule
from app.schemas import Platform, SocialLink
from app.services.search_service import SearchHit

LOCATION = re.compile(
    r"(?:^|[·|;\n.!?]\s*)(?:location\s*:\s*|الموقع\s*:\s*|based in\s+|located in\s+|living in\s+|from\s+)"
    r"([^·|;\n!?]{2,120}?)(?=\s+[·|;]|[!?\n]|\.(?:\s|$)|$)",
    re.IGNORECASE,
)
NAME_SUFFIX = re.compile(r"\s+(?:[-–—|·•])\s+")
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


PLATFORM_DOMAINS = {
    "x.com", "twitter.com", "instagram.com", "facebook.com", "threads.net",
    "youtube.com", "google.com", "linkedin.com", "meta.com", "apple.com",
}
GENERIC_LOCAL_PARTS = {
    "support", "help", "info", "contact", "admin", "privacy", "terms",
    "service", "billing", "press", "media", "jobs", "careers", "marketing", "sales",
}


def extract_contacts_from_snippet(snippet: str) -> tuple[SocialLink, ...]:
    links: list[SocialLink] = []
    # Public Email
    for m in re.finditer(
        r"(?:^|[\s:;•·|,/(])(?:contact|email|inquiries|enquiries|mgmt|booking|bookings|📧|✉️)\s*[:\s-]?\s*([A-Za-z0-9_.+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9-.]+)\b",
        snippet,
        re.I,
    ):
        email = m.group(1).rstrip(".")
        if not email.endswith((".png", ".jpg", ".jpeg", ".webp")):
            local_part, _, domain = email.partition("@")
            domain_lower = domain.lower()
            local_lower = local_part.lower()
            if domain_lower not in PLATFORM_DOMAINS and local_lower not in GENERIC_LOCAL_PARTS:
                try:
                    links.append(SocialLink(platform="Email", link=f"mailto:{email}"))
                except ValidationError:
                    pass
    # Public Phone
    for m in re.finditer(
        r"(?:^|[\s:;•·|,/(])(?:personal|direct|mobile|cell|phone|tel|call|telephone|📞|📱)\s*[:\s-]?\s*(\+[1-9][0-9]{7,14})\b",
        snippet,
        re.I,
    ):
        phone = m.group(1)
        try:
            links.append(SocialLink(platform="Phone", link=f"tel:{phone}"))
        except ValidationError:
            pass
    # Public WhatsApp
    for m in re.finditer(
        r"(?:^|[\s:;•·|,/(])(?:whatsapp|wa\.me|wa|💬)\s*[:\s-]?\s*(?:https?:\/\/)?(?:wa\.me\/|api\.whatsapp\.com\/send\?phone=)?\+?([1-9][0-9]{7,14})\b",
        snippet,
        re.I,
    ):
        wa = m.group(1)
        try:
            links.append(SocialLink(platform="WhatsApp", link=f"https://wa.me/{wa}"))
        except ValidationError:
            pass
    return tuple(links)


def extract_profile(rule: ProfileRule, hit: SearchHit) -> Evidence | None:
    url = rule.canonical_url(hit.url)
    if not url:
        return None

    raw_title = hit.title.translate(INDEX_FORMATTING)
    # Strip platform suffixes from titles
    clean_title = re.sub(r"\s*(?:/|on)\s*(?:X|Twitter).*$", "", raw_title, flags=re.I)
    clean_title = re.sub(
        r"\s*[•|·–—-]\s*(?:Instagram photos and videos|YouTube|Facebook|Threads|LinkedIn).*$",
        "",
        clean_title,
        flags=re.I,
    )
    title_items = NAME_SUFFIX.split(clean_title, maxsplit=1)
    name = title_items[0].strip()
    name = re.sub(r"\s*\(@[\w.]+\)$", "", name).strip()
    name = "".join(
        char for char in name if category(char)[0] in "LMN" or char in " .,'’&-()"
    ).strip(" .,'’&-()")

    headline = title_items[1].strip() if len(title_items) > 1 else ""

    # Reconcile social titles formatted as "<handle> - <Full Name>" vs "<Full Name> - <Headline>"
    if headline:
        handle_like = " " not in name and (
            url.rstrip("/").split("/")[-1].lower() == name.lower() or name.islower()
        )
        name_words = headline.split()
        is_human_name = (
            2 <= len(name_words) <= 4
            and all(
                (w[0].isupper() and w.isalpha()) or w.lower() in {"van", "von", "de", "der", "di", "da"}
                for w in name_words
            )
            and not any(
                w.lower() in {
                    "founder", "owner", "ceo", "director", "investor", "agency",
                    "solutions", "engineer", "designer", "consultant", "ratings",
                    "technologies", "software", "capital", "ventures", "services",
                }
                for w in name_words
            )
        )
        if handle_like and is_human_name:
            name = headline
            headline = ""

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
        "sign up",
    }:
        return None

    snippet = hit.snippet.translate(INDEX_FORMATTING)
    bio_text = snippet
    if rule.platform == "Threads":
        bio_text = re.sub(
            r"^.*?Followers\s*•\s*\d+\s+Threads\s*•\s*", "", bio_text, flags=re.I
        )

    location = LOCATION.search(bio_text)
    if location is None:
        pin_match = re.search(r"📍\s*([^·|;•\n!?]{2,60})", bio_text)
        if pin_match:
            location = pin_match
    if location is None and rule.platform == "LinkedIn":
        candidates = [
            match
            for pattern in (LINKEDIN_LOCATION, LINKEDIN_ARABIC_LOCATION)
            for match in pattern.finditer(bio_text)
        ]
        if len(candidates) == 1:
            location = candidates[0]
    if location is None:
        city_match = re.search(
            r"\b(London|New York(?: City)?|NYC|Dubai|Washington(?:\s*DC)?|Ahmedabad)\b(?:\s*[,/·|]\s*([A-Za-z ]{2,30}))?",
            bio_text,
            re.I,
        )
        if city_match:
            location = city_match

    observed = ""
    if location:
        val = location.group(1).strip(" .").replace("،", ",")
        if location.lastindex and location.lastindex >= 2 and location.group(2):
            val = f"{val}, {location.group(2).strip(' .')}"
        observed = val

    if any(category(char)[0] == "C" for char in observed):
        observed = ""

    topical_text = " ".join(filter(None, [headline, bio_text]))
    contacts = extract_contacts_from_snippet(bio_text)
    return Evidence(
        name=name,
        location=observed,
        platform=rule.platform,
        url=url,
        hit=hit,
        topical_text=topical_text,
        headline=headline,
        business_contacts=contacts,
    )
