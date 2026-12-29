"""Source normalisation, URL safety, deduplication and ranking."""

from __future__ import annotations

import hashlib
import ipaddress
import socket
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from deep_research_from_scratch.errors import UnsafeURLError
from deep_research_from_scratch.models import Source, utcnow_iso
from deep_research_from_scratch.safety import inspect_untrusted

_TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
                    "gclid", "fbclid", "mc_cid", "mc_eid", "ref", "ref_src"}


def validate_url(url: str, *, resolve_dns: bool = False) -> str:
    """Reject non-http(s) URLs, credentials in URLs and private/loopback hosts.

    ``resolve_dns`` additionally resolves the hostname and rejects private
    addresses; use it before any direct fetch (the default search path does
    not fetch pages itself — the search provider does).
    """
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"}:
        raise UnsafeURLError(f"unsupported scheme in {url!r}")
    if parts.username or parts.password:
        raise UnsafeURLError("credentials in URL are not allowed")
    host = (parts.hostname or "").lower()
    if not host:
        raise UnsafeURLError(f"missing host in {url!r}")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise UnsafeURLError(f"local host not allowed: {host}")
    candidates = []
    try:
        candidates.append(ipaddress.ip_address(host))
    except ValueError:
        if resolve_dns:
            try:
                for info in socket.getaddrinfo(host, None):
                    candidates.append(ipaddress.ip_address(info[4][0]))
            except socket.gaierror as exc:
                raise UnsafeURLError(f"cannot resolve {host}") from exc
    for ip in candidates:
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise UnsafeURLError(f"private/reserved address not allowed: {ip}")
    return url.strip()


def canonicalize_url(url: str) -> str:
    """Lower-case host, drop fragments, tracking params, default ports and trailing slash."""
    p = urlsplit(url.strip())
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    port = p.port
    netloc = host if port in (None, 80, 443) else f"{host}:{port}"
    query = urlencode(sorted((k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                             if k.lower() not in _TRACKING_PARAMS))
    path = p.path.rstrip("/") or "/"
    return urlunsplit(("https" if p.scheme in {"http", "https"} else p.scheme, netloc, path, query, ""))


def source_id_for(canonical_url: str) -> str:
    """Return a short, stable id for a canonical URL."""
    return "S" + hashlib.sha1(canonical_url.encode()).hexdigest()[:8]


def publisher_for(url: str) -> str:
    """Best-effort publisher: the registrable-looking host. Not a credibility signal."""
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in (None, "%a, %d %b %Y %H:%M:%S %Z", "%Y-%m-%d"):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00")) if fmt is None else datetime.strptime(value, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except (ValueError, TypeError):
            continue
    return None


def normalize_result(raw: dict, *, query: str, provider: str, max_chars: int,
                     is_fixture: bool = False, max_age_days: int = 0) -> Source | None:
    """Turn a provider result dict into a Source, or None if its URL is unsafe."""
    url = raw.get("url") or ""
    try:
        validate_url(url)
    except UnsafeURLError:
        return None
    canonical = canonicalize_url(url)
    content = (raw.get("raw_content") or raw.get("content") or "")
    flags: list[str] = []
    if not content.strip():
        flags.append("no_content")
    if len(content) > max_chars:
        content = content[:max_chars]
        flags.append("truncated")
    flags += inspect_untrusted(content)
    published = raw.get("published_date") or raw.get("published_at")
    if published and not _parse_date(published):
        published = None  # never keep a date we cannot parse
    if published and max_age_days:
        age = datetime.now(UTC) - _parse_date(published)  # type: ignore[operator]
        if age.days > max_age_days:
            flags.append("stale")
    if is_fixture:
        flags.append("test_fixture")
    return Source(
        id=source_id_for(canonical),
        url=url,
        canonical_url=canonical,
        title=(raw.get("title") or publisher_for(url))[:300],
        publisher=publisher_for(url),
        retrieved_at=utcnow_iso(),
        published_at=published,
        snippet=(raw.get("content") or "")[:500],
        content=content,
        query=query,
        score=float(raw.get("score") or 0.0),
        provider=provider,
        is_fixture=is_fixture,
        flags=flags,
    )


def merge_sources(left: dict[str, dict] | None, right: dict[str, dict] | None) -> dict[str, dict]:
    """LangGraph reducer: merge source registries by id, keeping the higher score."""
    out = dict(left or {})
    for sid, src in (right or {}).items():
        if sid not in out or src.get("score", 0) > out[sid].get("score", 0):
            out[sid] = src
    return out


def deduplicate(sources: list[Source]) -> list[Source]:
    """Remove duplicates by canonical URL, then by near-identical title+publisher."""
    seen_ids: dict[str, Source] = {}
    for s in sources:
        if s.id not in seen_ids or s.score > seen_ids[s.id].score:
            seen_ids[s.id] = s
    seen_titles: set[tuple[str, str]] = set()
    out = []
    for s in seen_ids.values():
        key = (" ".join(s.title.lower().split()), s.publisher)
        if key in seen_titles:
            continue
        seen_titles.add(key)
        out.append(s)
    return out


def rank_and_limit(sources: list[Source], *, max_sources: int, max_per_domain: int) -> list[Source]:
    """Rank by provider score (stale/no-content demoted) with a per-domain cap for diversity."""
    def key(s: Source) -> float:
        penalty = 0.3 * ("stale" in s.flags) + 0.5 * ("no_content" in s.flags) + 0.2 * ("possible_injection" in s.flags)
        return s.score - penalty
    per_domain: dict[str, int] = {}
    out = []
    for s in sorted(sources, key=key, reverse=True):
        if per_domain.get(s.publisher, 0) >= max_per_domain:
            continue
        per_domain[s.publisher] = per_domain.get(s.publisher, 0) + 1
        out.append(s)
        if len(out) >= max_sources:
            break
    return out


def duplicate_rate(raw_urls: list[str]) -> float:
    """Fraction of raw result URLs that were duplicates after canonicalisation."""
    if not raw_urls:
        return 0.0
    return 1 - len({canonicalize_url(u) for u in raw_urls}) / len(raw_urls)
