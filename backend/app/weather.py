"""Tomorrow's temperature from Open-Meteo (free, no API key)."""
import os
from datetime import date

import httpx


def fetch_max_temp(day: date) -> float | None:
    """Returns None when the forecast is unavailable, so the caller can fall back."""
    try:
        response = httpx.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": os.getenv("RESTAURANT_LAT", "38.72"),
                "longitude": os.getenv("RESTAURANT_LON", "-9.14"),
                "daily": "temperature_2m_max",
                "timezone": "auto",
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
            },
            timeout=5,
        )
        response.raise_for_status()
        return response.json()["daily"]["temperature_2m_max"][0]
    except (httpx.HTTPError, KeyError, IndexError, ValueError):
        return None
