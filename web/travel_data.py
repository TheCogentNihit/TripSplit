"""Editable route starters and sourced content for the local travel guide."""

from typing import NamedTuple


class GuidePlace(NamedTuple):
    """Sourced local travel recommendation entry with optional tip and coordinates."""
    name: str
    area: str
    description: str
    source: str
    tip: str = ""
    coords: tuple[float, float] | None = None


TRIP_PRESETS = {
    "rajasthan": {
        "name": "Rajasthan circuit",
        "stops": ("Delhi", "Jaipur", "Ajmer", "Pushkar", "Udaipur"),
        "modes": ("Train", "Car/cab", "Car/cab", "Bus"),
        "days": 6,
    },
    "sikkim": {
        "name": "Sikkim hill trip",
        "stops": ("Siliguri", "Gangtok", "Ravangla", "Pelling"),
        "modes": ("Car/cab", "Car/cab", "Car/cab"),
        "days": 5,
    },
    "patna": {
        "name": "Patna heritage weekend",
        "stops": ("Patna", "Nalanda", "Rajgir"),
        "modes": ("Car/cab", "Car/cab"),
        "days": 3,
    },
}

EXPENSE_PRESETS = (
    ("Hotel booking", "Stay", True),
    ("Group meal", "Food", False),
    ("Cab fare", "Transport", False),
    ("Entry tickets", "Activities", False),
    ("Groceries", "Shopping", False),
)

DISCOVER_PRESETS = (
    ("Local food", "Food", "Find regional dishes and a place to try them."),
    ("Top sights", "Sights", "Suggest the best places to visit on a first trip."),
    ("Things to do", "Activities", "Suggest a few activities for an afternoon."),
    ("Short visit", "Activities", "Find activities that fit in two hours."),
)

JAIPUR = "https://www.tourism.rajasthan.gov.in/jaipur.html"
PUSHKAR = "https://www.tourism.rajasthan.gov.in/pushkar.html"
UDAIPUR = "https://www.tourism.rajasthan.gov.in/udaipur.html"
SIKKIM = "https://www.sikkimtourism.gov.in/about/sikkim"
GANGTOK = "https://sikkimtourism.gov.in/DownloadableFiles/March%20Newsletter.pdf"
RAVANGLA = "https://sikkimtourism.gov.in/Public/ThingsToDo/AdventureTourism"
PELLING = "https://sikkimtourism.gov.in/DownloadableFiles/Notifications/9dab5018-f825-43a3-9579-ee9da97f194b_Notice.pdf#page=4"

MG_MARG = GuidePlace("MG Marg", "Gangtok", "Walk through central Gangtok and browse shops and cafés along its main promenade.", GANGTOK)
RUMTEK = GuidePlace("Rumtek Monastery", "Near Gangtok", "Visit a hilltop Buddhist monastery for its architecture and courtyards.", GANGTOK, coords=(27.28861, 88.56139))
TSOMGO = GuidePlace("Tsomgo Lake", "East Sikkim", "Plan a separate excursion for this mountain lake above Gangtok.", SIKKIM, "Check Sikkim Tourism for permit and access rules before setting out.", coords=(27.37528, 88.76389))
BUDDHA_PARK = GuidePlace("Buddha Park", "Ravangla", "Walk the grounds around the large Buddha statue and enjoy the mountain setting.", RAVANGLA, coords=(27.3136, 88.3636))
PEMAYANGTSE = GuidePlace("Pemayangtse Monastery", "Near Pelling", "Explore a historic monastery in West Sikkim and its hillside setting.", PELLING, coords=(27.30444, 88.25278))
GANGTOK_FOOD = GuidePlace("Momos and thukpa on MG Marg", "Gangtok", "Try steamed dumplings and a bowl of noodle soup. Ask the café about vegetarian fillings or broth.", GANGTOK)
TAWANG = "https://tawang.nic.in/tourism/"
TAWANG_CUISINE = "https://tawang.nic.in/tourism/culture-heritage/"
ODISHA = "https://odishatourism.gov.in/en/east-odisha"
ODISHA_WALKS = "https://odishatourism.gov.in/en/odisha-walks"
PURI = "https://odishatourism.gov.in/en/destinations/puri"
VARANASI = "https://www.incredibleindia.gov.in/en/uttar-pradesh/varanasi"

GUIDE = {
    ("sikkim", "Sights"): (MG_MARG, RUMTEK, BUDDHA_PARK, PEMAYANGTSE, TSOMGO),
    ("sikkim", "Activities"): (MG_MARG, BUDDHA_PARK, TSOMGO),
    ("sikkim", "Food"): (GANGTOK_FOOD,),
    ("gangtok", "Sights"): (MG_MARG, RUMTEK, TSOMGO),
    ("gangtok", "Activities"): (MG_MARG, RUMTEK),
    ("gangtok", "Food"): (GANGTOK_FOOD,),
    ("pelling", "Sights"): (PEMAYANGTSE,),
    ("ravangla", "Sights"): (BUDDHA_PARK,),
    ("jaipur", "Food"): (
        GuidePlace("Laxmi Misthan Bhandar, Johari Bazaar", "Pink City", "Try a Rajasthani thali or browse the sweets counter in the old city.", "https://www.district.in/dining/jaipur/laxmi-misthan-bhandar-lmb-pink-city", coords=(26.9196, 75.82557)),
    ),
    ("jaipur", "Sights"): (
        GuidePlace("Hawa Mahal", "Pink City", "See the palace's distinctive pink façade and rows of latticed windows.", JAIPUR, coords=(26.9239, 75.8267)),
        GuidePlace("Jantar Mantar", "Old Jaipur", "Explore the historic observatory and its large astronomical instruments.", JAIPUR, coords=(26.92472, 75.82444)),
    ),
    ("jaipur", "Activities"): (
        GuidePlace("Johari Bazaar walk", "Pink City", "Walk the old market streets and browse jewelry, textiles and local shops.", JAIPUR),
        GuidePlace("Amber Palace", "Amer", "Explore the hilltop palace courtyards and watch for views over Maota Lake.", JAIPUR, coords=(26.98549, 75.85023)),
    ),
    ("pushkar", "Sights"): (
        GuidePlace("Brahma Temple", "Central Pushkar", "Visit the pilgrimage temple and combine it with a walk toward the lake.", PUSHKAR, coords=(26.48722, 74.55417)),
    ),
    ("udaipur", "Sights"): (
        GuidePlace("City Palace", "Old Udaipur", "Explore the palace complex overlooking Lake Pichola.", UDAIPUR, coords=(24.576, 73.683)),
    ),
    ("udaipur", "Activities"): (
        GuidePlace("Lake Pichola", "Udaipur", "Walk near the waterfront for views of the lake and its palace buildings.", UDAIPUR),
    ),
    ("patna", "Sights"): (
        GuidePlace("Bihar Museum", "Bailey Road", "Start here for galleries about Bihar's art, archaeology, and cultural history.", "https://tourism.bihar.gov.in/en/destinations/patna/bihar-museum", coords=(25.6081, 85.121)),
        GuidePlace("Golghar", "Near Gandhi Maidan", "See the dome-shaped historic granary and its distinctive exterior stairways.", "https://tourism.bihar.gov.in/in/en/home/destinations/patna/gol-ghar"),
    ),
    ("tawang", "Sights"): (
        GuidePlace("Tawang Monastery", "Tawang", "Explore the monastery courtyard and notice the details in its painted buildings.", TAWANG, coords=(27.58639, 91.8575)),
        GuidePlace("Tawang War Memorial", "Tawang", "Set aside time for the memorial and its exhibits about the 1962 war.", TAWANG, coords=(27.5868, 91.87669)),
    ),
    ("tawang", "Food"): (
        GuidePlace("Monpa momos and thukpa", "Tawang", "Look for dumplings and warm noodle soup at local restaurants. Ask about the broth if you want a vegetarian meal.", TAWANG_CUISINE),
    ),
    ("tawang", "Activities"): (
        GuidePlace("Tawang culture and crafts", "Tawang", "Use the district's culture guide to plan a visit around Monpa heritage, craft, and traditional food.", TAWANG_CUISINE),
    ),
    ("jodhpur", "Sights"): (
        GuidePlace("Mehrangarh Fort", "Jodhpur", "Visit the hilltop fort and allow time to look over the old city.", "https://www.tourism.rajasthan.gov.in/jodhpur.html", coords=(26.29806, 73.01889)),
    ),
    ("jaisalmer", "Sights"): (
        GuidePlace("Jaisalmer Fort", "Jaisalmer", "Walk through the sandstone fort and its lanes.", "https://www.tourism.rajasthan.gov.in/jaisalmer.html", coords=(26.9127, 70.9126)),
    ),
    ("konark", "Sights"): (
        GuidePlace("Konark Sun Temple", "Konark", "Visit the temple complex and look for the stone chariot wheels.", ODISHA, coords=(19.8875, 86.09472)),
    ),
    ("puri", "Sights"): (
        GuidePlace("Golden Beach", "Puri", "Walk the waterfront and spend time along the promenade.", PURI, coords=(19.7949, 85.825)),
        GuidePlace("Jagannath Temple district", "Grand Road, Puri", "Explore the streets and market around the temple precinct.", PURI),
    ),
    ("puri", "Food"): (
        GuidePlace("Puri Food Trail", "Puri", "Use the tourism department's food trail to explore local cooking traditions and the role of the temple kitchen.", ODISHA_WALKS),
    ),
    ("puri", "Activities"): (
        GuidePlace("Golden Beach and lighthouse walk", "Puri waterfront", "Follow the coastline for sea views and a stop by the lighthouse.", ODISHA_WALKS),
    ),
    ("varanasi", "Sights"): (
        GuidePlace("Dashashwamedh Ghat", "Varanasi riverfront", "Visit the steps overlooking the Ganga and walk to neighboring ghats.", VARANASI, coords=(25.30717, 83.01034)),
    ),
    ("varanasi", "Food"): (
        GuidePlace("Kachori and sabzi in Kachori Gali", "Old City, Varanasi", "Look for a crisp kachori breakfast with spiced potato curry. Add a lassi if you have time.", "https://www.incredibleindia.gov.in/en/uttar-pradesh/varanasi/culinary-delights-of-varanasi"),
    ),
    ("varanasi", "Activities"): (
        GuidePlace("Walk the old city lanes", "Varanasi", "Start near Vishwanath Gali and explore the market lanes on foot.", VARANASI),
    ),
    ("sarnath", "Sights"): (
        GuidePlace("Dhamek Stupa", "Sarnath", "Allow time to see the stupa and the surrounding archaeological grounds.", "https://varanasi.nic.in/adventures/", coords=(25.3808, 83.0245)),
    ),
}
