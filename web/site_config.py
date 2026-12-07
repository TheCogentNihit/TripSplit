"""Public branding and homepage settings."""

SITE = {
    "name": "TripSplit",
    "initials": "TS",
    "description": "Plan your route, discover places, and split trip expenses together.",
    "caption": "Plan your route, track expenses, and save memories. Choose a shape to open a trip tool.",
    "logo": "assets/profile-portrait.webp",
    "favicon": "favicon.ico",
    "autoplay": True,
    "frame_interval_ms": 2187,
    # Each tile has a shape, an existing trip tab, and a homepage label.
    "tiles": (
        ("green", "Route", "Route"),
        ("yellow", "Expenses", "Expenses"),
        ("red", "Map", "Map"),
        ("gray", "Memories", "Memories"),
        ("blue", "Settlement", "Settlement"),
        ("black", "Discover", "Discover"),
    ),
}
