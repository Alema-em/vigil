"""Home cities with coordinates and IANA time zones."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class City:
    name: str
    lat: float
    lon: float
    timezone: str


CITIES: tuple[City, ...] = (
    City("New York", 40.7128, -74.0060, "America/New_York"),
    City("Los Angeles", 34.0522, -118.2437, "America/Los_Angeles"),
    City("Chicago", 41.8781, -87.6298, "America/Chicago"),
    City("Houston", 29.7604, -95.3698, "America/Chicago"),
    City("Phoenix", 33.4484, -112.0740, "America/Phoenix"),
    City("Philadelphia", 39.9526, -75.1652, "America/New_York"),
    City("San Antonio", 29.4241, -98.4936, "America/Chicago"),
    City("San Diego", 32.7157, -117.1611, "America/Los_Angeles"),
    City("Dallas", 32.7767, -96.7970, "America/Chicago"),
    City("San Jose", 37.3382, -121.8863, "America/Los_Angeles"),
    City("Austin", 30.2672, -97.7431, "America/Chicago"),
    City("Seattle", 47.6062, -122.3321, "America/Los_Angeles"),
    City("Denver", 39.7392, -104.9903, "America/Denver"),
    City("Miami", 25.7617, -80.1918, "America/New_York"),
    City("Boston", 42.3601, -71.0589, "America/New_York"),
    City("Atlanta", 33.7490, -84.3880, "America/New_York"),
)

# Cities used as "far away" destinations for takeover / impossible travel.
REMOTE_CITIES: tuple[City, ...] = (
    City("London", 51.5074, -0.1278, "Europe/London"),
    City("Tokyo", 35.6762, 139.6503, "Asia/Tokyo"),
    City("Sydney", -33.8688, 151.2093, "Australia/Sydney"),
    City("Sao Paulo", -23.5505, -46.6333, "America/Sao_Paulo"),
    City("Dubai", 25.2048, 55.2708, "Asia/Dubai"),
    City("Cape Town", -33.9249, 18.4241, "Africa/Johannesburg"),
)


def city_by_name(name: str) -> City:
    for city in (*CITIES, *REMOTE_CITIES):
        if city.name == name:
            return city
    raise KeyError(name)
