"""Notification des nouvelles sessions de visite (ntfy + géolocalisation approximative)."""
from __future__ import annotations

import ipaddress
import logging
import re
import threading
from datetime import datetime

import requests

from .notifications import notify

log = logging.getLogger(__name__)

# Cookie dédié (jamais « session » : nom réservé au cookie d'auth partagé sur le domaine).
VISIT_COOKIE = "hub_visit_seen"
# Chemins qui ne déclenchent jamais de notification de visite (sondes, robots, sitemap).
IGNORED_PATHS = frozenset({"/healthz", "/robots.txt", "/sitemap.xml"})

# UA manifestement automatiques : pas des visiteurs humains.
_BOT_RE = re.compile(
    r"bot|crawler|spider|headless|curl|wget|python-requests|python-urllib|"
    r"httpclient|libwww|scrapy|go-http-client|okhttp|axios|node-fetch|"
    r"facebookexternalhit|slurp|bingpreview|monitor|uptime|pingdom|"
    r"statuscake|check_http|nagios",
    re.IGNORECASE,
)

# Cache mémoire par IP (plafonné) pour respecter le rate-limit d'ip-api.com.
_GEO_CACHE: dict[str, str] = {}
_GEO_LOCK = threading.Lock()
_GEO_CACHE_MAX = 512


def is_bot(user_agent: str) -> bool:
    ua = (user_agent or "").strip()
    if not ua:
        return True
    return bool(_BOT_RE.search(ua))


def _is_local_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return True
    return not addr.is_global


def approx_location(ip: str, geo_template: str) -> str:
    """Localisation approximative « ville, région, pays » (jamais d'exception)."""
    if _is_local_ip(ip):
        return "réseau local"
    if not geo_template:
        return "lieu inconnu"

    with _GEO_LOCK:
        cached = _GEO_CACHE.get(ip)
    if cached is not None:
        return cached

    location = "lieu inconnu"
    try:
        resp = requests.get(geo_template.format(ip=ip), timeout=2)
        data = resp.json()
        if isinstance(data, dict) and data.get("status") == "success":
            parts = [str(data.get(key) or "").strip() for key in ("city", "regionName", "country")]
            parts = [part for part in parts if part]
            if parts:
                location = ", ".join(parts)
    except Exception as exc:  # timeout, réseau, JSON invalide…
        log.debug("Géolocalisation de %s impossible : %s", ip, exc)

    if location != "lieu inconnu":
        with _GEO_LOCK:
            if len(_GEO_CACHE) >= _GEO_CACHE_MAX:
                _GEO_CACHE.clear()
            _GEO_CACHE[ip] = location
    return location


def notify_visit(url: str, ip: str, path: str, geo_template: str) -> bool:
    """Envoie la notification de visite (best-effort, ne lève jamais)."""
    try:
        location = approx_location(ip, geo_template)
        heure = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        message = (
            f"page : {path}\n"
            f"heure : {heure}\n"
            f"localisation : {location}\n"
            f"ip : {ip}"
        )
        return notify(
            url,
            titre="Nouvelle visite du site",
            message=message,
            priorite="low",
            tags=["Visite"],
        )
    except Exception as exc:
        log.warning("Notification de visite échouée : %s", exc)
        return False
