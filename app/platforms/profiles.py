import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.schemas import Platform


@dataclass(frozen=True)
class ProfileRule:
    platform: Platform
    host: str
    aliases: frozenset[str]
    path: re.Pattern[str]
    reserved: frozenset[str] = frozenset()

    @property
    def search_site(self) -> str:
        return self.host.removeprefix("www.")

    def canonical_url(self, url: str) -> str | None:
        if (
            len(url) > 2048
            or any(char.isspace() or ord(char) < 32 for char in url)
            or chr(92) in url
        ):
            return None
        try:
            parts = urlsplit(url)
            host = parts.netloc.lower()
            regional_linkedin = self.platform == "LinkedIn" and bool(
                re.fullmatch(r"[a-z]{2}\.linkedin\.com", host)
            )
            if parts.scheme != "https" or not (
                host in self.aliases or regional_linkedin
            ):
                return None
        except ValueError:
            return None
        match = self.path.fullmatch(parts.path)
        if not match or match[1].casefold() in self.reserved:
            return None
        identifier = match[1]
        if self.platform in {"X", "Instagram", "Facebook", "Threads"}:
            identifier = identifier.lower()
        return f"https://{self.host}/{identifier}"


PROFILE_RULES = (
    ProfileRule(
        "LinkedIn",
        "www.linkedin.com",
        frozenset({"linkedin.com", "www.linkedin.com"}),
        re.compile(r"/((?:in|company)/[A-Za-z0-9-]{2,100})/?"),
    ),
    ProfileRule(
        "X",
        "x.com",
        frozenset({"x.com", "www.x.com", "twitter.com", "www.twitter.com"}),
        re.compile(r"/([A-Za-z0-9_]{1,15})/?"),
        frozenset(
            {
                "home",
                "explore",
                "search",
                "settings",
                "login",
                "signup",
                "i",
                "intent",
                "share",
                "privacy",
                "tos",
                "about",
                "compose",
                "messages",
            }
        ),
    ),
    ProfileRule(
        "YouTube",
        "www.youtube.com",
        frozenset({"youtube.com", "www.youtube.com"}),
        re.compile(r"/(@[\w.-]{3,30}|channel/UC[A-Za-z0-9_-]{22})/?"),
    ),
    ProfileRule(
        "Instagram",
        "www.instagram.com",
        frozenset({"instagram.com", "www.instagram.com"}),
        re.compile(r"/([A-Za-z0-9_.]{1,30})/?"),
        frozenset(
            {
                "p",
                "reel",
                "reels",
                "stories",
                "explore",
                "accounts",
                "about",
                "direct",
                "privacy",
                "developer",
                "tv",
                ".",
                "..",
            }
        ),
    ),
    ProfileRule(
        "Facebook",
        "www.facebook.com",
        frozenset({"facebook.com", "www.facebook.com"}),
        re.compile(r"/([A-Za-z0-9.]{5,60})/?"),
        frozenset(
            {
                "watch",
                "groups",
                "events",
                "marketplace",
                "search",
                "login",
                "reels",
                "pages",
                "public",
                "profile.php",
                "people",
                "share",
                "gaming",
                "settings",
                "help",
                "about",
                "privacy",
                "policies",
                "business",
                "friends",
                "saved",
                "notifications",
                "messages",
                "fundraisers",
                "photo.php",
            }
        ),
    ),
    ProfileRule(
        "Threads",
        "www.threads.com",
        frozenset({"threads.com", "www.threads.com", "threads.net", "www.threads.net"}),
        re.compile(r"/(@[A-Za-z0-9_.]{1,30})/?"),
    ),
)
