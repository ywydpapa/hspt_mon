import logging
from typing import Any, Dict, List

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, status

from app.settings import GOOGLE_MAPS_API_KEY

router = APIRouter(tags=["geocode"])
logger = logging.getLogger(__name__)


def _require_user_id(request: Request) -> int:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return user_no


def search_address_candidates(query: str) -> Dict[str, Any]:
    clean_query = query.strip()
    if not clean_query:
        return {"items": [], "provider": "none"}

    if GOOGLE_MAPS_API_KEY:
        resp = httpx.get(
            "https://maps.googleapis.com/maps/api/geocode/json",
            params={
                "address": clean_query,
                "key": GOOGLE_MAPS_API_KEY,
                "language": "ko",
            },
            timeout=6.0,
        )
        resp.raise_for_status()
        data = resp.json()
        items: List[Dict[str, Any]] = []
        for entry in data.get("results", [])[:5]:
            loc = entry.get("geometry", {}).get("location", {})
            if "lat" in loc and "lng" in loc:
                items.append(
                    {
                        "display_name": entry.get("formatted_address", clean_query),
                        "latitude": round(float(loc["lat"]), 6),
                        "longitude": round(float(loc["lng"]), 6),
                    }
                )
        return {"items": items, "provider": "google"}

    resp = httpx.get(
        "https://nominatim.openstreetmap.org/search",
        params={
            "q": clean_query,
            "format": "json",
            "limit": 5,
            "accept-language": "ko",
        },
        headers={"User-Agent": "hspt_mon/1.0"},
        timeout=6.0,
    )
    resp.raise_for_status()
    items = []
    for entry in resp.json():
        try:
            lat = round(float(entry["lat"]), 6)
            lon = round(float(entry["lon"]), 6)
        except (KeyError, TypeError, ValueError):
            continue
        items.append(
            {
                "display_name": entry.get("display_name", clean_query),
                "latitude": lat,
                "longitude": lon,
            }
        )
    return {"items": items, "provider": "nominatim"}


@router.get("/api/geocode")
def api_geocode_address(
    request: Request,
    q: str = Query(..., min_length=1, max_length=200),
) -> Dict[str, Any]:
    _require_user_id(request)
    try:
        return search_address_candidates(q)
    except httpx.HTTPError as exc:
        logger.warning("Address geocoding request failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="주소 검색 서비스에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요.",
        ) from exc
