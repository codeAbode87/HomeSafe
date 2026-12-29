"""Denver responses for the disposable emulator qualification build only."""

import json
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

WEATHER_API = Path("features/weather/src/commonMain/kotlin/com/meticulouscreations/homesafe/weather/data/WeatherApis.kt")
PORT = 8972
BASE_URL = f"http://10.0.2.2:{PORT}"
ORIGINS = {
    "FORECAST_BASE": "https://api.open-meteo.com",
    "AIR_BASE": "https://air-quality-api.open-meteo.com",
    "GEOCODING_BASE": "https://geocoding-api.open-meteo.com",
    "BASE": "https://api.weather.gov",
}
DENVER = dict(name="Denver", country="United States", admin1="Colorado", latitude=39.74, longitude=-104.99)


def stage(root: Path) -> None:
    """Redirect just the four provider constants before importing the clean archive."""
    if root.is_symlink():
        raise ValueError("Unexpected archive link")
    root = root.resolve()
    source = root / WEATHER_API
    if (source.resolve() != source or not source.is_file()
            or source.stat().st_nlink != 1
            or any(os.path.lexists(parent / ".git") for parent in source.parents)
            or any(os.path.lexists(root / marker) for marker in ("tandoor.lock", ".tandoor", ".gradle"))):
        raise ValueError("Expected a fresh disposable weather source archive")
    lines = source.read_bytes().splitlines(keepends=True)
    for name, origin in ORIGINS.items():
        line = _declaration(lines, name)
        if line != _constant(name, origin):
            raise ValueError("Unexpected weather provider declaration")
        lines[lines.index(line)] = _constant(name, BASE_URL)
    source.write_bytes(b"".join(lines))


def _constant(name, origin):
    return f'        private const val {name} = "{origin}"\n'.encode()


def _declaration(lines, name):
    prefix = f"        private const val {name} = ".encode()
    matches = [line for line in lines if line.startswith(prefix)]
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous weather provider declaration")
    return matches[0]


def fixture_staged(root: Path) -> bool:
    source = root.resolve() / WEATHER_API
    if root.is_symlink() or source.resolve() != source or not source.is_file() or source.stat().st_nlink != 1:
        raise ValueError("Expected a regular weather source")
    lines = source.read_bytes().splitlines(keepends=True)
    declarations = [_declaration(lines, name) for name in ORIGINS]
    if declarations == [_constant(name, BASE_URL) for name in ORIGINS]:
        return True
    if declarations != [_constant(name, origin) for name, origin in ORIGINS.items()]:
        raise ValueError("Unexpected weather provider declaration")
    return False


def forecast(timestamp: int) -> dict:
    """Open-Meteo Unix times, including yesterday and the local DST transition if any."""
    zone = ZoneInfo("America/Denver")
    now = datetime.fromtimestamp(timestamp, zone)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0, fold=0)
    days = [midnight + timedelta(days=i) for i in range(-1, 10)]
    quarter = timestamp // 900 * 900

    def conditions(at):
        hour = datetime.fromtimestamp(at, zone).hour
        day = int(7 <= hour < 18)
        temp = 18 if day else 9
        return dict(time=at, temperature_2m=temp, apparent_temperature=temp - 1, relative_humidity_2m=55,
                    dew_point_2m=3, is_day=day, weather_code=1, precipitation=0, cloud_cover=18,
                    pressure_msl=1015, visibility=16000, wind_speed_10m=8, wind_direction_10m=230,
                    wind_gusts_10m=14, uv_index=4 * day)

    def daily(day):
        def at(hour):
            return int(day.replace(hour=hour).timestamp())

        return dict(time=at(0), weather_code=1, temperature_2m_max=18, temperature_2m_min=9,
                    apparent_temperature_max=17, apparent_temperature_min=8, sunrise=at(7), sunset=at(18),
                    moonrise=at(19), moonset=at(6), uv_index_max=4, precipitation_sum=0, rain_sum=0,
                    showers_sum=0, snowfall_sum=0, precipitation_hours=0, precipitation_probability_max=5,
                    wind_speed_10m_max=8, wind_gusts_10m_max=14, wind_direction_10m_dominant=230)

    def columns(rows):
        return {key: [row[key] for row in rows] for key in rows[0]}

    hours = range(int(days[0].timestamp()), int((days[-1] + timedelta(days=1)).timestamp()), 3600)
    return dict(timezone=zone.key, utc_offset_seconds=int(now.utcoffset().total_seconds()),
                current=conditions(quarter), daily=columns([daily(day) for day in days]),
                hourly=columns([dict(conditions(at), precipitation_probability=5, snowfall=0) for at in hours]),
                minutely_15=dict(time=[quarter + 900 * i for i in range(-1, 13)],
                                 precipitation=[0] * 14, snowfall=[0] * 14))


class _Server(ThreadingHTTPServer):
    # The emulator can abandon a request as the search box changes. Never log URLs.
    def handle_error(self, request, client_address):
        pass

    def verify(self):
        if not self.served.wait(timeout=0.1):
            raise ValueError("Expected a Denver search followed by a fresh Denver forecast")

    def response(self, target):
        url = urlsplit(target)
        params = parse_qs(url.query, strict_parsing=True, keep_blank_values=True, max_num_fields=24)
        if url.scheme or url.netloc or url.fragment or any(len(v) != 1 for v in params.values()):
            raise ValueError
        args = {k: v[0] for k, v in params.items()}
        if url.path == "/v1/search":
            query = args.get("name", "").casefold()
            if len(query) >= 2 and "denver".startswith(query):
                if query == "denver":
                    return dict(results=[DENVER]), self.searched
                return dict(results=[]), None
        if (url.path == "/alerts/active" and args.get("point") == "39.74,-104.99"
                and args.get("status") == "actual" and args.get("message_type") == "alert,update"):
            return dict(features=[]), None
        if args.get("latitude") == "39.74" and args.get("longitude") == "-104.99":
            if url.path == "/v1/air-quality":
                return dict(current=dict(us_aqi=35, pm2_5=6, pm10=14, ozone=55, nitrogen_dioxide=8)), None
            if (url.path == "/v1/forecast" and self.searched.is_set()
                    and args.get("timeformat") == "unixtime" and args.get("timezone") == "auto"
                    and args.get("past_days") == "1" and args.get("forecast_days") == "10"):
                report = forecast(int(time.time()))
                if args.get("past_minutely_15") != "1" or args.get("forecast_minutely_15") != "13":
                    raise ValueError
                for section in ("current", "minutely_15", "hourly", "daily"):
                    if set(args.get(section, "").split(",")) != report[section].keys() - {"time"}:
                        raise ValueError
                return report, self.served
        raise ValueError


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        try:
            response, evidence = self.server.response(self.path)
        except ValueError:
            self.send_error(400)
            return
        body = json.dumps(response).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        if evidence is not None:
            evidence.set()


@contextmanager
def weather_server():
    """Keep evidence local to this capture, including when the port is reused."""
    try:
        server = _Server(("127.0.0.1", PORT), _Handler)
    except OSError:
        raise ValueError("Weather fixture unavailable") from None
    with server:
        server.searched = threading.Event()
        server.served = threading.Event()
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()
