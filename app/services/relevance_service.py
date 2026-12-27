import re
from unicodedata import category, normalize

from app.services.profile_extractor import Evidence
from app.services.query_service import Intent

ALIASES = (
    ("us", "usa", "united states", "united states of america", "u s", "u s a"),
    ("uk", "united kingdom", "great britain", "u k"),
    ("dc", "district of columbia", "washington dc", "washington d c", "d c"),
    ("dubai", "دبي"),
    ("united arab emirates", "uae", "u a e", "الإمارات العربية المتحدة"),
    ("ny", "new york", "new york state", "n y"),
    ("nj", "new jersey", "n j"),
)

COUNTRY_NAMES = {
    "us": "united states",
    "usa": "united states",
    "united states": "united states",
    "united states of america": "united states",
    "u s": "united states",
    "u s a": "united states",
    "uk": "united kingdom",
    "united kingdom": "united kingdom",
    "great britain": "united kingdom",
    "u k": "united kingdom",
    "uae": "united arab emirates",
    "united arab emirates": "united arab emirates",
    "u a e": "united arab emirates",
    "الإمارات العربية المتحدة": "united arab emirates",
    "india": "india",
    "canada": "canada",
    "colombia": "colombia",
    "pakistan": "pakistan",
    "france": "france",
    "germany": "germany",
    "australia": "australia",
}

US_STATES = {
    "al": "alabama", "alabama": "alabama",
    "ak": "alaska", "alaska": "alaska",
    "az": "arizona", "arizona": "arizona",
    "ar": "arkansas", "arkansas": "arkansas",
    "ca": "california", "california": "california",
    "co": "colorado", "colorado": "colorado",
    "ct": "connecticut", "connecticut": "connecticut",
    "de": "delaware", "delaware": "delaware",
    "fl": "florida", "florida": "florida",
    "ga": "georgia", "georgia": "georgia",
    "hi": "hawaii", "hawaii": "hawaii",
    "id": "idaho", "idaho": "idaho",
    "il": "illinois", "illinois": "illinois",
    "in": "indiana", "indiana": "indiana",
    "ia": "iowa", "iowa": "iowa",
    "ks": "kansas", "kansas": "kansas",
    "ky": "kentucky", "kentucky": "kentucky",
    "la": "louisiana", "louisiana": "louisiana",
    "me": "maine", "maine": "maine",
    "md": "maryland", "maryland": "maryland",
    "ma": "massachusetts", "massachusetts": "massachusetts",
    "mi": "michigan", "michigan": "michigan",
    "mn": "minnesota", "minnesota": "minnesota",
    "ms": "mississippi", "mississippi": "mississippi",
    "mo": "missouri", "missouri": "missouri",
    "mt": "montana", "montana": "montana",
    "ne": "nebraska", "nebraska": "nebraska",
    "nv": "nevada", "nevada": "nevada",
    "nh": "new hampshire", "new hampshire": "new hampshire",
    "nj": "new jersey", "new jersey": "new jersey",
    "nm": "new mexico", "new mexico": "new mexico",
    "ny": "new york", "new york": "new york", "new york state": "new york",
    "nc": "north carolina", "north carolina": "north carolina",
    "nd": "north dakota", "north dakota": "north dakota",
    "oh": "ohio", "ohio": "ohio",
    "ok": "oklahoma", "oklahoma": "oklahoma",
    "or": "oregon", "oregon": "oregon",
    "pa": "pennsylvania", "pennsylvania": "pennsylvania",
    "ri": "rhode island", "rhode island": "rhode island",
    "sc": "south carolina", "south carolina": "south carolina",
    "sd": "south dakota", "south dakota": "south dakota",
    "tn": "tennessee", "tennessee": "tennessee",
    "tx": "texas", "texas": "texas",
    "ut": "utah", "utah": "utah",
    "vt": "vermont", "vermont": "vermont",
    "va": "virginia", "virginia": "virginia",
    "wa": "washington", "washington": "washington",
    "wv": "west virginia", "west virginia": "west virginia",
    "wi": "wisconsin", "wisconsin": "wisconsin",
    "wy": "wyoming", "wyoming": "wyoming",
    "dc": "district of columbia", "district of columbia": "district of columbia",
}


def country_name(country: str) -> str:
    label = normalized(country)
    return COUNTRY_NAMES.get(label, label)


def normalized(value: str) -> str:
    folded = normalize("NFKC", value).casefold()
    return " ".join(
        "".join(char if category(char)[0] in "LMN" else " " for char in folded).split()
    )


def matches_place(place: str, evidence: str) -> bool:
    label = normalized(place)
    obs = f" {normalized(evidence)} "
    aliases = next((group for group in ALIASES if label in group), (label,))
    for alias in aliases:
        needle = f" {alias} "
        idx = 0
        while (found := obs.find(needle, idx)) != -1:
            prefix = obs[:found].split()
            if not prefix or prefix[-1] not in {"west", "east", "north", "south"}:
                return True
            idx = found + 1
    return False


def terms(value: str) -> set[str]:
    return {
        word.removesuffix("s") if len(word) > 4 and not word.endswith("ss") else word
        for word in normalized(value).split()
        if word not in {"the", "and", "for", "of", "in", "a"}
    }


def parse_location_parts(location_str: str) -> tuple[str | None, str | None, str | None]:
    raw_parts = [normalized(p) for p in location_str.split(",") if p.strip()]
    if not raw_parts:
        return (None, None, None)

    if len(raw_parts) == 1:
        part = raw_parts[0]
        if part in {"dubai", "دبي"}:
            return (part, None, "united arab emirates")
        if part in {"london", "greater london"}:
            return (part, None, "united kingdom")
        if part in {"ahmedabad"}:
            return (part, None, "india")
        if part in US_STATES:
            return (None, US_STATES[part], "united states")
        if part in COUNTRY_NAMES:
            return (None, None, COUNTRY_NAMES[part])
        return (part, None, None)

    if len(raw_parts) == 2:
        p0, p1 = raw_parts[0], raw_parts[1]
        c1 = COUNTRY_NAMES.get(p1)
        if c1:
            s0 = US_STATES.get(p0)
            if s0 and p0 in {"new york", "new york state", "california", "texas"}:
                return (None, s0, c1)
            return (p0, None, c1)
        s1 = US_STATES.get(p1)
        if s1:
            return (p0, s1, "united states")
        return (p0, p1, None)

    p0 = raw_parts[0]
    p1 = raw_parts[1]
    p_last = raw_parts[-1]
    c_last = COUNTRY_NAMES.get(p_last, p_last)
    s1 = US_STATES.get(p1, p1)
    return (p0, s1, c_last)


def matches_city(city: str, state: str | None, observed: str) -> bool:
    city_name = normalized(city)
    observed_name = normalized(observed)
    state_name = normalized(state or "")
    if city_name == observed_name:
        return True
    if observed_name in {"west new york", "east new york"}:
        return False
    if state_name in {"new york", "district of columbia", ""} and {city_name, observed_name} <= {
        "new york",
        "new york city",
        "nyc",
    }:
        return True
    if city_name == "london" and observed_name == "greater london":
        return True
    if city_name in {"dubai", "دبي"} and observed_name in {"dubai", "دبي"}:
        return True
    district_labels = {"washington", "washington dc", "washington d c"}
    if city_name in district_labels and observed_name in district_labels:
        return True
    return False


def location_matches(intent: Intent, profile: Evidence) -> bool:
    location_text = normalized(profile.location)
    requested_country = COUNTRY_NAMES.get(
        normalized(intent.location.country or ""),
        normalized(intent.location.country or ""),
    )
    country_labels = set(COUNTRY_NAMES)
    observed_countries = {
        COUNTRY_NAMES.get(normalized(word), "")
        for word in location_text.split()
        if normalized(word) in country_labels
    } - {""}
    for alias_group in ALIASES:
        if not any(alias in location_text.split() for alias in alias_group):
            continue
        explicit_country_labels = [
            label
            for label in COUNTRY_NAMES
            if normalized(label) in location_text.split()
        ]
        if explicit_country_labels and not any(
            normalized(label) in alias_group
            for label in explicit_country_labels
        ):
            if requested_country:
                return False
    if (
        requested_country
        and observed_countries
        and requested_country not in observed_countries
    ):
        return False
    area = intent.location
    if not profile.location:
        return not (area.city or area.state or area.country)

    city_obs, state_obs, country_obs = parse_location_parts(profile.location)
    if (
        intent.location_aliases
        and intent.location.country
        and city_obs
        and country_obs
    ):
        alias_match = any(
            matches_place(alias, f"{profile.location} {profile.topical_text}")
            for alias in intent.location_aliases
        )
        if not alias_match:
            return False

    obs_lower = profile.location.lower()
    if area.city and any(sprawl in obs_lower for sprawl in ["-baltimore", "baltimore area"]):
        return False

    if area.country:
        req_country = COUNTRY_NAMES.get(normalized(area.country), normalized(area.country))
        if country_obs:
            obs_country = COUNTRY_NAMES.get(country_obs, country_obs)
            if req_country != obs_country:
                return False
        else:
            if not matches_place(area.country, profile.location):
                if normalized(profile.location) not in {"dubai", "دبي"} or req_country not in {
                    "united arab emirates",
                    "الإمارات العربية المتحدة",
                }:
                    return False

    if area.state:
        req_state = US_STATES.get(normalized(area.state), normalized(area.state))
        if state_obs:
            obs_state = US_STATES.get(state_obs, state_obs)
            if req_state != obs_state:
                return False
        elif area.state.lower() in {"dc", "district of columbia"}:
            if not (city_obs and city_obs in {"washington", "washington dc", "washington d c"}):
                return False
        else:
            if city_obs and US_STATES.get(city_obs) == req_state:
                pass
            elif not matches_place(area.state, profile.location):
                return False

    if not area.city:
        return True

    if not city_obs:
        return False

    if area.state and state_obs:
        req_state = US_STATES.get(normalized(area.state), normalized(area.state))
        obs_state = US_STATES.get(state_obs, state_obs)
        if req_state != obs_state:
            return False

    return matches_city(area.city, area.state, city_obs)


def score_evidence(intent: Intent, profile: Evidence) -> tuple[str, int]:
    if intent.target_type == "individual":
        if profile.platform == "LinkedIn" and "/company/" in profile.url:
            return "relevance", 0

        name_t = terms(profile.name)
        org_terms = {
            "club", "team", "community", "association", "academy", "network",
            "organization", "organisation", "society", "federation", "foundation",
            "league", "group", "fans", "enthusiasts", "supporters", "podcast",
            "magazine", "agency", "company", "co", "inc", "llc", "ltd", "corp",
            "show", "radio", "television", "tv", "channel",
            "corporation", "store", "shop", "restaurant", "cafe", "bistro",
            "studio", "studios", "enterprises", "solutions", "services", "official",
            "spy", "tracker", "newsletter", "radar", "bot", "ratings",
            "venture", "ventures", "capital", "partners", "holdings", "builder", "builders",
            "diaries", "diarie", "diary", "vlog", "vlogs", "lightning",
            "startup", "startups", "media", "press", "news",
            "tech", "technologies", "software", "app", "platform",
            "lab", "labs", "hub", "hubs", "systems", "brand", "brands",
        }
        if name_t & org_terms:
            return "relevance", 0

        # Disqualify names that consist entirely of role, query, and geographical terms without personal names
        query_and_geo_terms = (
            terms(intent.audience or "")
            | terms(intent.profession or "")
            | terms(intent.location.city or "")
            | terms(intent.location.country or "")
            | {
                "event", "events", "photo", "photos", "photography", "photographer",
                "fitness", "personal", "trainer", "trainers", "coach", "expert",
                "food", "foodie", "cricket", "football", "travel",
            }
        )
        if len(name_t) >= 2 and name_t <= query_and_geo_terms:
            return "relevance", 0

        # Disqualify non-human fan/media account names
        norm_name = normalized(profile.name)
        if re.search(
            r"\b(?:cricket|football|sports)\s+(?:lovers?|army|fans?|highlights|live|tv)\b"
            r"|\b(?:fact\s+short|shorts?\s+channel|facts?\s+channel)\b",
            norm_name,
        ):
            return "relevance", 0

        # Domain extensions in name or full title
        if re.search(
            r"\b[A-Za-z0-9_-]+\.(?:io|com|org|net|co|ai|app|tech|dev|xyz|tv)\b",
            f"{profile.name} {profile.hit.title}",
            re.I,
        ):
            return "relevance", 0

        # Subtitle in hit title ending with an organizational entity type without leadership role
        if profile.headline and profile.platform != "LinkedIn":
            headline_words = [w.lower() for w in profile.headline.split()]
            if headline_words and headline_words[-1] in {
                "agency", "solutions", "technologies", "ratings",
                "enterprises", "services", "holdings", "associates",
                "community", "organization", "organisation", "foundation",
                "federation", "society",
            } and not any(w in terms(profile.headline) for w in {"founder", "owner", "ceo", "director", "partner", "lead", "head"}):
                return "relevance", 0

        org_patterns = [
            r"\b(?:official\s+)?organization\s+(?:for|of|dedicated)\b",
            r"\b(?:an?|the)\s+organization\s+(?:for|of|dedicated)\b",
            r"\b(?:official\s+)?community\s+(?:for|of|account|page)\b",
            r"\b(?:official\s+)?(?:business|company)\s+(?:page|account|profile)\b",
            r"\b(?:fan\s+club|supporters\s+club|football\s+club|cricket\s+club)\b",
            r"\bnon[- ]?profit\s+organization\b",
            r"\bofficial\s+(?:handle|account|page)\s+of\b",
            r"\bwe\s+are\s+(?:an?|the)\s+(?:organization|community|club|team|agency|company|venture|studio)\b",
            r"\bwe\s+work\s+with\s+(?:founders|startups|businesses|clients|companies|brands)\b",
            r"\b(?:ratings\s+agency|it\s+solutions|techstars|empowering\s+start-ups|operating\s+system|venture\s+studio|venture\s+builder)\b",
            r"\b(?:curating|tracking)\s+startups?\b",
        ]
        text_to_check = f"{profile.headline} {profile.topical_text}"
        if any(re.search(pat, text_to_check, re.IGNORECASE) for pat in org_patterns):
            return "relevance", 0

    if intent.target_type == "business":
        if profile.platform == "LinkedIn" and "/in/" in profile.url:
            return "relevance", 0

    city = intent.location.city
    if (
        intent.target_type == "individual"
        and city
        and matches_place(city, profile.name)
    ):
        display_name = normalized(profile.name)
        indexed_text = f" {normalized(profile.topical_text)} "
        requested_role = terms(intent.profession or "") | terms(intent.audience or "")
        if "owner" in requested_role or f" at {display_name} " in indexed_text:
            return "relevance", 0

    topical = terms(profile.topical_text)
    audience = terms(intent.audience or "")
    role = terms(intent.profession or "") or audience & {"founder", "owner"}
    domain = terms(intent.industry or intent.interest or "")
    if "cofounder" in topical:
        topical.add("founder")
    if role:
        disqualifiers = terms(
            "advisor adviser mentor consultant former ex previous past prior helping coach aspiring"
        )

        def is_valid_role_clause(raw_clause: str) -> bool:
            c_lower = raw_clause.lower().strip()
            if "?" in raw_clause:
                return False
            # Third-person definite article
            if re.search(r"^\s*the\s+(?:restaurant\s+)?(?:owner|founder)\b", c_lower):
                return False
            # Second-person address / pitches to the audience
            if re.search(
                r"\b(?:are\s+you|if\s+you(?:'re|r?)|calling\s+all|helping|help|services?\s+for|work\s+with|software\s+for|platform\s+for|built\s+for|designed\s+for|solutions?\s+for|tips?\s+for|guide\s+(?:for|to)|handbook\s+for)\b",
                c_lower,
            ):
                return False
            # Possessive content / product / publication
            if re.search(
                r"\b(?:founder|owner)'s\s+(?:guide|handbook|story|journey|playbook|tips|advice|podcast|channel|newsletter|event|conference|book)\b",
                c_lower,
            ):
                return False
            # Third-person story / case study
            if re.search(
                r"\b(?:meet\s+[a-z]+|story\s+of|journey\s+(?:from\s+[\w\s]+)?to|interview\s+with|profile\s+of|spotlight\s+on|features?\s+[\w\s]+turned)\b",
                c_lower,
            ):
                return False
            # Subordinate / non-subject role
            if re.search(
                r"\b(?:reports?\s+to|working\s+with|under\s+the|for\s+the|assisting)\s+(?:the\s+)?(?:owner|founder)\b",
                c_lower,
            ):
                return False
            return True

        clauses = []
        # Check clauses from headline
        for raw_clause in re.split(r"[|·•\n]", profile.headline):
            if not raw_clause.strip() or not is_valid_role_clause(raw_clause):
                continue
            clause_role_part = re.split(r"\s+(?:at|for|of|@)\s+", raw_clause, maxsplit=1, flags=re.I)[0]
            clause_terms = terms(clause_role_part)
            if "cofounder" in clause_terms:
                clause_terms.add("founder")
            for token in re.findall(r"\b[A-Za-z]+-[A-Za-z]+\b", clause_role_part.lower()):
                clause_terms.update(terms(token.replace("-", " ")))
            clauses.append(clause_terms)

        if profile.platform == "LinkedIn":
            current_position = re.match(
                r"^([^.\n]{2,90})\.\s+[^.\n]{2,100}\.\s+"
                r"[A-Za-z]{3,9}\s+\d{4}\s*[-–—]\s*present\b",
                profile.hit.snippet,
                re.I,
            )
            if current_position and is_valid_role_clause(current_position[1]):
                pos_terms = terms(current_position[1])
                if "cofounder" in pos_terms:
                    pos_terms.add("founder")
                clauses.append(pos_terms)
        else:
            # On non-LinkedIn platforms, check clauses from topical text (bio)
            for raw_clause in re.split(r"[|·•;\n☆\*\(\)\[\]]|\s+-\s+|\.\s+", profile.topical_text):
                if not raw_clause.strip() or not is_valid_role_clause(raw_clause):
                    continue
                clause_role_part = re.split(r"\s+(?:at|for|of|@)\s+", raw_clause, maxsplit=1, flags=re.I)[0]
                clause_terms = terms(clause_role_part)
                if "cofounder" in clause_terms:
                    clause_terms.add("founder")
                for token in re.findall(r"\b[A-Za-z]+-[A-Za-z]+\b", clause_role_part.lower()):
                    clause_terms.update(terms(token.replace("-", " ")))
                clauses.append(clause_terms)

        own_role = any(
            role <= clause and not (clause & (disqualifiers - role))
            for clause in clauses
        )
        if not own_role:
            return "audience", 0
        if domain and not (domain <= {"startup"}):
            if not domain <= topical:
                return "audience", 0
        elif not (audience <= topical or role <= topical):
            return "audience", 0
    elif intent.interest:
        interest_t = terms(intent.interest)
        if not (interest_t <= topical or audience <= topical):
            return "audience", 0
    elif not (audience and (audience | domain) <= topical):
        return "audience", 0

    if not location_matches(intent, profile):
        return "location", 0

    place_count = sum(bool(place) for place in intent.location.model_dump().values())
    return "accepted", 1 + place_count + len(topical & (audience | role | domain))


def relevance(intent: Intent, profile: Evidence) -> int:
    return score_evidence(intent, profile)[1]
