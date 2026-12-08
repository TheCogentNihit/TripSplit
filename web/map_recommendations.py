"""Expose recommendation locations from the guide and the trip's own stops."""

from .discovery import SEARCH_CATEGORIES, maps_link, normalize
from .domain import COORDS
from .place_photos import PLACE_PHOTOS
from .travel_data import GUIDE


def map_card(card, city, category, area_coords):
    """Normalize a guide, saved, or generated recommendation card for map rendering."""
    coords = card.get("coords")
    generated = card.get("generated", False)
    # Generated ideas have no verified coordinates or bundled photos, so fall back to city-level
    # coordinates (precise=False) and omit photos rather than attaching unverified pins or imagery.
    if generated:
        coords = None
    return {
        "name": card["name"],
        "city": city,
        "area": card.get("area") or city,
        "description": card.get("description", ""),
        "tip": card.get("tip", ""),
        "source": card.get("source", ""),
        "link": card.get("url") or maps_link(f"{card['name']} {city}"),
        "categories": [category] if category else [],
        "coords": coords or area_coords,
        "precise": bool(coords),
        "generated": generated,
        "saved": False,
        "photo": PLACE_PHOTOS.get(normalize(card["name"])) if card.get("source") and not generated else None,
    }


def route_recommendations(stops):
    """Collect deduplicated guide and saved place cards across all trip route stops."""
    recommendations = []
    for stop in stops:
        city = stop["name"]
        coords = stop["coords"]
        cards = {}
        for category in SEARCH_CATEGORIES:
            for place in GUIDE.get((normalize(city), category), ()):
                key = normalize(place.name)
                if key in cards:
                    cards[key]["categories"].append(category)
                else:
                    cards[key] = map_card(place._asdict(), city, category, coords)
        for name in stop.get("saved", []):
            key = normalize(name)
            if key not in cards:
                cards[key] = map_card({"name": name}, city, None, coords)
            cards[key]["saved"] = True
        recommendations.extend(cards.values())
    return recommendations


def search_recommendations(cards, city, category, route_stop):
    """Convert search result cards into map recommendations, excluding third-party provider cards."""
    coords = route_stop["coords"] if route_stop else COORDS.get(normalize(city))
    # Exclude Google Places provider cards so transient external results are not persisted into map state.
    return [
        map_card(card, city, category, coords)
        for card in cards
        if not card.get("provider")
    ]
