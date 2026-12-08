"""Locally bundled destination photos and their Wikimedia Commons attribution."""

from urllib.parse import quote

LICENSE = "https://creativecommons.org/licenses/by-sa/4.0/"


def photo(filename, subject, alt, author, original):
    """Build a bundled local photo metadata record with Wikimedia Commons attribution."""
    return {
        "filename": f"{filename}.webp",
        "subject": subject,
        "alt": alt,
        "author": author,
        "source": "https://commons.wikimedia.org/wiki/File:" + quote(original, safe=""),
        "license": LICENSE,
    }


PLACE_PHOTOS = {
    "hawa mahal": photo(
        "hawa-mahal", "Hawa Mahal",
        "The pink sandstone façade of Hawa Mahal in Jaipur",
        "Debapriya Hore", "The_Hawa_Mahal_of_Jaipur,_Rajasthan,_India.jpg",
    ),
    "rumtek monastery": photo(
        "rumtek-monastery", "Rumtek Monastery",
        "The painted façade and courtyard of Rumtek Monastery",
        "Sujay25", "Rumtek_Monastery,_Sikkim.jpg",
    ),
    "buddha park": photo(
        "buddha-park", "Buddha Park",
        "The Buddha statue and landscaped grounds at Ravangla",
        "DJTikkaMasala", "Buddha_Park_at_Ravangla.jpg",
    ),
    "tawang monastery": photo(
        "tawang-monastery", "Tawang Monastery",
        "Tawang Monastery across the hillside under large clouds",
        "Trideep Dutta Photography", "The_Tawang_Monastery.jpg",
    ),
    "mehrangarh fort": photo(
        "mehrangarh-fort", "Mehrangarh Fort",
        "A view up toward the stone façade of Mehrangarh Fort",
        "JeegzArt", "Exterior_of_Mehrangarh_Fort,_Jodhpur.jpg",
    ),
    "jaisalmer fort": photo(
        "jaisalmer-fort", "View from Jaisalmer Fort",
        "Golden sandstone buildings seen from the walls of Jaisalmer Fort",
        "Debnathsonu1996", "View_from_Jaisalmer_fort.jpg",
    ),
    "konark sun temple": photo(
        "konark-sun-temple", "Konark Sun Temple",
        "The stone Sun Temple and lawn at Konark",
        "AnB Ankush Banerjee", "Konark_Sun_Temple_frontview.jpg",
    ),
    "golden beach": photo(
        "puri-beach", "Sea off Puri Beach",
        "Boats on the sunlit Bay of Bengal off Puri Beach",
        "Chandan.rout", "Puri_Beach_-_Odisha.jpg",
    ),
    "dashashwamedh ghat": photo(
        "dashashwamedh-ghat", "Dashashwamedh Ghat",
        "Boats beside the riverfront steps at Dashashwamedh Ghat",
        "Deepak Pathak", "Dashashwamedh_Ghat.jpg",
    ),
    "dhamek stupa": photo(
        "dhamek-stupa", "Dhamek Stupa",
        "The circular brick-and-stone Dhamek Stupa at Sarnath",
        "Preeti Prajapati", "Dhamek_Stupa_at_Sarnath.jpg",
    ),
    "bihar museum": photo(
        "bihar-museum", "Bihar Museum",
        "The Bihar Museum sign on a stone wall",
        "Shivamsetu", "Bihar_Museum.jpg",
    ),
}

DEMO_COVERS = {
    "rajasthan": PLACE_PHOTOS["hawa mahal"],
    "iitp-sikkim": PLACE_PHOTOS["rumtek monastery"],
    "iitp-arunachal": PLACE_PHOTOS["tawang monastery"],
    "iitp-rajasthan": PLACE_PHOTOS["jaisalmer fort"],
    "iitp-odisha": PLACE_PHOTOS["konark sun temple"],
    "iitp-varanasi": PLACE_PHOTOS["dashashwamedh ghat"],
}


STOP_PHOTOS = {
    "jaipur": "hawa mahal",
    "gangtok": "rumtek monastery",
    "ravangla": "buddha park",
    "tawang": "tawang monastery",
    "jodhpur": "mehrangarh fort",
    "jaisalmer": "jaisalmer fort",
    "konark": "konark sun temple",
    "puri": "golden beach",
    "varanasi": "dashashwamedh ghat",
    "sarnath": "dhamek stupa",
    "patna": "bihar museum",
}


def stop_photo(name):
    """Return the bundled cover photo metadata for a normalized stop name, or None."""
    return PLACE_PHOTOS.get(STOP_PHOTOS.get(" ".join(name.casefold().split())))
