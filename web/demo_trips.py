"""Editable IIT Patna demo itineraries with fictional schedules and ledger entries."""

from typing import NamedTuple

from werkzeug.datastructures import MultiDict

from . import domain as d

CAMPUS = "IIT Patna (Bihta)"
TRAVELERS = ("Aman", "Riya", "Karan", "Neha")
ZONE = "Asia/Kolkata"
COLLECTION = "iit-patna"


class Stop(NamedTuple):
    """Scheduled route stop definition for a curated demo itinerary."""
    name: str
    arrival: str
    departure: str
    notes: str
    saved: tuple[str, ...] = ()


class Expense(NamedTuple):
    """Seeded ledger expense definition for a curated demo itinerary."""
    title: str
    category: str
    rupees: int
    when: str
    payer: str
    stop: str = ""
    fixed: bool = False
    travelers: tuple[str, ...] = TRAVELERS
    exact_shares: tuple[int, ...] = ()


class Memory(NamedTuple):
    """Timestamped journal note attached to a stop in a demo itinerary."""
    stop: str
    when: str
    author: str
    text: str


class Itinerary(NamedTuple):
    """Complete IIT Patna demo trip specification including stops, roster events, and ledger."""
    name: str
    start: str
    stops: tuple[Stop, ...]
    modes: tuple[str, ...]
    discover_stop: str
    expenses: tuple[Expense, ...]
    memories: tuple[Memory, ...]
    neha_joins: str = ""
    neha_leaves: str = ""
    closed: str = ""


ITINERARIES = {
    "iitp-sikkim": Itinerary(
        name="Sikkim Hill Circuit",
        start="2026-11-12",
        stops=(
            Stop("Siliguri", "2026-11-13T07:45", "2026-11-13T09:30", "Rail arrival at New Jalpaiguri and breakfast before meeting the hill cab."),
            Stop("Gangtok", "2026-11-13T14:00", "2026-11-15T09:00", "Two nights in Gangtok. Keep one morning for Rumtek and one evening for MG Marg.", ("MG Marg", "Rumtek Monastery")),
            Stop("Ravangla", "2026-11-15T13:30", "2026-11-16T09:00", "Overnight in Ravangla with an afternoon at Buddha Park.", ("Buddha Park",)),
            Stop("Pelling", "2026-11-16T11:30", "2026-11-17T08:30", "Stay one night and visit Pemayangtse before departure.", ("Pemayangtse Monastery",)),
        ),
        modes=("Train", "Car/cab", "Car/cab", "Car/cab"),
        discover_stop="Gangtok",
        expenses=(
            Expense("Campus to Patna Junction", "Transport", 880, "2026-11-12T06:30", "Aman", CAMPUS),
            Expense("Train tickets to New Jalpaiguri", "Transport", 4800, "2026-11-12T09:15", "Riya", "Patna", fixed=True),
            Expense("Gangtok guesthouse · 2 nights", "Stay", 7600, "2026-11-13T15:00", "Aman", "Gangtok", fixed=True),
            Expense("Momos and thukpa on MG Marg", "Food", 1360, "2026-11-13T19:00", "Neha", "Gangtok"),
            Expense("Rumtek round-trip cab", "Transport", 2250, "2026-11-14T12:15", "Karan", "Gangtok", exact_shares=(750, 500, 500, 500)),
            Expense("Buddha Park visit", "Activities", 480, "2026-11-15T15:15", "Riya", "Ravangla"),
            Expense("Pelling homestay", "Stay", 4200, "2026-11-16T14:00", "Karan", "Pelling", fixed=True),
        ),
        memories=(
            Memory("Gangtok", "2026-11-13T19:45", "Riya", "We shared momos on MG Marg while light rain emptied the benches."),
            Memory("Ravangla", "2026-11-15T16:00", "Karan", "Clouds lifted just long enough for the group photo at Buddha Park."),
            Memory("Pelling", "2026-11-17T07:10", "Neha", "We took our tea outside to watch the hills brighten."),
        ),
    ),
    "iitp-arunachal": Itinerary(
        name="Arunachal Monastery Trail",
        start="2026-10-08",
        stops=(
            Stop("Guwahati", "2026-10-09T08:45", "2026-10-10T06:30", "Meet at the station, stock up for the mountain drive, and collect the cab."),
            Stop("Bomdila", "2026-10-10T16:00", "2026-10-11T09:00", "Overnight stop to break up the drive.", ("Bomdila Upper Gompa",)),
            Stop("Dirang", "2026-10-11T11:00", "2026-10-12T07:00", "Visit the valley in the afternoon and stay overnight.", ("Sangti Valley",)),
            Stop("Tawang", "2026-10-12T14:00", "2026-10-14T08:30", "Two nights in Tawang. Check official permit and road guidance before travel.", ("Tawang Monastery", "Tawang War Memorial")),
        ),
        modes=("Train", "Car/cab", "Car/cab", "Car/cab"),
        discover_stop="Tawang",
        expenses=(
            Expense("Train tickets to Guwahati", "Transport", 5100, "2026-10-08T10:00", "Aman", "Patna", fixed=True, travelers=TRAVELERS[:3]),
            Expense("Guwahati group dinner", "Food", 1580, "2026-10-09T19:15", "Neha", "Guwahati"),
            Expense("Mountain cab deposit", "Transport", 9200, "2026-10-10T06:30", "Riya", "Guwahati", fixed=True),
            Expense("Bomdila rooms", "Stay", 4000, "2026-10-10T17:00", "Karan", "Bomdila", fixed=True),
            Expense("Dirang homestay", "Stay", 4600, "2026-10-11T13:00", "Neha", "Dirang", fixed=True),
            Expense("Tawang guesthouse · 2 nights", "Stay", 6800, "2026-10-12T15:00", "Aman", "Tawang", fixed=True),
            Expense("Thukpa and momos in Tawang", "Food", 1490, "2026-10-12T19:00", "Riya", "Tawang", exact_shares=(420, 390, 380, 300)),
            Expense("Shared road snacks", "Food", 310, "2026-10-13T10:30", "Karan"),
        ),
        memories=(
            Memory("Dirang", "2026-10-11T16:15", "Neha", "We stopped beside the river in Sangti Valley and listened to the water."),
            Memory("Tawang", "2026-10-13T10:30", "Aman", "We spent a quiet morning in the monastery courtyard before walking back to town."),
        ),
        neha_joins="2026-10-09T10:00",
    ),
    "iitp-rajasthan": Itinerary(
        name="Rajasthan Forts & Desert",
        start="2026-11-22",
        stops=(
            Stop("Jaipur", "2026-11-23T09:00", "2026-11-25T08:30", "Two nights in Jaipur with an Old City walk and a morning at Amber.", ("Hawa Mahal", "Jantar Mantar", "Amber Palace")),
            Stop("Jodhpur", "2026-11-25T14:30", "2026-11-27T09:00", "Explore the fort and spend an evening around the old market.", ("Mehrangarh Fort", "Sardar Market")),
            Stop("Jaisalmer", "2026-11-27T14:30", "2026-11-29T09:00", "Visit the fort and keep one evening for the dunes.", ("Jaisalmer Fort", "Sam Sand Dunes")),
        ),
        modes=("Train", "Train", "Car/cab"),
        discover_stop="Jaipur",
        expenses=(
            Expense("Campus to station cab", "Transport", 960, "2026-11-22T06:45", "Karan", CAMPUS),
            Expense("Train tickets to Jaipur", "Transport", 5600, "2026-11-22T10:00", "Aman", "Patna", fixed=True),
            Expense("Jaipur hostel · 2 nights", "Stay", 5800, "2026-11-23T12:00", "Riya", "Jaipur", fixed=True),
            Expense("Rajasthani thali lunch", "Food", 1880, "2026-11-24T13:00", "Neha", "Jaipur", exact_shares=(540, 500, 460, 380)),
            Expense("Mehrangarh outing", "Activities", 1720, "2026-11-26T10:30", "Karan", "Jodhpur"),
            Expense("Jodhpur to Jaisalmer cab", "Transport", 5200, "2026-11-27T10:00", "Aman", "Jodhpur", fixed=True),
            Expense("Jaisalmer guesthouse and dunes outing", "Stay", 8400, "2026-11-27T16:00", "Riya", "Jaisalmer", fixed=True),
            Expense("Market souvenirs", "Shopping", 920, "2026-11-28T12:00", "Neha", "Jaisalmer", travelers=("Riya", "Neha")),
        ),
        memories=(
            Memory("Jaipur", "2026-11-24T08:30", "Neha", "We compared sketches of the Hawa Mahal windows over breakfast."),
            Memory("Jodhpur", "2026-11-26T12:00", "Karan", "The blue houses looked like a patchwork from the fort ramparts."),
            Memory("Jaisalmer", "2026-11-28T18:00", "Aman", "We stayed on the dunes until the sky turned copper."),
        ),
    ),
    "iitp-odisha": Itinerary(
        name="Odisha Coastal Triangle",
        start="2026-09-16",
        stops=(
            Stop("Bhubaneswar", "2026-09-17T09:30", "2026-09-18T08:45", "Spend the first day on the city's temple and heritage sites.", ("Mukteswar Temple", "Dhauli Shanti Stupa")),
            Stop("Konark", "2026-09-18T11:00", "2026-09-18T16:00", "Stop for the Sun Temple and lunch before continuing to Puri.", ("Konark Sun Temple",)),
            Stop("Puri", "2026-09-18T17:30", "2026-09-20T09:30", "Two nights in Puri. Start early for the beach and leave an evening for the market.", ("Golden Beach", "Jagannath Temple")),
        ),
        modes=("Train", "Car/cab", "Car/cab"),
        discover_stop="Puri",
        expenses=(
            Expense("Train tickets to Bhubaneswar", "Transport", 4200, "2026-09-16T10:00", "Riya", "Patna", fixed=True),
            Expense("Bhubaneswar guesthouse", "Stay", 3600, "2026-09-17T12:00", "Aman", "Bhubaneswar", fixed=True),
            Expense("Konark stopover cab", "Transport", 3400, "2026-09-18T08:50", "Karan", "Bhubaneswar", fixed=True),
            Expense("Konark visit and guide", "Activities", 1080, "2026-09-18T11:30", "Neha", "Konark", exact_shares=(300, 300, 260, 220)),
            Expense("Puri guesthouse · 2 nights", "Stay", 5800, "2026-09-18T18:30", "Riya", "Puri", fixed=True),
            Expense("Group dinner near the beach", "Food", 1760, "2026-09-19T19:15", "Aman", "Puri"),
        ),
        memories=(
            Memory("Konark", "2026-09-18T12:15", "Karan", "We spent most of the visit spotting details in the stone wheels."),
            Memory("Puri", "2026-09-19T06:00", "Neha", "Our sunrise walk ended with wet shoes and chai on the way back."),
        ),
        closed="2026-09-20T17:00",
    ),
    "iitp-varanasi": Itinerary(
        name="Varanasi & Sarnath Weekend",
        start="2026-11-06",
        stops=(
            Stop("Varanasi", "2026-11-06T15:00", "2026-11-08T08:30", "Stay near the old city for two nights, with an early ghat walk and breakfast in the lanes.", ("Dashashwamedh Ghat", "Assi Ghat", "Kachori Gali")),
            Stop("Sarnath", "2026-11-08T09:30", "2026-11-08T13:00", "Visit the stupa and pause for lunch before crossing to Ramnagar.", ("Dhamek Stupa",)),
            Stop("Ramnagar", "2026-11-08T14:15", "2026-11-08T17:00", "Final stop at the fort and riverside.", ("Ramnagar Fort",)),
        ),
        modes=("Train", "Car/cab", "Car/cab"),
        discover_stop="Varanasi",
        expenses=(
            Expense("Train tickets to Varanasi", "Transport", 2640, "2026-11-06T09:45", "Aman", "Patna", fixed=True),
            Expense("Old City guesthouse · 2 nights", "Stay", 5400, "2026-11-06T16:00", "Neha", "Varanasi", fixed=True),
            Expense("Kachori and jalebi breakfast", "Food", 560, "2026-11-07T08:30", "Riya", "Varanasi", exact_shares=(150, 150, 140, 120)),
            Expense("Morning boat ride", "Activities", 1600, "2026-11-07T09:15", "Karan", "Varanasi"),
            Expense("Sarnath visit", "Activities", 420, "2026-11-08T10:15", "Aman", "Sarnath", travelers=TRAVELERS[:3]),
            Expense("Ramnagar cab and parking", "Transport", 1140, "2026-11-08T14:30", "Riya", "Ramnagar", travelers=TRAVELERS[:3]),
        ),
        memories=(
            Memory("Varanasi", "2026-11-07T09:40", "Karan", "From the boat we watched the ghats fill up one staircase at a time."),
            Memory("Sarnath", "2026-11-08T11:00", "Riya", "The courtyard was quiet just before lunch, so we stayed a little longer."),
            Memory("Ramnagar", "2026-11-08T16:00", "Aman", "We could see the city across the river while we waited for the cab."),
        ),
        neha_leaves="2026-11-08T08:00",
    ),
}


def build_demo_trip(itinerary):
    """Materialize an ``Itinerary`` specification into an editable trip dictionary."""
    start = itinerary.start
    joined = d.instant(f"{start}T06:00", ZONE)
    members = {name: d.member(name, joined) for name in TRAVELERS}
    if itinerary.neha_joins:
        members["Neha"]["joined"] = d.instant(itinerary.neha_joins, ZONE)
    if itinerary.neha_leaves:
        members["Neha"]["left"] = d.instant(itinerary.neha_leaves, ZONE)

    departure = (
        Stop(CAMPUS, f"{start}T06:00", f"{start}T06:45", "Meet on campus before taking the group cab to Patna Junction."),
        Stop("Patna", f"{start}T08:30", f"{start}T09:30", "Allow time to regroup and board at Patna Junction."),
    )
    end = itinerary.stops[-1].departure[:10]
    trip = d.new_trip(itinerary.name, members["Aman"], CAMPUS, itinerary.stops[-1].name, start, end, "INR", ZONE)
    stops = {
        stop.name: {**d.stop(stop.name), "arrival": stop.arrival, "departure": stop.departure,
                    "notes": stop.notes, "saved": list(stop.saved)}
        for stop in departure + itinerary.stops
    }
    trip.update(
        members=list(members.values()),
        stops=list(stops.values()),
        modes=["Car/cab", *itinerary.modes],
        demo_collection=COLLECTION,
        discover_stop=stops[itinerary.discover_stop]["id"],
    )
    for entry in itinerary.expenses:
        form = MultiDict({
            "title": entry.title, "category": entry.category, "amount": str(entry.rupees),
            "when": entry.when, "payer": members[entry.payer]["id"], "fixed": entry.fixed,
            "stop": stops[entry.stop]["id"] if entry.stop else "",
            "participants": [members[name]["id"] for name in entry.travelers],
            "split": "Exact" if entry.exact_shares else "Equal",
        })
        for name, amount in zip(entry.travelers, entry.exact_shares):
            form[f"exact_{members[name]['id']}"] = str(amount)
        d.add_expense(trip, trip["admin"], form)
    for memory in itinerary.memories:
        trip["memories"].append({
            "stop": stops[memory.stop]["id"], "when": d.instant(memory.when, ZONE),
            "author": members[memory.author]["id"], "text": memory.text,
        })
    if itinerary.closed:
        trip["closed"] = d.instant(itinerary.closed, ZONE)
    return trip
