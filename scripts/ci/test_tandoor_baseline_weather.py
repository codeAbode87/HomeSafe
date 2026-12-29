"""Exercise the baseline weather fixture on loopback, without Android or external services."""
from datetime import datetime, timedelta
from http.client import HTTPConnection
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

if __package__:
    from . import tandoor_baseline_weather as weather
else:
    import tandoor_baseline_weather as weather


ROOT = Path(__file__).resolve().parents[2]
API = Path("features/weather/src/commonMain/kotlin/com/meticulouscreations/homesafe/weather/data/WeatherApis.kt")
ORIGINAL = (ROOT / API).read_text()
ORIGINS = ("https://api.open-meteo.com", "https://air-quality-api.open-meteo.com",
           "https://geocoding-api.open-meteo.com", "https://api.weather.gov")
DENVER = ZoneInfo("America/Denver")
LOCATION = dict(latitude="39.74", longitude="-104.99")


def variables(name):
    # Use the literal lists requested by OpenMeteoApi rather than a subset.
    source = ORIGINAL.split("private const val " + name.upper() + "_VARIABLES =", 1)[1]
    return "".join(re.findall(r'"([^"]+)"', source.split("\n        private", 1)[0].split("\n    }", 1)[0]))


def forecast_query():
    return dict(LOCATION, timeformat="unixtime", timezone="auto", forecast_days=10, past_days=1,
                minutely_15="precipitation,snowfall", past_minutely_15=1, forecast_minutely_15=13,
                current=variables("current"), hourly=variables("hourly"), daily=variables("daily"))


class WeatherSource(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.api = self.root / API
        self.api.parent.mkdir(parents=True)
        self.api.write_text(ORIGINAL)

    def test_rewrites_only_the_four_clients_in_a_fresh_copy(self):
        self.assertFalse(weather.fixture_staged(self.root))
        weather.stage(self.root)
        self.assertTrue(weather.fixture_staged(self.root))
        expected = ORIGINAL
        for origin in ORIGINS:
            expected = expected.replace(origin, "http://10.0.2.2:8972")
        self.assertEqual(self.api.read_text(), expected)
        with self.assertRaises(ValueError):
            weather.stage(self.root)
        self.assertEqual((ROOT / API).read_text(), ORIGINAL)

    def test_rejects_drift_before_writing_any_endpoint(self):
        for origin in ORIGINS:
            with self.subTest(origin=origin):
                drift = ORIGINAL.replace(origin, "https://changed.invalid")
                self.api.write_text(drift)
                with self.assertRaises(ValueError):
                    weather.stage(self.root)
                self.assertEqual(self.api.read_text(), drift)

    def test_partial_rewrite_and_duplicate_origins_never_count_as_staged(self):
        declaration = next(line for line in ORIGINAL.splitlines() if "private const val FORECAST_BASE" in line)
        for text in (ORIGINAL.replace(ORIGINS[0], "http://10.0.2.2:8972"), ORIGINAL + declaration + "\n"):
            self.api.write_text(text)
            with self.assertRaises(ValueError):
                weather.fixture_staged(self.root)
            with self.assertRaises(ValueError):
                weather.stage(self.root)
            self.assertEqual(self.api.read_text(), text)

    def test_rejects_links_and_non_archive_inputs(self):
        for name in (".git", ".gradle", ".tandoor", "tandoor.lock"):
            marker = self.root / name
            marker.touch()
            with self.subTest(name=name), self.assertRaises(ValueError):
                weather.stage(self.root)
            marker.unlink()
        target = self.root / "original.kt"
        self.api.rename(target)
        self.api.symlink_to(target)
        with self.assertRaises(ValueError):
            weather.stage(self.root)
        self.api.unlink()
        self.api.hardlink_to(target)
        with self.assertRaises(ValueError):
            weather.stage(self.root)
        self.assertEqual(target.read_text(), ORIGINAL)


class WeatherForecast(unittest.TestCase):
    def check_report(self, data, now):
        self.assertEqual(data["timezone"], "America/Denver")
        self.assertEqual(data["utc_offset_seconds"], int(now.utcoffset().total_seconds()))
        current = data["current"]
        self.assertEqual(current["time"], int(now.timestamp()) // 900 * 900)
        self.assertIsInstance(current["temperature_2m"], (int, float))
        self.assertIs(type(current["weather_code"]), int)
        self.assertIn(current["is_day"], (0, 1))
        # WeatherReport.daysFromToday uses the last day beginning before now.
        # HourlyDto truncates at the first missing temperature. DailyDto drops
        # any day missing its high or low. Check both across DST boundaries.
        start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
        days = [int((start + timedelta(days=i)).timestamp()) for i in range(12)]
        self.assertEqual(data["daily"]["time"], days[:11])
        self.assertEqual(data["hourly"]["time"], list(range(days[0], days[11], 3600)))
        self.assertEqual(data["minutely_15"]["time"], [current["time"] + i * 900 for i in range(-1, 13)])
        for section in ("current", "minutely_15", "hourly", "daily"):
            self.assertLessEqual(set(forecast_query()[section].split(",")), set(data[section]))
        for section in ("minutely_15", "hourly", "daily"):
            fields = data[section]
            for name, series in fields.items():
                self.assertEqual(len(series), len(fields["time"]), (section, name))
        for section, name in (("hourly", "temperature_2m"), ("daily", "temperature_2m_min"),
                              ("daily", "temperature_2m_max")):
            self.assertTrue(all(isinstance(v, (int, float)) for v in data[section][name]))

    def test_mapper_has_yesterday_today_and_nine_more_days_across_clock_changes(self):
        for day in ((2026, 3, 8), (2026, 11, 1), (2026, 12, 31)):
            for hour in (0, 23):
                with self.subTest(day=day, hour=hour):
                    now = datetime(*day, hour, 59, 59, tzinfo=DENVER)
                    self.check_report(weather.forecast(int(now.timestamp())), now)


class WeatherServer(unittest.TestCase):
    def request(self, path, params, *, expected=200):
        # HTTPConnection ignores proxy settings and never follows a redirect.
        connection = HTTPConnection("127.0.0.1", 8972, timeout=3)
        try:
            connection.request("GET", path + "?" + urlencode(params, doseq=True))
            response = connection.getresponse()
            body = response.read()
            self.assertEqual(response.status, expected)
            if expected == 200:
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                return json.loads(body)
        finally:
            connection.close()

    def search(self, name="denver", **kwargs):
        return self.request("/v1/search", dict(name=name, count=12, language="en", format="json"), **kwargs)

    def test_requires_denver_search_and_forecast(self):
        with weather.weather_server() as server:
            with self.assertRaises(ValueError):
                server.verify()
            self.assertEqual(self.search("de")["results"], [])
            self.request("/v1/forecast", forecast_query(), expected=400)
            with self.assertRaises(ValueError):
                server.verify()
            place, = self.search()["results"]
            self.assertTrue(server.searched.wait(timeout=1))
            self.assertEqual(place["name"], "Denver")
            self.assertEqual({k: format(place[k], ".2f") for k in LOCATION}, LOCATION)
            with self.assertRaises(ValueError):
                server.verify()
            air = self.request("/v1/air-quality", dict(LOCATION, current="us_aqi,pm2_5,pm10,ozone,nitrogen_dioxide",
                                                       timeformat="unixtime"))
            self.assertIsInstance(air["current"]["us_aqi"], (int, float))
            alerts = self.request("/alerts/active", dict(point="39.74,-104.99", status="actual",
                                                         message_type="alert,update"))
            self.assertEqual(alerts["features"], [])
            with self.assertRaises(ValueError):
                server.verify()
            report = self.request("/v1/forecast", forecast_query())
            self.assertEqual(report["timezone"], "America/Denver")
            self.assertTrue(server.served.wait(timeout=1))
            server.verify()

    def test_invalid_requests_cannot_qualify_the_capture(self):
        with weather.weather_server() as server:
            self.search("other", expected=400)
            self.search(["denver", "other"], expected=400)
            self.search("Denver")
            self.assertTrue(server.searched.wait(timeout=1))
            self.request("/v1/air-quality", dict(LOCATION, longitude="-100"), expected=400)
            self.request("/alerts/active", dict(point="0,0", status="actual", message_type="alert,update"), expected=400)
            self.request("/alerts/active", dict(point="39.74,-104.99", status="test", message_type="alert,update"),
                         expected=400)
            self.request("/unexpected", LOCATION, expected=400)
            for changes in (dict(latitude="0"), dict(longitude="-104.98"), dict(timeformat="iso8601"),
                            dict(forecast_days=1), dict(past_days=0), dict(timezone="UTC"),
                            dict(latitude=["39.74", "0"])):
                with self.subTest(changes=changes):
                    self.request("/v1/forecast", {**forecast_query(), **changes}, expected=400)
            with self.assertRaises(ValueError):
                server.verify()
