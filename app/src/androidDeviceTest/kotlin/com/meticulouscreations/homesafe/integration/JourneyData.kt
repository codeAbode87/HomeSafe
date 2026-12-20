package com.meticulouscreations.homesafe.integration

internal fun AppJourney.seedBudget() {
    server.relayState.edit {
        workbook = """{"title":"Household budget","fetched_at":1791374000,"sheets":[{"title":"Home","values":[
            ["Monthly Cash Flow"],["Monthly Combined Income",6200],["Total Monthly Expenses",4700],
            ["Net Monthly Profit",1500],["Total Assets",40000],[],
            ["Date","Monthly Expenses","Monthly Income","Monthly Profit","Total Assets","Debt"],
            [45700,-4400,5500,1100,32500,-2400],[45800,-4600,5800,1200,36000,-2100],
            [45900,-4700,6200,1500,40000,-1700]]}]}"""
        budget = """
        {"configured":true,"environment":"sandbox","month":"2026-10","today":"2026-10-07","day":7,"days_in_month":31,
         "synced_at":1791374000.0,"changed_at":1791360000.5,"syncing":false,"next_sync_at":1791377600.0,"ready":true,
         "cards":[{"key":"Summit Bank Voyager 4410","institution_id":"item-1","institution":"Summit Bank","name":"Voyager","mask":"4410","role":"split",
                   "balance":812.4,"limit":10000,"error":"ITEM_LOGIN_REQUIRED","needs_relink":true,"transactions":true,
                   "holders":[{"mark":"7726","count":38,"person":null},{"mark":"4410","count":12,"person":"Alex"}]},
                  {"key":"Northwind Platinum 2207","institution_id":"item-2","institution":"Northwind","name":"Platinum","mask":"","role":null,
                   "balance":null,"limit":null,"error":null,"needs_relink":false,"transactions":false}],
         "config":{"people":["Alex","Sam"],"limits":{"total":4500.0,"people":{"Alex":1200.0,"Sam":null},"family":2100.0},
                   "roles":{"Summit Bank Voyager 4410":"split"},"card_paid_lines":["Groceries"],"alerts":{"total":true,"savings":false,"buckets":true,"lines":true},
                   "sheet":{"take_home":14170.0,"bills_off_card":9000.0,"at":1791370000.0},"rules":[{"merchant":"warehouse club","bucket":"person:Sam"}]},
         "savings_line":5170.0,"spent":310.55,"pending":54.2,
         "buckets":[{"id":"person:Alex","kind":"person","name":"Alex","spent":40.1,"limit":1200.0,"count":1},
                    {"id":"family","kind":"family","name":null,"spent":100.0,"limit":2100.0,"count":1},
                    {"id":"unassigned","kind":"unassigned","name":null,"spent":170.45,"limit":null,"count":2}],
         "daily":[{"date":"2026-10-01","spent":120.5},{"date":"2026-10-02","spent":0.0},{"date":"2026-10-03","spent":190.05}],
         "categories":[{"id":"FOOD_AND_DRINK","spent":210.2,"count":3}],
         "merchants":[{"name":"Warehouse Club","spent":116.25,"count":2}],
         "transactions":[
           {"id":"t1","date":"2026-10-03","amount":54.2,"name":"Warehouse Club","merchant":"warehouse club","category":"GENERAL_MERCHANDISE","pending":true,
            "card":"Summit Bank Voyager 4410","bucket":"person:Sam","source":"rule","kind":"spend","remembered":true},
           {"id":"t2","date":"2026-10-01","amount":-12.0,"name":"Luna Pizzeria","merchant":"luna pizzeria","category":null,"pending":false,
            "card":"Summit Bank Voyager 4410","bucket":null,"source":"none","kind":"refund","remembered":false}],
         "history":[{"month":"2026-09","spent":4100.0,"days":30}],"alerts_sent":["total_80"]}
        """.trimIndent()
    }
}

internal fun AppJourney.seedWeather() {
    state.edit {
        weatherResponses["/data/gis/images/4326/mrms/lcref.json"] = """{"meta":{"end_valid":"2026-10-09T22:07:00Z"}}"""
        weatherResponses["/v1/search"] = """{"results":[{"name":"Portland","latitude":45.52,"longitude":-122.68,"admin1":"Oregon","country":"United States"}]}"""
        weatherResponses["/v1/forecast"] = forecastAt(System.currentTimeMillis() / 3_600_000 * 3600)
    }
}

private fun forecastAt(t: Long) = """
        {
          "latitude": 45.52, "longitude": -122.68, "generationtime_ms": 0.91, "utc_offset_seconds": -25200,
          "timezone": "America/Los_Angeles", "timezone_abbreviation": "GMT-7", "elevation": 15.0,
          "current_units": {"time": "unixtime", "temperature_2m": "°C"},
          "current": {
            "time": ${t + 1800}, "interval": 900, "temperature_2m": 14.3, "apparent_temperature": 12.9,
            "relative_humidity_2m": 71.0, "dew_point_2m": 9.1, "is_day": 0, "weather_code": 61, "precipitation": 0.2,
            "cloud_cover": 100, "pressure_msl": 1012.4, "visibility": 24140.0, "wind_speed_10m": 11.2,
            "wind_direction_10m": 212, "wind_gusts_10m": 24.1, "uv_index": 0.0
          },
          "minutely_15": {
            "time": [${t + 1800}, ${t + 2700}, ${t + 3600}, ${t + 4500}],
            "precipitation": [0.0, 0.1, null, 0.4],
            "snowfall": [0.0, 0.0, 0.0, null]
          },
          "hourly": {
            "time": [$t, ${t + 3600}, ${t + 7200}, ${t + 10800}],
            "temperature_2m": [14.0, 13.5, null, 12.0],
            "apparent_temperature": [12.5, null, null, 10.0],
            "relative_humidity_2m": [71.0, 73.4, 75.0, 80.0],
            "dew_point_2m": [9.0, null, 8.0, 7.0],
            "precipitation_probability": [30, null, 80, 90],
            "precipitation": [0.0, 0.3, 1.2, 2.0],
            "snowfall": [0.0, 0.0, 0.0, 0.0],
            "weather_code": [3, null, 61, 63],
            "cloud_cover": [100, 90.6, 50, 20],
            "pressure_msl": [1012.0, 1011.5, 1011.0, 1010.0],
            "visibility": [24140.0, null, 20000.0, 10000.0],
            "wind_speed_10m": [11.2, 12.0, 13.0, 14.0],
            "wind_direction_10m": [212, 215.6, 220, 230],
            "wind_gusts_10m": [24.1, null, 30.0, 35.0],
            "uv_index": [0.0, null, 1.0, 2.0],
            "is_day": [0, null, 1, 1]
          },
          "daily": {
            "time": [${t - 86400}, $t, ${t + 86400}],
            "weather_code": [1, 80, 3],
            "temperature_2m_max": [18.0, 17.0, 16.0],
            "temperature_2m_min": [9.0, 10.0, 8.0],
            "apparent_temperature_max": [17.5, null, 15.0],
            "apparent_temperature_min": [8.0, 9.5, 7.0],
            "sunrise": [${t - 86400 + 26400}, 0, ${t + 86400 + 26400}],
            "sunset": [${t - 86400 + 66000}, 0, ${t + 86400 + 66000}],
            "moonrise": [null, 0, ${t + 86400 + 70000}],
            "moonset": [${t - 86400 + 30000}, null, 0],
            "uv_index_max": [5.5, 3.0, 4.0],
            "precipitation_sum": [0.0, 4.5, 1.0],
            "rain_sum": [0.0, 3.0, 0.0],
            "showers_sum": [0.0, 1.5, null],
            "snowfall_sum": [0.0, 0.0, 0.0],
            "precipitation_hours": [0.0, 6.0, 1.0],
            "precipitation_probability_max": [5, 85.5, 20],
            "wind_speed_10m_max": [21.0, 30.0, 18.0],
            "wind_gusts_10m_max": [34.0, 45.0, 28.0],
            "wind_direction_10m_dominant": [250, 190.4, 240]
          }
        }
""".trimIndent()
