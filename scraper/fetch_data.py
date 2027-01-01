#!/usr/bin/env python3
"""
waterwatch.criticalto.ca — national data scraper
Water supply intelligence for Canadian cities and international comparators.

ONE script. ONE workflow. All cities.

Cities (12):
  vancouver    — Metro Vancouver, BC
  victoria     — Greater Victoria, BC
  calgary      — Calgary, AB
  edmonton     — Edmonton, AB
  canmore      — Canmore, AB
  regina       — Regina, SK
  winnipeg     — Winnipeg, MB
  toronto      — Toronto, ON
  ottawa       — Ottawa, ON
  montreal     — Montréal, QC
  halifax      — Halifax, NS
  nyc          — New York City, NY (USA) — USGS + NYC DEP

Outputs: site/data/{city_key}.json for each city

Data sources:
  Canadian cities  — Environment Canada Datamart (HPFX mirror + dd.weather.gc.ca fallback)
                     WaterOffice real-time web service fallback for select stations
  NYC watershed    — USGS NWIS Instantaneous Values API (waterservices.usgs.gov)
  NYC reservoirs   — NYC DEP Reservoir Levels page (daily HTML scrape)
  NYC water quality — NYC Open Data / Socrata API (monthly, no key required)

Licence: Open Government Licence – Canada (Environment and Climate Change Canada)
         USGS data is public domain (US federal government)
         NYC DEP data is public domain (City of New York)
"""

import csv
import io
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# ── DATA SOURCES ──────────────────────────────────────────────────────────────

# Canada — Environment Canada Datamart
DATAMART_BASE     = "https://hpfx.collab.science.gc.ca/today/hydrometric/csv"
DATAMART_FALLBACK = "https://dd.weather.gc.ca/today/hydrometric/csv"

# Canada — WaterOffice real-time web service (fallback for stations not on HPFX hourly)
WATEROFFICE_RT    = "https://wateroffice.ec.gc.ca/services/real_time_data/csv/inline"

# USA — USGS NWIS Instantaneous Values API
USGS_IV_BASE      = "https://waterservices.usgs.gov/nwis/iv/"

# NYC — DEP reservoir levels (HTML scrape, updated daily)
NYC_DEP_RESERVOIRS = "https://www.nyc.gov/site/dep/water/reservoir-levels.page"

# NYC — Open Data / Socrata (no API key required)
NYC_OPENDATA_WQ   = "https://data.cityofnewyork.us/resource/bkwf-xfky.json"  # Drinking Water Quality


# ── CITY CONFIGS ──────────────────────────────────────────────────────────────

VANCOUVER = {
    "meta": {
        "city": "Metro Vancouver",
        "province": "BC",
        "operator": "Metro Vancouver Regional District",
        "population_served": 3000000,
        "per_capita_lpd": 384,
        "per_capita_lpd_source": "Metro Vancouver Drinking Water Management Plan: 384 L/person/day total use (2023)",
        "dashboard": "waterwatch.criticalto.ca/vancouver",
    },
    "stations": {
        "capilano":  {"id": "08GA010", "province": "BC", "name": "Capilano River above Intake",          "role": "primary_source"},
        "seymour":   {"id": "08GA030", "province": "BC", "name": "Seymour River at Seymour Falls",       "role": "primary_source"},
        "coquitlam": {"id": "08MH141", "province": "BC", "name": "Coquitlam River above Coquitlam Lake", "role": "primary_source"},
    },
    "source": {
        "type": "surface",
        "groundwater_pct": 0,
        "primary": "Capilano, Seymour, and Coquitlam watersheds (closed)",
        "watershed_protected": True,
        "wfi_risk": "low_moderate",
        "wfi_note": "Water supply areas are closed to public access to protect against pollution, erosion and fire",
    },
    "storage": {
        "reservoirs": {
            "capilano":  {"name": "Capilano Reservoir",  "max_dam3": None, "pct_of_target": None, "data_note": None},
            "seymour":   {"name": "Seymour Reservoir",   "max_dam3": None, "pct_of_target": None, "data_note": None},
            "coquitlam": {"name": "Coquitlam Reservoir", "max_dam3": None, "pct_of_target": None, "data_note": None},
        },
        "per_capita_dam3": None,
        "data_note": "Metro Vancouver does not publish reservoir volumes — only % of seasonal target",
        "last_updated": "2026-06-01",
        "source_url": "https://metrovancouver.org/services/water/reservoir-levels-water-use",
    },
    "treatment": {
        "plants": [
            {"name": "Seymour-Capilano Filtration Plant", "capacity_ml_day": 1800, "process": "direct filtration, UV, chlorination"},
            {"name": "Coquitlam WTP", "capacity_ml_day": 380, "process": "ozonation, UV, chlorination (380 = average daily treated, not rated capacity)"},
        ],
        "fluoridation": False,
        "fluoride_note": "Fluoride never added to Metro Vancouver water supply",
        "data_note": None,
    },
    "restriction": {
        "system": "formal",
        "system_url": "https://metrovancouver.org/services/water/water-restrictions",
        # Metro Vancouver restrictions only apply May 1 - Oct 15. Outside that window the
        # scraper reports "no seasonal restrictions" automatically (see apply_season()).
        # In season: update stage + last_verified whenever Metro Vancouver changes stage.
        "season_start": "05-01",
        "season_end":   "10-15",
        "stage": 1,
        "stage_label": "Stage 1",
        "start_date": "2026-09-01",
        "end_date": "2026-10-15",
        "fine_cad": 500,
        "prohibitions": ["lawn watering more than one morning per week"],
        "permitted": ["lawn watering one morning per week", "hand watering", "vegetable gardens"],
        "last_verified": "2026-12-19",
        "history_2026": [
            {"stage": 2, "from": "2026-05-01", "note": "Skipped Stage 1; snowpack 55% of normal"},
            {"stage": 3, "from": "2026-06-08", "note": "Stanley Park water supply tunnel work"},
            {"stage": 2, "from": "2026-07-16", "note": "Tunnel reopened"},
            {"stage": 1, "from": "2026-09-01", "note": "Eased for fall"},
            {"stage": 0, "from": "2026-10-15", "note": "Seasonal restrictions ended"},
        ],
    },
    "snowpack": {
        "pct_of_normal": 55,
        "reference": "April 1, 2026 provincial snow survey, as reported by the City of Vancouver; BC River Forecast Centre South Coast basin: 57% on April 1, 45% on May 1",
        "source": "City of Vancouver memo to Council, citing the April 1 provincial snow survey",
        "note": "2026 reading",
        "last_updated": "2026-04-01",
    },
    "risk": {
        "wfi_risk": "low_moderate",
        "infrastructure_risk": "low",
        "single_point_of_failure": None,
        "groundwater_dependency": False,
        "climate_note": "2026 snowpack was 55% of normal on April 1; restrictions ran Stage 2-3 through summer and ended Oct 15",
    },
    "use": {
        "per_capita_lpd": 384,
        "residential_pct": None,
        "industrial_pct": None,
        "commercial_pct": None,
        "major_industrial_users": None,
        "data_note": "Total use 384 L/person/day (2023); residential about 270 L/person/day. Sector split not yet sourced.",
    },
    "egress": {
        "treatment_type": "mixed: secondary at Annacis Island, Lulu Island and Northwest Langley; primary at Iona Island and Lions Gate",
        "plants": ["Annacis Island WWTP", "Iona Island WWTP", "Lulu Island WWTP", "Northwest Langley WWTP", "Lions Gate WWTP (being replaced by the North Shore WWTP)"],
        "discharge_point": "Fraser River (Annacis Island, Lulu Island, Northwest Langley); Strait of Georgia (Iona Island); Burrard Inlet (Lions Gate)",
        "cso_risk": "moderate",
        "cso_note": "Combined sewers remain only in older parts of the region (Vancouver, Burnaby, New Westminster), so combined sewer overflows occur only there.",
        "data_note": None,
    },
    # Legacy
    "reservoirs": {
        "capilano":  {"name": "Capilano",  "pct_of_target": None, "note": None},
        "seymour":   {"name": "Seymour",   "pct_of_target": None, "note": None},
        "coquitlam": {"name": "Coquitlam", "pct_of_target": None, "note": None},
        "last_updated": "2026-06-01",
        "source": "Metro Vancouver Reservoir Levels and Water Use",
        "source_url": "https://metrovancouver.org/services/water/reservoir-levels-water-use",
        "note": "Values shown are % of seasonal storage target, not % of maximum capacity.",
    },
}

VICTORIA = {
    "meta": {
        "city": "Greater Victoria",
        "province": "BC",
        "operator": "Capital Regional District (CRD) Integrated Water Services",
        "population_served": 430000,
        "per_capita_lpd": 340,
        "per_capita_lpd_source": "CRD Water Demand Management: ~340 L/person/day total regional demand (2023); residential ~220",
        "dashboard": "waterwatch.criticalto.ca/victoria",
    },
    "stations": {
        "sooke_river": {"id": "08HA010", "province": "BC", "name": "Sooke River below Millar Creek",         "role": "watershed_inflow"},
    },
    "source": {
        "type": "surface",
        "groundwater_pct": 0,
        "primary": "Sooke Lake Reservoir (primary); Goldstream reservoirs (secondary, emergency); Leech Water Supply Area (future)",
        "watershed_protected": True,
        "wfi_risk": "moderate",
        "wfi_note": None,
    },
    "storage": {
        "reservoirs": {
            "sooke_lake": {
                "name": "Sooke Lake Reservoir",
                "max_dam3": 160320,
                "usable_dam3": 92700,
                "data_note": "About 90% of system storage. Roughly 1.7 years of supply at 2023 demand with no inflow (calculated: 92,700 ML / ~146 ML/day).",
            },
        },
        "per_capita_dam3": 0.216,
        "per_capita_dam3_note": "Usable capacity (92,700 dam³) / population served (430,000)",
        "data_note": "CRD posts weekly Sooke Lake Reservoir storage on its Water Watch page; not yet read automatically",
        "last_updated": "2026-01-01",
        "source_url": "https://www.crd.bc.ca/service/drinking-water",
    },
    "treatment": {
        "plants": [
            {"name": "Goldstream Water Treatment Plant", "capacity_ml_day": None, "process": "UV, free chlorine, chloramine (no filtration); average ~130 ML/day delivered"},
        ],
        "fluoridation": False,
        "fluoride_note": "Not fluoridated",
        "data_note": None,
    },
    "restriction": {
        "system": "formal",
        "system_url": "https://www.crd.ca/environment/water-conservation/watering-schedule",
        "season_start": "05-01",
        "season_end": "09-30",
        "stage": 1,
        "stage_label": "Stage 1",
        "start_date": None,
        "end_date": None,
        "fine_cad": None,
        "prohibitions": [],
        "permitted": [],
        "last_verified": "2026-12-27",
        "hypothesized_triggers": "Stage 1 runs May 1 to September 30 every year under CRD Bylaw 4099",
    },
    "snowpack": {
        "pct_of_normal": None,
        "reference": None,
        "source": None,
        "note": None,
        "last_updated": "2026-05-01",
    },
    "risk": {
        "wfi_risk": "moderate",
        "infrastructure_risk": "low_moderate",
        "single_point_of_failure": "Kapoor Tunnel (8.8 km) — single conveyance from Sooke Lake Reservoir to the Goldstream treatment plant; Goldstream reservoirs hold about two months of backup supply",
        "groundwater_dependency": False,
        "climate_note": "Large Sooke Lake storage provides drought resilience; the 2022 Master Plan expects new supply to be needed by about 2045.",
    },
    "use": {
        "per_capita_lpd": 340,
        "residential_pct": 68,
        "industrial_pct": None,
        "commercial_pct": None,
        "major_industrial_users": None,
        "data_note": "Residential 68%, industrial/commercial/institutional 22% of regional use (CRD, 2023)",
    },
    "egress": {
        "treatment_type": "tertiary",
        "plants": ["McLoughlin Point WWTP (108 ML/day)"],
        "discharge_point": "Strait of Juan de Fuca",
        "cso_risk": "low",
        "cso_note": "Raw sewage was discharged to the ocean until the McLoughlin Point plant opened on Dec 15, 2020",
        "data_note": None,
    },
}

CALGARY = {
    "meta": {
        "city": "Calgary",
        "province": "AB",
        "operator": "City of Calgary Water Services",
        "population_served": 1700000,
        "per_capita_lpd": 350,
        "per_capita_lpd_source": "City of Calgary Water Efficiency Plan page: ~350 L/person/day total demand (2023); ~170 L/person/day in homes",
        "dashboard": "waterwatch.criticalto.ca/calgary",
    },
    "stations": {
        "bow_calgary":    {"id": "05BH004", "province": "AB", "name": "Bow River at Calgary",           "role": "primary_source"},
        "elbow_glenmore": {"id": "05BJ001", "province": "AB", "name": "Elbow River below Glenmore Dam", "role": "primary_source"},
        "elbow_bragg":    {"id": "05BJ004", "province": "AB", "name": "Elbow River at Bragg Creek",     "role": "upstream_context"},
    },
    "source": {
        "type": "surface",
        "groundwater_pct": 0,
        "primary": "Bow River (Bearspaw WTP, ~60%) + Elbow River (Glenmore WTP, ~40%)",
        "watershed_protected": False,
        "wfi_risk": "low",
        "wfi_note": None,
    },
    "storage": {
        "reservoirs": {
            "bearspaw": {
                "name": "Bearspaw Reservoir",
                "max_dam3": None,
                "data_note": "Run-of-river — negligible storage. Real-time data not publicly available.",
            },
            "glenmore": {
                "name": "Glenmore Reservoir",
                "max_dam3": 23502,
                "station_id": "05BJ008",
                "data_note": "Live data from Alberta Rivers PDF",
            },
        },
        "per_capita_dam3": 0.017,
        "per_capita_dam3_note": "Glenmore only; Bearspaw has negligible storage",
        "data_note": None,
        "last_updated": None,
    },
    "treatment": {
        "plants": [
            {"name": "Bearspaw WTP", "capacity_ml_day": None, "process": "conventional coagulation/flocculation, filtration, UV, chlorination"},
            {"name": "Glenmore WTP", "capacity_ml_day": None, "process": "conventional coagulation/flocculation, filtration, UV, chlorination"},
        ],
        "fluoridation": True,
        "fluoride_note": "Fluoride reintroduced June 30, 2025 (removed 2011)",
        "data_note": "Combined capacity of both plants: 950 ML/day (City of Calgary). Per-plant split not yet sourced.",
    },
    "restriction": {
        "system": "formal",
        "system_url": "https://www.calgary.ca/water/water-conservation.html",
        "stage": 0,
        "stage_label": "No active restrictions",
        "start_date": None,
        "end_date": None,
        "fine_cad": None,
        "prohibitions": [],
        "permitted": [],
        "last_verified": "2026-12-19",
        "hypothesized_triggers": "Calgary has no formal staged restriction bylaw. Conservation advisories issued at operator discretion during drought or infrastructure events.",
    },
    "snowpack": {
        "pct_of_normal": None,
        "reference": "Bow River basin snowpack above normal in 2026; April forecast: above to much above normal March–September river volumes",
        "source": "Alberta River Forecast Centre",
        "note": "2026: above normal (Alberta Water Supply Outlook, April 2026)",
        "last_updated": "2026-05-01",
    },
    "risk": {
        "wfi_risk": "low",
        "infrastructure_risk": "high",
        "single_point_of_failure": "Bearspaw South Feeder Main (PCCP, 1970s) — failed June 2024 and Dec 30, 2025; reinforced spring 2026. Parallel steel replacement in service since December 19, 2026.",
        "groundwater_dependency": False,
        "climate_note": "Infrastructure risk dominates. Five rounds of water restrictions since June 2024 were tied to the Bearspaw South Feeder Main.",
    },
    "use": {
        "per_capita_lpd": 350,
        "residential_pct": None,
        "industrial_pct": None,
        "commercial_pct": None,
        "major_industrial_users": None,
        "data_note": "Total ~350 L/person/day (2023); residential ~170. Sector split not yet sourced.",
    },
    "egress": {
        "treatment_type": "nutrient removal, then ultraviolet light",
        "plants": ["Bonnybrook WWTP", "Fish Creek WWTP", "Pine Creek WWTP"],
        "discharge_point": "Bow River (downstream of city)",
        "cso_risk": "low",
        "cso_note": None,
        "data_note": None,
    },
    "_fetch_glenmore": True,
}

EDMONTON = {
    "meta": {
        "city": "Edmonton",
        "province": "AB",
        "operator": "EPCOR Water Services Inc.",
        "population_served": 1300000,
        "per_capita_lpd": 160,
        "per_capita_lpd_source": "EPCOR: the average Edmontonian uses 160 L/day (residential). Total production ~350 ML/day ÷ ~1.3M people is ~270 (calculated).",
        "dashboard": "waterwatch.criticalto.ca/edmonton",
    },
    "stations": {
        "nsr_upstream": {"id": "05DA009", "province": "AB", "name": "North Saskatchewan R. at Whirlpool Point (headwaters)", "role": "upstream_context"},
        "nsr_drayton":  {"id": "05DC001", "province": "AB", "name": "North Saskatchewan R. near Rocky Mountain House",       "role": "upstream_context"},
        "nsr_edmonton": {"id": "05DF001", "province": "AB", "name": "North Saskatchewan River at Edmonton (intake)",          "role": "primary_source"},
    },
    "source": {
        "type": "surface",
        "groundwater_pct": 0,
        "primary": "North Saskatchewan River (sole source — no reservoir backup)",
        "watershed_protected": False,
        "wfi_risk": "moderate_high",
        "wfi_note": "NSR headwaters in Rocky Mountain foothills. 2023 upstream fires caused turbidity spikes requiring operational response.",
    },
    "storage": {
        "reservoirs": {
            "distribution_only": {
                "name": "Treated-water reservoirs only (811 ML, ~2 days)",
                "max_dam3": None,
                "data_note": "No source water reservoir. 13 treated-water reservoirs hold 811 ML, about 2.3 days of average production (calculated: 811 / 350).",
            },
        },
        "per_capita_dam3": 0.0006,
        "per_capita_dam3_note": "811 dam³ of treated-water storage / ~1.3M people; no source storage",
        "data_note": None,
        "last_updated": None,
    },
    "treatment": {
        "plants": [
            {"name": "E.L. Smith WTP", "capacity_ml_day": 400, "process": "coagulation, flocculation, filtration, UV, free chlorine, chloramine"},
            {"name": "Rossdale WTP", "capacity_ml_day": 280, "process": "coagulation, flocculation, filtration, UV, chlorine"},
        ],
        "fluoridation": True,
        "fluoride_note": None,
        "data_note": None,
    },
    "restriction": {
        "system": "formal",
        "system_url": "https://www.edmonton.ca/programs_services/water/water-conservation",
        "stage": 0,
        "stage_label": "No active restrictions",
        "start_date": None,
        "end_date": None,
        "fine_cad": None,
        "prohibitions": [],
        "permitted": [],
        "last_verified": "2026-11-26",
        "hypothesized_triggers": "EPCOR issues conservation advisories during low-flow events or upstream contamination. No formal staged bylaw.",
    },
    "snowpack": {
        "pct_of_normal": None,
        "reference": "North Saskatchewan basin: April 2026 forecast of above to much above normal river volumes",
        "source": "Alberta River Forecast Centre",
        "note": "2026: above normal (Alberta Water Supply Outlook, April 2026)",
        "last_updated": "2026-05-01",
    },
    "risk": {
        "wfi_risk": "moderate_high",
        "infrastructure_risk": "moderate",
        "single_point_of_failure": "The North Saskatchewan River is the only source for both plants.",
        "groundwater_dependency": False,
        "climate_note": "No storage buffer. In 2023, upstream wildfires pushed raw-water turbidity to ~1,500 NTU.",
    },
    "use": {
        "per_capita_lpd": 160,
        "residential_pct": None,
        "industrial_pct": None,
        "commercial_pct": None,
        "major_industrial_users": None,
        "data_note": "160 L/person/day residential (EPCOR). Sector split not yet sourced.",
    },
    "egress": {
        "treatment_type": "tertiary: nutrient removal, then ultraviolet light",
        "plants": ["Gold Bar WWTP (~265 ML/day treated)"],
        "discharge_point": "North Saskatchewan River (downstream of city)",
        "cso_risk": "low_moderate",
        "cso_note": "Combined sewers are about 15% of the system and can overflow in heavy rain.",
        "data_note": None,
    },
}

CANMORE = {
    "meta": {
        "city": "Canmore",
        "province": "AB",
        "operator": "EPCOR Water Services (on behalf of Town of Canmore)",
        "population_served": 18000,
        "per_capita_lpd": None,
        "per_capita_lpd_source": None,
        "per_capita_lpd_data_note": "Not publicly reported by EPCOR for Canmore separately",
        "dashboard": "waterwatch.criticalto.ca/canmore",
    },
    "stations": {
        "bow_banff":    {"id": "05BB001", "province": "AB", "name": "Bow River at Banff (25km upstream)",             "role": "upstream_context"},
        "spray_banff":  {"id": "05BC001", "province": "AB", "name": "Spray River at Banff",                           "role": "upstream_context"},
        "waiparous":    {"id": "05BG006", "province": "AB", "name": "Waiparous Creek near Cochrane",                  "role": "tributary"},
        "bow_cochrane": {"id": "05BH005", "province": "AB", "name": "Bow River near Cochrane (downstream indicator)", "role": "downstream_context"},
    },
    "source": {
        "type": "blended",
        "groundwater_pct": 50,
        "primary": "Rundle Forebay (surface, about half, Pumphouse 2) + two deep wells in an aquifer connected to the Bow River (groundwater, about half, Pumphouse 1)",
        "watershed_protected": False,
        "wfi_risk": "moderate",
        "wfi_note": None,
    },
    "storage": {
        "reservoirs": {
            "rundle_forebay": {
                "name": "Rundle Forebay",
                "max_dam3": None,
                "data_note": "No public API or real-time data. Fed by Spray Lakes reservoir via TransAlta canal system.",
            },
        },
        "per_capita_dam3": None,
        "data_note": "No public reservoir storage data available for Canmore",
        "last_updated": None,
    },
    "treatment": {
        "plants": [
            {"name": "Pumphouse 2 (Rundle Forebay)", "capacity_ml_day": None, "process": "alum coagulation, gravity filtration, UV, chlorine"}, {"name": "Pumphouse 1 (groundwater)", "capacity_ml_day": 8, "process": "chlorination"},
        ],
        "fluoridation": None,
        "fluoride_note": None,
        "data_note": "Two treatment plants: Pumphouse 1 (groundwater) and Pumphouse 2 (Rundle Forebay surface water)",
    },
    "restriction": {
        "system": "formal",
        "system_url": "https://www.canmore.ca/your-community/public-safety/hazard-monitoring/drought-monitoring",
        "stage": 0,
        "stage_label": "No active restrictions",
        "start_date": None,
        "end_date": None,
        "fine_cad": None,
        "prohibitions": [],
        "permitted": [],
        "last_verified": "2026-06-08",
        "note": "EPCOR manages under a 10-year utility management agreement with the Town to 2030. EPCOR imposed a mandatory non-essential water use ban from June 9 to 14, 2023.",
    },
    "snowpack": {
        "pct_of_normal": None,
        "reference": "Bow River basin: April 2026 forecast of above to much above normal river volumes",
        "source": "Alberta River Forecast Centre",
        "note": "2026: above normal (Alberta Water Supply Outlook, April 2026)",
        "last_updated": "2026-05-01",
    },
    "risk": {
        "wfi_risk": "moderate",
        "infrastructure_risk": "low",
        "single_point_of_failure": None,
        "groundwater_dependency": True,
        "climate_note": "Snowpack affects both surface and groundwater recharge; 2026 snowpack was above normal.",
    },
    "use": {
        "per_capita_lpd": None,
        "residential_pct": None,
        "industrial_pct": None,
        "commercial_pct": None,
        "major_industrial_users": None,
        "data_note": "Usage data not publicly reported for Canmore by EPCOR",
    },
    "egress": {
        "treatment_type": "secondary and tertiary (biological aerated filtration), UV disinfection",
        "plants": ["Canmore WWTP"],
        "discharge_point": "Bow River",
        "cso_risk": "low",
        "cso_note": None,
        "data_note": "Capacity details not publicly available",
    },
    # Legacy canmore.html compatibility
    "watershed_context": {
        "primary_source": "Rundle Forebay (surface water, about half of supply)",
        "secondary_source": "Groundwater wells (about half of supply)",
        "forebay_fed_by": "Spray Lakes reservoir via TransAlta canal system (Kananaskis Country)",
        "operator": "EPCOR Water Services Inc.",
        "agreement_expires": "2030",
        "note": "No public API for Rundle Forebay levels. Bow River at Banff is the best available public indicator of watershed health.",
        "source": "EPCOR Canada / Town of Canmore",
        "source_url": "https://www.epcor.com/ca/en/about/our-company/where-we-operate/canmore.html",
    },
}

REGINA = {
    "meta": {
        "city": "Regina",
        "province": "SK",
        "operator": "City of Regina (water bought from the Buffalo Pound Water Treatment Corporation, owned by Regina and Moose Jaw)",
        "population_served": 300000,
        "per_capita_lpd": None,
        "per_capita_lpd_source": "Not yet sourced. Regina bought 29.4 billion L from Buffalo Pound in 2025 (~80 ML/day).",
        "dashboard": "waterwatch.criticalto.ca/regina",
    },
    "stations": {
        "south_sask_saskatoon": {"id": "05HG001", "province": "SK", "name": "South Saskatchewan River at Saskatoon (upstream regional indicator)", "role": "upstream_context"},
        "qu_appelle_lumsden":   {"id": "05JF006", "province": "SK", "name": "Qu'Appelle River near Lumsden",                                      "role": "downstream_context"},
    },
    "source": {
        "type": "surface",
        "groundwater_pct": 0,
        "primary": "Buffalo Pound Lake",
        "watershed_protected": False,
        "wfi_risk": "low",
        "wfi_note": None,
    },
    "storage": {
        "reservoirs": {
            "buffalo_pound": {
                "name": "Buffalo Pound Lake",
                "max_dam3": None,
                "data_note": "Natural lake used as source reservoir. Levels not published in WSC real-time network.",
            },
        },
        "per_capita_dam3": None,
        "per_capita_dam3_note": None,
        "data_note": "Buffalo Pound WTP serves Regina, Moose Jaw and nearby communities (more than 300,000 people).",
        "last_updated": None,
    },
    "treatment": {
        "plants": [
            {"name": "Buffalo Pound WTP", "capacity_ml_day": 205, "process": "rated 205 ML/day; renewal (begun July 2022) raises it to 250 ML/day and adds year-round taste and odour treatment"},
        ],
        "fluoridation": False,
        "fluoride_note": None,
        "data_note": "Buffalo Pound WTP, commissioned 1955, is owned by Regina and Moose Jaw through the Buffalo Pound Water Treatment Corporation. Council approved fluoridation (2021) and upheld it (2025); now expected in mid to late 2027.",
    },
    "restriction": {
        "system": "informal",
        "system_url": "https://www.regina.ca/home-property/water-sewer/water-conservation/",
        "stage": 0,
        "stage_label": "No active restrictions",
        "start_date": None,
        "end_date": None,
        "fine_cad": None,
        "prohibitions": [],
        "permitted": [],
        "last_verified": "2026-06-14",
        "hypothesized_triggers": "Regina does not have a formal staged restriction bylaw. Seasonal lawn watering advisories issued during dry periods.",
    },
    "snowpack": {
        "pct_of_normal": None,
        "reference": None,
        "source": None,
        "note": None,
        "last_updated": "2026-05-01",
    },
    "risk": {
        "wfi_risk": "low",
        "infrastructure_risk": "moderate",
        "single_point_of_failure": "Buffalo Pound WTP is the sole treatment plant for Regina and Moose Jaw (more than 300,000 people). Two 57 km pipelines connect it to Regina.",
        "groundwater_dependency": False,
        "climate_note": None,
    },
    "use": {
        "per_capita_lpd": None,
        "residential_pct": None,
        "industrial_pct": None,
        "commercial_pct": None,
        "major_industrial_users": None,
        "data_note": "Sector split not yet sourced. 2025: 29.4 billion L bought from Buffalo Pound plus 714 million L of well water.",
    },
    "egress": {
        "treatment_type": "nutrient removal, then ultraviolet light",
        "plants": ["Regina WWTP"],
        "discharge_point": "Wascana Creek",
        "cso_risk": "low",
        "cso_note": None,
        "data_note": None,
    },
}

WINNIPEG = {
    "meta": {
        "city": "Winnipeg",
        "province": "MB",
        "operator": "City of Winnipeg Water and Waste Department",
        "population_served": None,
        "per_capita_lpd": 220,
        "per_capita_lpd_source": "City of Winnipeg water consumption report: 216–223 L/person/day billed use in recent years",
        "dashboard": "waterwatch.criticalto.ca/winnipeg",
    },
    "stations": {
        # 05OG001 confirmed working on HPFX hourly feed
        # 05OJ001 and 05QB004 return 404 on HPFX hourly — use WaterOffice RT web service fallback
        "red_emerson":  {"id": "05OG001", "province": "MB", "name": "Red River at Emerson (US border crossing)", "role": "upstream_context"},
        "red_river":    {"id": "05OJ015", "province": "MB", "name": "Red River at James Avenue (level only)",    "role": "primary_context"},
        "assiniboine":  {"id": "05MJ001", "province": "MB", "name": "Assiniboine River at Headingley",           "role": "regional_context"},
    },
    "source": {
        "type": "surface",
        "groundwater_pct": 0,
        "primary": "Shoal Lake (Lake of the Woods), Ontario/Manitoba border — conveyed 135 km by gravity to the Deacon reservoirs via the Greater Winnipeg Water District Aqueduct",
        "watershed_protected": True,
        "wfi_risk": "low",
        "wfi_note": None,
    },
    "storage": {
        "reservoirs": {
            "shoal_lake": {
                "name": "Shoal Lake (natural lake)",
                "max_dam3": None,
                "data_note": None,
            },
        },
        "per_capita_dam3": None,
        "data_note": "Shoal Lake holds 2.64 billion m³; Winnipeg is licensed to take up to 455 ML/day. The constraint is aqueduct capacity (386 ML/day). Deacon reservoirs hold 8.8 billion L, about 30 days.",
        "last_updated": None,
    },
    "treatment": {
        "plants": [
            {"name": "Winnipeg Water Treatment Plant (Deacon)", "capacity_ml_day": 400, "process": "flocculation, dissolved air flotation, ozone, filtration, UV, chlorine, fluoride, orthophosphate; opened Dec 2009"},
        ],
        "fluoridation": True,
        "fluoride_note": "0.7 mg/L. Cut to 0.4 mg/L from December 8 to 16, 2026, in a national shortage.",
        "data_note": "Aqueduct built 1915–1919. UV disinfection began 2006; the water treatment plant opened Dec 9, 2009. Average production ~198 ML/day (2025).",
    },
    "restriction": {
        "system": "formal",
        "system_url": "https://www.winnipeg.ca/waterandwaste/water/conservation/",
        "stage": 0,
        "stage_label": "No active restrictions",
        "start_date": None,
        "end_date": None,
        "fine_cad": None,
        "prohibitions": [],
        "permitted": [],
        "last_verified": "2026-06-14",
        "hypothesized_triggers": "Winnipeg has a seasonal odd/even outdoor watering bylaw. Full restrictions uncommon given large source volume.",
    },
    "snowpack": {
        "pct_of_normal": None,
        "reference": None,
        "source": None,
        "note": None,
        "last_updated": "2026-05-01",
    },
    "risk": {
        "wfi_risk": "low",
        "infrastructure_risk": "moderate",
        "single_point_of_failure": "The Greater Winnipeg Water District Aqueduct (135 km to Deacon, built 1915–1919) is the sole conveyance from Shoal Lake. Deacon reservoirs hold about 30 days of supply.",
        "groundwater_dependency": False,
        "climate_note": None,
    },
    "use": {
        "per_capita_lpd": 220,
        "residential_pct": None,
        "industrial_pct": None,
        "commercial_pct": None,
        "major_industrial_users": None,
        "data_note": "Billed use per person, all customers, ~220 L/day (399 in 1990). Sector split not yet sourced.",
    },
    "egress": {
        "treatment_type": "secondary",
        "plants": ["North End Sewage Treatment Plant (~60% of flow)", "South End Sewage Treatment Plant", "West End Sewage Treatment Plant"],
        "discharge_point": "Red and Assiniboine rivers",
        "cso_risk": "moderate",
        "cso_note": "About one-third of Winnipeg has combined sewers. CSO capture was 77% in 2025 (target 85%).",
        "data_note": None,
    },
}

TORONTO = {
    "meta": {
        "city": "Toronto",
        "province": "ON",
        "operator": "City of Toronto (Toronto Water)",
        "population_served": 4000000,
        "per_capita_lpd": 210,
        "per_capita_lpd_source": "City of Toronto MyWaterToronto FAQ: 630 L/day for a household of three (2020)",
        "dashboard": "waterwatch.criticalto.ca/toronto",
    },
    "stations": {
        "humber_river": {"id": "02HC009", "province": "ON", "name": "Humber River at Raymore Drive",  "role": "watershed_indicator"},
        "don_river":    {"id": "02HC003", "province": "ON", "name": "Don River at Todmorden",          "role": "watershed_indicator"},
        "credit_river": {"id": "02HB008", "province": "ON", "name": "Credit River at Streetsville",   "role": "watershed_indicator"},
    },
    "source": {
        "type": "surface",
        "groundwater_pct": 0,
        "primary": "Lake Ontario (sole source)",
        "watershed_protected": False,
        "wfi_risk": "negligible",
        "wfi_note": None,
        "lake_ontario_note": "Lake Ontario levels regulated by the IJC under Plan 2014. Daily level not yet tracked by WaterWatch.",
    },
    "storage": {
        "reservoirs": {
            "lake_ontario": {
                "name": "Lake Ontario (de facto reservoir)",
                "max_dam3": 1639000000,
                "data_note": None,
            },
        },
        "per_capita_dam3": None,
        "data_note": None,
        "last_updated": None,
        "source_url": "https://ijc.org/en/loslrb/watershed/water-levels",
    },
    "treatment": {
        "plants": [
            {"name": "R.C. Harris WTP",  "capacity_ml_day": 950,  "process": "conventional coagulation/sedimentation/filtration, UV, chlorination, fluoride. Built 1941."},
            {"name": "F.J. Horgan WTP",  "capacity_ml_day": 800,  "process": "conventional + UV + chlorination + fluoride"},
            {"name": "R.L. Clark WTP",   "capacity_ml_day": 615,  "process": "conventional + UV + chlorination + fluoride"},
            {"name": "Island WTP",       "capacity_ml_day": 440,  "process": "conventional + UV + chlorination + fluoride. Also feeds Enwave deep lake water cooling."},
        ],
        "fluoridation": True,
        "fluoride_note": None,
        "data_note": "Rated capacity 2,805 ML/day; about 1,200 ML/day treated (2017).",
    },
    "restriction": {
        "system": "advisory",
        "system_url": "https://www.toronto.ca/services-payments/water-environment/tap-water-in-toronto/",
        "stage": 0,
        "stage_label": "No active restrictions",
        "start_date": None,
        "end_date": None,
        "fine_cad": None,
        "prohibitions": [],
        "permitted": [],
        "last_verified": "2026-06-14",
        "hypothesized_triggers": "Toronto has no odd/even watering bylaw; the City issues Outdoor Water Use Advisories when summer demand nears system capacity (2000 policy).",
    },
    "snowpack": {
        "pct_of_normal": None,
        "reference": None,
        "source": None,
        "note": None,
        "last_updated": None,
    },
    "risk": {
        "wfi_risk": "negligible",
        "infrastructure_risk": "low_moderate",
        "single_point_of_failure": None,
        "groundwater_dependency": False,
        "climate_note": None,
    },
    "use": {
        "per_capita_lpd": 210,
        "residential_pct": None,
        "industrial_pct": None,
        "commercial_pct": None,
        "major_industrial_users": None,
        "data_note": "Household figure (2020). Sector split not yet sourced.",
    },
    "egress": {
        "treatment_type": "secondary with phosphorus removal",
        "plants": ["Humber WWTP", "Highland Creek WWTP", "North Toronto WWTP", "Ashbridges Bay WWTP"],
        "discharge_point": "Lake Ontario",
        "cso_risk": None,
        "cso_note": None,
        "data_note": "Ashbridges Bay: secondary treatment and nutrient removal (2020 annual report). North Toronto plant discharges to the Don River.",
    },
}

OTTAWA = {
    "meta": {
        "city": "Ottawa",
        "province": "ON",
        "operator": "City of Ottawa",
        "population_served": 1000000,
        "per_capita_lpd": 275,
        "per_capita_lpd_source": "Calculated: ~275 ML/day produced (City of Ottawa) / ~1 million people served",
        "dashboard": "waterwatch.criticalto.ca/ottawa",
    },
    "stations": {
        "ottawa_river":    {"id": "02KF005", "province": "ON", "name": "Ottawa River at Ottawa (Britannia)",   "role": "primary_source"},
        "rideau_river":    {"id": "02LA004", "province": "ON", "name": "Rideau River at Ottawa",               "role": "regional_context"},
    },
    "source": {
        "type": "surface",
        "groundwater_pct": 0,
        "primary": "Ottawa River — both plants (Britannia and Lemieux Island) draw from it",
        "watershed_protected": False,
        "wfi_risk": "low",
        "wfi_note": None,
    },
    "storage": {
        "reservoirs": {
            "direct_intake": {
                "name": "No source reservoir — direct river intakes",
                "max_dam3": None,
                "data_note": "Both plants draw directly from the Ottawa River. Reservoirs and elevated tanks hold up to 250 ML of treated water.",
            },
        },
        "per_capita_dam3": None,
        "data_note": "No source storage. The plants take less than 1% of the Ottawa River's flow.",
        "last_updated": None,
    },
    "treatment": {
        "plants": [
            {"name": "Britannia WTP", "capacity_ml_day": 360, "process": "coagulation, sedimentation, filtration, disinfection, pH adjustment, fluoride. Draws from Ottawa River. Opened 1961."},
            {"name": "Lemieux Island WTP", "capacity_ml_day": 400, "process": "same process as Britannia. Draws from Ottawa River. Built 1931."},
        ],
        "fluoridation": False,
        "fluoride_note": "Paused in December 2026 in a worldwide shortage: Lemieux Island from about December 16, Britannia from about December 24.",
        "data_note": "Both plants draw from the Ottawa River and use identical processes; their water blends in one distribution system. Average production ~275 ML/day.",
    },
    "restriction": {
        "system": "formal",
        "system_url": "https://ottawa.ca/en/residents/water-and-environment/water-services/water-conservation",
        "stage": 0,
        "stage_label": "No active restrictions",
        "start_date": None,
        "end_date": None,
        "fine_cad": None,
        "prohibitions": [],
        "permitted": [],
        "last_verified": "2026-06-14",
        "hypothesized_triggers": "Ottawa uses seasonal watering bylaws (odd/even). Full restrictions historically rare.",
    },
    "snowpack": {
        "pct_of_normal": None,
        "reference": None,
        "source": None,
        "note": None,
        "last_updated": "2026-05-01",
    },
    "risk": {
        "wfi_risk": "low",
        "infrastructure_risk": "low_moderate",
        "single_point_of_failure": "The Ottawa River is the only source for both plants; there is no source reservoir.",
        "groundwater_dependency": False,
        "climate_note": "Not yet assessed.",
    },
    "use": {
        "per_capita_lpd": 275,
        "residential_pct": None,
        "industrial_pct": None,
        "commercial_pct": None,
        "major_industrial_users": None,
        "data_note": "All uses, calculated (275 ML/day / ~1M). Sector split not yet sourced.",
    },
    "egress": {
        "treatment_type": "secondary",
        "plants": ["Robert O. Pickard Environmental Centre (ROPEC)"],
        "discharge_point": "Ottawa River",
        "cso_risk": "moderate",
        "cso_note": "Combined sewers in older central areas. The Combined Sewage Storage Tunnel (completed 2020) stores overflow for treatment at ROPEC.",
        "data_note": None,
    },
}

MONTREAL = {'meta': {'city': 'Montréal',
          'province': 'QC',
          'operator': 'Ville de Montréal, Service de l’eau',
          'population_served': None,
          'per_capita_lpd': 306,
          'per_capita_lpd_source': 'Ville de Montréal: about 306 L/person/day in homes',
          'dashboard': 'waterwatch.criticalto.ca/montreal'},
 'stations': {'lasalle': {'id': '02OA016', 'province': 'QC', 'name': 'St. Lawrence River at LaSalle', 'role': 'primary_source'},
              'lac_st_louis': {'id': '02OA039', 'province': 'QC', 'name': 'Lac Saint-Louis at Pointe-Claire', 'role': 'primary_source'},
              'prairies': {'id': '02OA004', 'province': 'QC', 'name': 'Rivière des Prairies at Cheval-Blanc rapids', 'role': 'primary_source'}},
 'source': {'type': 'surface',
            'groundwater_pct': None,
            'primary': 'St. Lawrence River, Lac Saint-Louis and Rivière des Prairies',
            'watershed_protected': None,
            'wfi_risk': None,
            'wfi_note': None},
 'storage': {'reservoirs': {}, 'per_capita_dam3': None, 'data_note': None, 'last_updated': None},
 'treatment': {'plants': [{'name': 'Charles-J.-Des Baillets plant',
                           'capacity_ml_day': None,
                           'process': "makes about 730 ML/day, more than half the island's drinking water"},
                          {'name': 'Atwater plant', 'capacity_ml_day': None, 'process': None},
                          {'name': 'Pierrefonds plant', 'capacity_ml_day': None, 'process': None},
                          {'name': 'Pointe-Claire plant', 'capacity_ml_day': None, 'process': None},
                          {'name': 'Lachine plant',
                           'capacity_ml_day': None,
                           'process': 'its area moves to the Atwater–Des Baillets network from 2030'},
                          {'name': 'Dorval plant', 'capacity_ml_day': None, 'process': 'its area moves to the Pointe-Claire network from 2030'}],
               'fluoridation': False,
               'fluoride_note': "The island's council voted on November 21, 2024 to stop adding fluoride at the Pointe-Claire and Dorval plants once "
                                'stocks ran out. The date it ended has not been found.',
               'data_note': 'Montréal produced 477 million m³ in 2024, about 1,300 ML/day.'},
 'restriction': {'system': 'formal',
                 'system_url': 'https://montreal.ca/articles/travaux-durgence-sur-le-reseau-deau-potable-etat-de-la-situation-et-conseils-113555',
                 'stage': 0,
                 'stage_label': 'No active restrictions',
                 'start_date': None,
                 'end_date': None,
                 'fine_cad': None,
                 'prohibitions': [],
                 'permitted': [],
                 'last_verified': '2026-09-15',
                 'hypothesized_triggers': 'A watering bylaw applies every summer. The City added an appeal to save water in 2026 during emergency '
                                          'repairs.'},
 'snowpack': {'pct_of_normal': None, 'reference': None, 'source': None, 'note': None, 'last_updated': None},
 'risk': {'wfi_risk': None,
          'infrastructure_risk': None,
          'single_point_of_failure': 'Three outlet mains, 1.83 m wide, at the Atwater plant: never replaced and at the end of their life, according '
                                     'to the City',
          'groundwater_dependency': False,
          'climate_note': None},
 'use': {'per_capita_lpd': 306,
         'residential_pct': 65,
         'industrial_pct': None,
         'commercial_pct': None,
         'major_industrial_users': None,
         'data_note': 'Homes use 65%; businesses, industry and institutions 35%'},
 'egress': {'treatment_type': 'physical and chemical treatment, without disinfection until the end of 2030',
            'plants': ['Jean-R.-Marcotte plant (2.3 million m³/day on average)'],
            'discharge_point': 'St. Lawrence River',
            'cso_risk': None,
            'cso_note': None,
            'data_note': None}}

HALIFAX = {'meta': {'city': 'Halifax',
          'province': 'NS',
          'operator': 'Halifax Water',
          'population_served': None,
          'per_capita_lpd': None,
          'per_capita_lpd_source': "Not worked out: Halifax Water's own counts of people served run from 305,000 to 381,000",
          'dashboard': 'waterwatch.criticalto.ca/halifax'},
 'stations': {'sackville': {'id': '01EJ001', 'province': 'NS', 'name': 'Sackville River at Bedford', 'role': 'regional_context'},
              'little_sackville': {'id': '01EJ004',
                                   'province': 'NS',
                                   'name': 'Little Sackville River at Middle Sackville',
                                   'role': 'regional_context'},
              'beaverbank': {'id': '01DG003', 'province': 'NS', 'name': 'Beaverbank River near Kinsac', 'role': 'regional_context'}},
 'source': {'type': 'surface',
            'groundwater_pct': None,
            'primary': 'Pockwock Lake (Halifax side) and Lake Major (Dartmouth side), together about 99% of supply; Bennery Lake and small systems '
                       'supply the rest',
            'watershed_protected': True,
            'wfi_risk': None,
            'wfi_note': None},
 'storage': {'reservoirs': {'pockwock': {'name': 'Pockwock Lake',
                                         'max_dam3': None,
                                         'data_note': 'Safe yield 145.5 ML/day. Chain Lake, its emergency backup, has a safe yield of 4.5 ML/day.'},
                            'lake_major': {'name': 'Lake Major',
                                           'max_dam3': None,
                                           'data_note': 'Safe yield 65.9 ML/day. Lake Lemont, its emergency backup, has a safe yield of 4.5 '
                                                        'ML/day.'}},
             'per_capita_dam3': None,
             'data_note': None,
             'last_updated': None},
 'treatment': {'plants': [{'name': 'J. Douglas Kline plant (Pockwock)',
                           'capacity_ml_day': 227,
                           'process': 'direct filtration, manganese removal, chlorine, fluoride; opened 1977; about 94.5 ML/day on average'},
                          {'name': 'Lake Major plant',
                           'capacity_ml_day': 94,
                           'process': 'upflow clarification, filtration, iron and manganese removal, chlorine; finished December 1998; about 37 '
                                      'ML/day on average'}],
               'fluoridation': True,
               'fluoride_note': 'Pockwock only, since December 12, 2024. Lake Major has had none since April 2020 and is due to resume in 2027.',
               'data_note': None},
 'restriction': {'system': 'formal',
                 'system_url': 'https://www.halifaxwater.ca/mandatory-water-conservation',
                 'stage': 0,
                 'stage_label': 'No active restrictions',
                 'start_date': None,
                 'end_date': None,
                 'fine_cad': None,
                 'prohibitions': [],
                 'permitted': [],
                 'last_verified': '2026-10-23',
                 'hypothesized_triggers': 'Halifax Water restricts Pockwock and Lake Major separately: voluntary first, then mandatory stages.'},
 'snowpack': {'pct_of_normal': None, 'reference': None, 'source': None, 'note': None, 'last_updated': None},
 'risk': {'wfi_risk': None,
          'infrastructure_risk': None,
          'single_point_of_failure': 'J. Douglas Kline plant: serves about 200,000 people and its emergency backup lake can give only about 5% of '
                                     'its usual output',
          'groundwater_dependency': False,
          'climate_note': 'Lake Major needed mandatory restrictions from September 10 to November 12, 2025, after a dry July to November'},
 'use': {'per_capita_lpd': None,
         'residential_pct': None,
         'industrial_pct': None,
         'commercial_pct': None,
         'major_industrial_users': None,
         'data_note': None},
 'egress': {'treatment_type': 'advanced primary with UV light (Halifax, Dartmouth, Herring Cove)',
            'plants': ['Halifax WWTF', 'Dartmouth WWTF', 'Herring Cove WWTF'],
            'discharge_point': 'Halifax Harbour',
            'cso_risk': None,
            'cso_note': 'Older areas, including the Halifax Peninsula, have combined sewers that can overflow to the harbour in heavy rain',
            'data_note': None}}

NYC = {
    "meta": {
        "city": "New York City",
        "state": "NY",
        "country": "USA",
        "operator": "NYC Department of Environmental Protection (DEP)",
        "population_served": 9900000,
        "per_capita_lpd": 428,
        "per_capita_lpd_source": "NYC DEP Water Demand Management Update: 113 gal/person/day (2023)",
        "dashboard": "waterwatch.criticalto.ca/nyc",
        "data_note": "NYC is included as an international comparator. Source data from USGS NWIS and NYC Open Data.",
    },
    # USGS watershed inflow stations — queried via NWIS IV API (not HPFX)
    "stations": {
        "esopus_creek":    {"id": "01362500", "state": "NY", "name": "Esopus Creek at Coldbrook, NY",         "role": "catskill_system_inflow",    "system": "Catskill/Delaware (Ashokan Reservoir primary inflow)"},
        "w_branch_delaware": {"id": "01417500", "state": "NY", "name": "West Branch Delaware at Walton, NY", "role": "delaware_system_inflow",   "system": "Delaware system (Cannonsville Reservoir inflow)"},
        "bronx_river":     {"id": "01302000", "state": "NY", "name": "Bronx River at Bronxville, NY",        "role": "croton_system_indicator",  "system": "Croton system (nearest active gauge)"},
    },
    "source": {
        "type": "surface",
        "groundwater_pct": 0,
        "groundwater_note": "Queens groundwater system: 67 supply wells at 43 well stations (formerly Jamaica Water Supply Co.). Not operated since 2007; kept as a potential supplement during repairs.",
        "primary": "Delaware (~50%), Catskill (~40%) and Croton (~10%) systems; Catskill/Delaware supplied 95% in 2023",
        "watershed_protected": True,
        "wfi_risk": "low",
        "wfi_note": "Catskill/Delaware watersheds are in the Catskill Mountains and Delaware River headwaters; low wildfire interface risk but some drought exposure",
        "filtration_avoidance": True,
        "filtration_avoidance_note": "NYC holds a Filtration Avoidance Determination (FAD) from NY State DOH. The Catskill/Delaware supply (~90%) is not filtered; it is disinfected with chlorine and UV. NYC is one of only five large US cities with an unfiltered surface supply. The Croton supply is filtered at the Croton Water Filtration Plant in the Bronx.",
        "atlantic_ocean_note": "No seawater desalination. NYC sits on the Atlantic coast but draws exclusively from upstate surface water. Ocean proximity is relevant only as the ultimate receiving body for treated wastewater and CSO events.",
    },
    "storage": {
        "reservoirs": {
            "catskill_delaware": {
                "name": "Catskill/Delaware System (6 reservoirs)",
                "reservoirs": ["Ashokan", "Schoharie", "Cannonsville", "Neversink", "Pepacton", "Rondout"],
                "total_bg": 507.9,
                "data_note": "Live daily data from NYC DEP reservoir levels page. Daily level from the NYC DEP reservoir levels page.",
                "data_source": "https://www.nyc.gov/site/dep/water/reservoir-levels.page",
            },
            "croton": {
                "name": "Croton System (10 reservoirs + 3 controlled lakes)",
                "total_bg": 95,
                "data_note": "Located in Westchester and Putnam counties. Provides ~10% of NYC supply. Treated at the Croton Water Filtration Plant (Bronx).",
                "data_source": "https://www.nyc.gov/site/dep/water/reservoir-levels.page",
            },
        },
        "total_usable_bg": 570,
        "total_usable_note": "570 billion gallons total capacity, 19 reservoirs and 3 controlled lakes (DEP)",
        "per_capita_bg": 0.058,
        "per_capita_bg_note": "570 billion gallons / 9.9 million people served",
        "data_note": "NYC DEP publishes daily reservoir levels at nyc.gov/dep.",
        "last_updated": None,
        "source_url": "https://www.nyc.gov/site/dep/water/reservoir-levels.page",
    },
    "treatment": {
        "plants": [
            {"name": "Catskill/Delaware — UV/Chlorination only", "capacity_ml_day": 7650, "process": "Chlorine, then UV disinfection; also phosphoric acid, sodium hydroxide and fluoride. No filtration (Filtration Avoidance Determination)."},
            {"name": "Croton Water Filtration Plant (Bronx)", "capacity_ml_day": 1100, "process": "Coagulation, flotation, filtration, chlorine and UV. Treats Croton system water only."},
        ],
        "fluoridation": True,
        "fluoride_note": "NYC fluoridates at 0.7 mg/L per federal recommendation",
        "data_note": "The FAD is a 10-year directive from NY State DOH; the current one is up for renewal in 2027. A filtration plant, if required, was estimated in 2017 to cost more than $10 billion.",
    },
    "restriction": {
        "system": "conservation_program",
        "system_url": "https://www.nyc.gov/site/dep/water/water-conservation.page",
        "stage": 0,
        "stage_label": "No active restrictions",
        "start_date": None,
        "end_date": None,
        "fine_usd": None,
        "prohibitions": [],
        "permitted": [],
        "last_verified": "2026-06-14",
        "conservation_note": "Per-person demand fell from a peak of 213 gallons/day in 1979 to 113 in 2023. Formal restrictions are rare.",
        "daily_consumption_bg": 0.99,
        "daily_consumption_date": "2025",
        "daily_consumption_note": "2025 average daily demand (DEP Water Demand Management Update 2026)",
    },
    "snowpack": {
        "pct_of_normal": None,
        "reference": "Catskill Mountains watershed — monitored by NRCS",
        "source": "USDA NRCS / NYS DEC",
        "note": "Watershed snowpack is a seasonal factor; storage of about 570 billion gallons buffers dry periods.",
        "last_updated": None,
    },
    "risk": {
        "wfi_risk": "low",
        "infrastructure_risk": "high",
        "single_point_of_failure": "Delaware Aqueduct — the world's longest tunnel (85 miles) carries about half of NYC's water and leaks up to 35 million gallons/day near Newburgh and Wawarsing. The bypass tunnel is built; its final connection was paused in November 2024 and is not expected until after 2027.",
        "groundwater_dependency": False,
        "climate_note": "About 570 billion gallons of storage, roughly 1.5 years of average use (calculated: 570 / ~1 billion gallons per day). Primary risk: the Delaware Aqueduct repair.",
        "cso_risk": "high",
        "cso_risk_note": "About 60% of NYC has combined sewers. In heavy rain, combined sewer overflows discharge stormwater and untreated sewage to the harbour; DEP cites about 700 combined sewer outfalls.",
    },
    "use": {
        "per_capita_lpd": 428,
        "per_capita_gpd": 113,
        "per_capita_note": "113 gallons per person per day (2023), down from a peak of 213 in 1979. One of the most dramatic conservation success stories in North American water management.",
        "residential_pct": None,
        "industrial_pct": None,
        "commercial_pct": None,
        "daily_total_bg": 0.99,
        "daily_total_note": "~1 billion gallons per day total system consumption",
        "major_industrial_users": None,
        "data_note": "Per-capita from NYC DEP Water Demand Management Update (113 gal/person/day, 2023)",
    },
    "egress": {
        "treatment_type": "secondary",
        "plants": [
            "Newtown Creek WRRF (Brooklyn, 310 MGD dry-weather capacity — NYC's largest)",
            "North River WRRF (Manhattan West Side)",
            "Red Hook WRRF (Brooklyn)",
            "Owls Head WRRF (Brooklyn)",
            "Rockaway WRRF (Queens)",
            "Jamaica WRRF (Queens)",
            "26th Ward WRRF (Brooklyn)",
            "Port Richmond WRRF (Staten Island)",
            "Oakwood Beach WRRF (Staten Island)",
            "Tallman Island WRRF (Queens)",
            "Bowery Bay WRRF (Queens)",
            "Hunts Point WRRF (Bronx)",
            "Wards Island WRRF (Manhattan/Randalls Island)",
            "Coney Island WRRF (Brooklyn)",
        ],
        "num_plants": 14,
        "daily_volume_bg": 1.3,
        "discharge_point": "New York Harbour / Atlantic Ocean",
        "cso_outfalls": 700,
        "cso_note": "DEP cites about 700 combined sewer outfalls (NYS DEC counts 398 permitted CSO outfalls).",
        "harbour_quality_note": "DEP reports the harbour is cleaner than at any time in the past 100 years. Data available via NYC Open Data (dataset 5uug-f49n).",
        "harbour_quality_dataset": "https://data.cityofnewyork.us/Environment/Harbor-Water-Quality/5uug-f49n",
        "wwtp_performance_dataset": "https://data.cityofnewyork.us/Environment/Wastewater-Treatment-Plant-Performance-Data/hgue-hj96",
        "data_note": "14 Wastewater Resource Recovery Facilities (WRRFs) treat ~1.3 billion gallons daily. Monthly performance data (SPDES permit compliance) available via NYC Open Data.",
    },
    # NYC-specific fetch flags
    "_fetch_usgs": True,      # Use USGS NWIS IV API instead of HPFX
    "_fetch_dep_reservoirs": True,  # Scrape NYC DEP reservoir levels page
    "_fetch_nyc_opendata": True,    # Pull drinking water quality from Socrata
}


# ── CITIES REGISTRY ───────────────────────────────────────────────────────────
CITIES = {
    "vancouver": VANCOUVER,
    "victoria":  VICTORIA,
    "calgary":   CALGARY,
    "edmonton":  EDMONTON,
    "canmore":   CANMORE,
    "regina":    REGINA,
    "winnipeg":  WINNIPEG,
    "toronto":   TORONTO,
    "ottawa":    OTTAWA,
    "montreal":  MONTREAL,
    "halifax":   HALIFAX,
    "nyc":       NYC,
}


# ── GLENMORE RESERVOIR (Calgary-specific) ────────────────────────────────────
GLENMORE_PDF_URL  = "https://rivers.alberta.ca/forecasting/data/reports/Res_storage.pdf"
GLENMORE_HTML_URL = "https://rivers.alberta.ca/forecasting/reservoirs.html"
GLENMORE_STATION  = "05BJ008"


def fetch_glenmore_html() -> dict:
    """Fallback: scrape Glenmore data from Alberta Rivers HTML table."""
    try:
        req = urllib.request.Request(GLENMORE_HTML_URL, headers={"User-Agent": "waterwatch-criticalto/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            html = resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        return {"status": f"html_fetch_error: {str(e)[:80]}"}

    m = re.search(
        r'Glenmore[^<]*</td>.*?05BJ008[^<]*</td>.*?([\d,]+)[^<]*</td>.*?([\d,]+)[^<]*</td>.*?(\d+)%[^<]*</td>.*?(ABOVE|NORMAL|BELOW)[^<]*</td>.*?(\d{4}-\d{2}-\d{2})',
        html, re.DOTALL | re.IGNORECASE
    )
    if not m:
        return {"status": "html_pattern_not_found"}

    return {
        "station_id":         GLENMORE_STATION,
        "storage_dam3":       int(m.group(1).replace(",", "")),
        "max_dam3":           int(m.group(2).replace(",", "")),
        "pct_capacity":       int(m.group(3)),
        "compared_to_normal": m.group(4).upper(),
        "reading_date":       m.group(5),
        "status":             "ok_html_fallback",
    }


def fetch_glenmore() -> dict:
    """Parse Glenmore Reservoir storage from Alberta Rivers PDF."""
    try:
        req = urllib.request.Request(
            GLENMORE_PDF_URL,
            headers={"User-Agent": "waterwatch-criticalto/1.0"}
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            pdf_bytes = resp.read()
    except Exception as e:
        return {"status": f"fetch_error: {str(e)[:80]}"}

    try:
        from pdfminer.high_level import extract_text
        text = extract_text(io.BytesIO(pdf_bytes))
    except Exception as e:
        return {"status": f"pdfminer_error: {str(e)[:80]}"}

    id_pattern = re.compile(
        r'((?:[\w-]+\n){1,10}' + re.escape(GLENMORE_STATION) + r'\n(?:[\w-]+\n){0,10}Total)',
        re.MULTILINE
    )
    id_match = id_pattern.search(text)
    if not id_match:
        return {"status": "id_block_not_found"}

    ids = [l.strip() for l in id_match.group(0).strip().split('\n') if l.strip()]
    try:
        pos = ids.index(GLENMORE_STATION)
    except ValueError:
        return {"status": "station_not_in_block"}

    n         = len(ids)
    after_ids = text[id_match.end():]

    def get_nth(block_text, i):
        vals = [l.strip() for l in block_text.strip().split('\n') if l.strip()]
        return vals[i] if i < len(vals) else None

    num_pat    = re.compile(r'(?:(?:[\d,]+|-)\n){%d}' % n, re.MULTILINE)
    num_blocks = list(num_pat.finditer(after_ids))
    if len(num_blocks) < 2:
        return {"status": f"number_blocks_insufficient ({len(num_blocks)})"}

    storage_raw = get_nth(num_blocks[0].group(), pos)
    max_raw     = get_nth(num_blocks[1].group(), pos)
    storage = int(storage_raw.replace(',', '')) if storage_raw and storage_raw != '-' else None
    max_s   = int(max_raw.replace(',', ''))     if max_raw     and max_raw     != '-' else None

    pct_pat    = re.compile(r'(?:(?:\d+%%|-)\n){%d}' % n, re.MULTILINE)
    pct_blocks = list(pct_pat.finditer(after_ids))
    pct_raw    = get_nth(pct_blocks[0].group(), pos) if pct_blocks else None
    pct        = int(pct_raw.replace('%', '')) if pct_raw and pct_raw != '-' else None

    status_pat    = re.compile(r'(?:(?:ABOVE|NORMAL|BELOW|-)\n){%d}' % n, re.MULTILINE)
    status_blocks = list(status_pat.finditer(after_ids))
    status        = get_nth(status_blocks[0].group(), pos).strip() if status_blocks else "UNKNOWN"

    dates = re.findall(r'\d{4}-\d{2}-\d{2}', text)
    date  = dates[0] if dates else None

    # The PDF text is a list of columns, so one shifted row would give us another reservoir's numbers.
    # Glenmore holds about 23,500 dam3 when full. If the figures do not fit that, show nothing.
    if storage is None or not max_s or abs(max_s - 23502) > 1200 or not 0 <= storage <= max_s * 1.1:
        return {"status": f"does_not_fit_glenmore (storage={storage}, max={max_s})"}
    pct = round(storage / max_s * 100)

    if storage is None and pct is None:
        print(f"    [Glenmore] WARNING: parsed None values — falling back to HTML scrape")
        return fetch_glenmore_html()

    print(f"    [Glenmore] {storage} dam3 / {max_s} = {pct}% ({status})  date={date}")
    return {
        "station_id":         GLENMORE_STATION,
        "storage_dam3":       storage,
        "max_dam3":           max_s,
        "pct_capacity":       pct,
        "compared_to_normal": status,
        "reading_date":       date,
        "status":             "ok",
    }


# ── CANADIAN STATION FETCH (Environment Canada Datamart) ──────────────────────

def fetch_station_wateroffice(station_id: str) -> dict:
    """
    Fallback for Canadian stations not publishing hourly CSV to HPFX.
    Uses the WaterOffice real-time web service to get the latest reading.
    Parameters: 47 = water level (m), 46 = discharge (cms)
    """
    result = {"level_m": None, "discharge_cms": None, "timestamp": None, "status": "unknown"}
    try:
        from datetime import timedelta
        now   = datetime.now(timezone.utc)
        start = (now - timedelta(hours=6)).strftime("%Y-%m-%d %H:%M:%S")
        end   = now.strftime("%Y-%m-%d %H:%M:%S")
        url   = (
            f"{WATEROFFICE_RT}"
            f"?stations[]={station_id}"
            f"&parameters[]=47&parameters[]=46"
            f"&start_date={urllib.parse.quote(start)}"
            f"&end_date={urllib.parse.quote(end)}"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "waterwatch-criticalto/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        rows = [r for r in csv.reader(io.StringIO(raw)) if r]
        # WaterOffice CSV: Date,ID,Name,Parameter,Unit,Value,Grade,Symbol,Approval
        data_rows = [r for r in rows[1:] if len(r) >= 6 and r[5].strip()]
        if not data_rows:
            result["status"] = "no_data_wateroffice"
            return result
        # Get latest row — sort by date (col 0)
        latest = sorted(data_rows, key=lambda r: r[0])[-1]
        result["timestamp"] = latest[0].strip()
        # Separate level vs discharge by parameter column (col 3)
        level_rows = [r for r in data_rows if "Level" in r[3] or "Niveau" in r[3]]
        flow_rows  = [r for r in data_rows if "Flow"  in r[3] or "Débit"  in r[3]]
        if level_rows:
            try:
                result["level_m"] = float(sorted(level_rows, key=lambda r: r[0])[-1][5])
            except (ValueError, IndexError):
                pass
        if flow_rows:
            try:
                result["discharge_cms"] = float(sorted(flow_rows, key=lambda r: r[0])[-1][5])
            except (ValueError, IndexError):
                pass
        result["status"] = "ok_wateroffice"
    except Exception as e:
        result["status"] = f"wateroffice_error: {str(e)[:80]}"
    return result


def recent_readings(data_rows: list) -> list:
    """About one reading an hour for the last two days: [time, level in m, flow in m3/s]. Drawn as the small line on each city page."""
    out, last_hour = [], None
    for r in data_rows:
        hour = r[1].strip()[:13]
        if hour == last_hour:
            continue
        try:
            row = [r[1].strip(), float(r[2]) if r[2].strip() else None, float(r[6]) if r[6].strip() else None]
        except ValueError:
            continue
        if row[1] is None and row[2] is None:
            continue
        out.append(row)
        last_hour = hour
    return out[-48:]


def fetch_station(station: dict) -> dict:
    """Fetch latest hourly reading from Environment Canada Datamart (HPFX → dd fallback → WaterOffice)."""
    sid  = station["id"]
    prov = station["province"]
    url  = f"{DATAMART_BASE}/{prov}/hourly/{prov}_{sid}_hourly_hydrometric.csv"
    result = {
        "station_id":    sid,
        "station_name":  station["name"],
        "role":          station.get("role", "unknown"),
        "url":           url,
        "level_m":       None,
        "discharge_cms": None,
        "timestamp":     None,
        "status":        "unknown",
    }

    # If this station is flagged to use WaterOffice directly, skip HPFX
    if station.get("_use_wateroffice"):
        print(f"      (using WaterOffice RT fallback for {sid})")
        wo = fetch_station_wateroffice(sid)
        result.update(wo)
        return result

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "waterwatch-criticalto/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except Exception:
            fallback_url = url.replace(DATAMART_BASE, DATAMART_FALLBACK)
            req2 = urllib.request.Request(fallback_url, headers={"User-Agent": "waterwatch-criticalto/1.0"})
            with urllib.request.urlopen(req2, timeout=20) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        rows      = [r for r in csv.reader(io.StringIO(raw)) if r and r[0].strip()]
        data_rows = [r for r in rows[1:] if len(r) >= 7]
        if not data_rows:
            result["status"] = "no_data"
            return result
        latest = data_rows[-1]
        result["timestamp"]     = latest[1].strip()
        result["level_m"]       = float(latest[2]) if latest[2].strip() else None
        result["discharge_cms"] = float(latest[6]) if latest[6].strip() else None
        result["recent"]        = recent_readings(data_rows)
        result["status"]        = "ok"
    except urllib.error.HTTPError as e:
        if e.code == 404 and not station.get("_use_wateroffice"):
            # Auto-fallback to WaterOffice for any 404
            print(f"      (HPFX 404 for {sid} — trying WaterOffice RT)")
            wo = fetch_station_wateroffice(sid)
            result.update(wo)
        else:
            result["status"] = f"http_error_{e.code}"
    except Exception as e:
        result["status"] = f"error: {str(e)[:80]}"
    return result


# ── USGS STATION FETCH (NYC) ──────────────────────────────────────────────────

def fetch_station_usgs(station: dict) -> dict:
    """
    Fetch latest instantaneous reading from USGS NWIS IV API.
    Parameters: 00060 = discharge (cfs), 00065 = gauge height (ft)
    Returns values converted to SI (cms, m) for consistency with Canadian data.
    """
    site_no = station["id"]
    url = (
        f"{USGS_IV_BASE}"
        f"?format=rdb"
        f"&sites={site_no}"
        f"&parameterCd=00060,00065"
        f"&siteStatus=active"
    )
    result = {
        "station_id":    site_no,
        "station_name":  station["name"],
        "role":          station.get("role", "unknown"),
        "system":        station.get("system", ""),
        "url":           url,
        "level_m":       None,
        "discharge_cms": None,
        "level_ft":      None,
        "discharge_cfs": None,
        "timestamp":     None,
        "status":        "unknown",
        "data_source":   "USGS NWIS IV",
    }
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "waterwatch-criticalto/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        # USGS RDB format: comment lines start with #, then header, then units row, then data
        lines = [l for l in raw.splitlines() if not l.startswith("#") and l.strip()]
        if len(lines) < 3:
            result["status"] = "no_data"
            return result
        headers = lines[0].split("\t")
        # Skip the units row (lines[1]), data starts at lines[2]
        data_lines = [l.split("\t") for l in lines[2:] if l.strip()]
        if not data_lines:
            result["status"] = "no_data"
            return result
        latest = data_lines[-1]
        row = dict(zip(headers, latest))
        # Timestamp is in datetime_tz column or similar
        for ts_col in ["datetime", "20d"]:
            if ts_col in row and row[ts_col].strip():
                result["timestamp"] = row[ts_col].strip()
                break
        # Find discharge (00060) and gauge height (00065) columns
        # Column names follow pattern: {agency_cd}_{site_no}_{parameter_cd}_00000
        for col, val in row.items():
            if "00060" in col and not col.endswith("_cd"):
                try:
                    cfs = float(val)
                    result["discharge_cfs"] = cfs
                    result["discharge_cms"] = round(cfs * 0.028316847, 3)  # cfs → cms
                except (ValueError, TypeError):
                    pass
            if "00065" in col and not col.endswith("_cd"):
                try:
                    ft = float(val)
                    result["level_ft"] = ft
                    result["level_m"] = round(ft * 0.3048, 3)  # ft → m
                except (ValueError, TypeError):
                    pass
        result["status"] = "ok"
    except urllib.error.HTTPError as e:
        result["status"] = f"http_error_{e.code}"
    except Exception as e:
        result["status"] = f"error: {str(e)[:80]}"
    return result


# ── NYC DEP RESERVOIR SCRAPER ─────────────────────────────────────────────────

def fetch_nyc_dep_reservoirs() -> dict:
    """
    Scrape NYC DEP reservoir levels page (updated daily).
    Returns total system storage, per-reservoir breakdown, daily consumption,
    and precipitation data.
    """
    result = {"status": "unknown", "data_source": NYC_DEP_RESERVOIRS}
    try:
        req = urllib.request.Request(
            NYC_DEP_RESERVOIRS,
            headers={"User-Agent": "waterwatch-criticalto/1.0"}
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            html = resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        result["status"] = f"fetch_error: {str(e)[:80]}"
        return result

    try:
        # Extract report date (e.g. "May 22, 2026")
        date_m = re.search(r'(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}', html)
        result["report_date"] = date_m.group(0) if date_m else None

        # Total system storage %
        total_m = re.search(r'Current:\s*([\d.]+)', html)
        normal_m = re.search(r'Normal:\s*([\d.]+)', html)
        result["total_pct_usable"] = float(total_m.group(1)) if total_m else None
        result["total_pct_normal"] = float(normal_m.group(1)) if normal_m else None

        # Daily consumption (BG)
        consumption_m = re.search(r'(\d+/\d+/\d+)\s*([\d.]+)', html)
        if consumption_m:
            result["consumption_date"] = consumption_m.group(1)
            result["consumption_bg"]   = float(consumption_m.group(2))

        # Per-reservoir breakdown — parse "Name\nAvailable Capacity: X BG\n% of Usable Storage: Y"
        reservoirs = {}
        res_pattern = re.compile(
            r'\*?\*?([\w\s]+(?:Reservoir|System|Lake))\*?\*?\s*'
            r'Available Capacity:\s*([\d.]+)\s*BG\s*'
            r'%\s*of\s*Usable\s*Storage:\s*([\d.]+)',
            re.IGNORECASE
        )
        for m in res_pattern.finditer(html):
            name    = m.group(1).strip()
            avail   = float(m.group(2))
            pct     = float(m.group(3))
            key     = re.sub(r'\s+', '_', name.lower())
            reservoirs[key] = {
                "name":            name,
                "available_bg":    avail,
                "pct_usable":      pct,
            }
        result["reservoirs"] = reservoirs if reservoirs else None

        result["status"] = "ok" if result.get("total_pct_usable") is not None else "parse_incomplete"
        if result["reservoirs"]:
            print(f"    [NYC DEP] System: {result['total_pct_usable']}% of usable | {len(result['reservoirs'])} reservoirs | Consumption: {result.get('consumption_bg')} BG")
        else:
            print(f"    [NYC DEP] System: {result['total_pct_usable']}% (reservoir detail not parsed)")

    except Exception as e:
        result["status"] = f"parse_error: {str(e)[:80]}"

    return result


# ── NYC OPEN DATA WATER QUALITY FETCH ─────────────────────────────────────────

def fetch_nyc_opendata_wq() -> dict:
    """
    Fetch most recent drinking water quality distribution monitoring data
    from NYC Open Data via Socrata API (dataset bkwf-xfky).
    Monthly data: turbidity, coliform, fluoride, chlorine across distribution system.
    No API key required.
    """
    result = {"status": "unknown", "data_source": NYC_OPENDATA_WQ}
    try:
        url = f"{NYC_OPENDATA_WQ}?$order=sample_date+DESC&$limit=50"
        req = urllib.request.Request(url, headers={
            "User-Agent": "waterwatch-criticalto/1.0",
            "Accept":     "application/json",
        })
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not data:
            result["status"] = "no_data"
            return result
        # Summarize most recent period
        latest = data[0]
        result["latest_sample_date"]    = latest.get("sample_date")
        result["latest_sample_site"]    = latest.get("sample_site")
        result["turbidity_ntu"]         = latest.get("turbidity")
        result["residual_chlorine_mgl"] = latest.get("residual_free_chlorine")
        result["fluoride_mgl"]          = latest.get("fluoride")
        result["coliform_per_100ml"]    = latest.get("coliform_total_count_per_100ml")
        result["sample_count"]          = len(data)
        result["status"]                = "ok"
        print(f"    [NYC OpenData WQ] Latest: {result['latest_sample_date']} | turbidity={result['turbidity_ntu']} NTU | Cl={result['residual_chlorine_mgl']} mg/L")
    except Exception as e:
        result["status"] = f"error: {str(e)[:80]}"
    return result



# ── STATION LIST CHECK ────────────────────────────────────────────────────────

STATION_LIST_URL = "https://dd.weather.gc.ca/hydrometric/doc/hydrometric_StationList.csv"
_REALTIME_IDS = None

def realtime_ids() -> set:
    """IDs in ECCC's real-time network. Empty set if the list can't be read (then nothing is skipped)."""
    global _REALTIME_IDS
    if _REALTIME_IDS is None:
        try:
            req = urllib.request.Request(STATION_LIST_URL, headers={"User-Agent": "waterwatch-criticalto/1.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read().decode("utf-8-sig", errors="replace")
            _REALTIME_IDS = {r[0].strip() for r in csv.reader(io.StringIO(raw)) if r and len(r[0].strip()) == 7}
            print(f"  Real-time station list: {len(_REALTIME_IDS)} stations")
        except Exception as e:
            print(f"  WARNING: could not read station list ({str(e)[:60]}); skipping ID check")
            _REALTIME_IDS = set()
    return _REALTIME_IDS

# ── FRESHNESS GUARDS ──────────────────────────────────────────────────────────

STALE_HOURS = 48          # a station reading older than this is marked "stale"
VERIFY_DAYS = 14          # in-season restriction info older than this is flagged

def mark_stale(station: dict) -> dict:
    """Downgrade an 'ok' station whose latest reading is older than STALE_HOURS."""
    ts = station.get("timestamp")
    if station.get("status") == "ok" and ts:
        try:
            t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            age_h = (datetime.now(timezone.utc) - t).total_seconds() / 3600
            station["age_hours"] = round(age_h, 1)
            if age_h > STALE_HOURS:
                station["status"] = "stale"
        except ValueError:
            pass
    return station

def apply_season(restriction: dict) -> dict:
    """Outside a city's restriction season, report no restrictions; in season, flag unverified data."""
    r = dict(restriction)
    today = datetime.now()
    start, end = r.get("season_start"), r.get("season_end")
    if start and end:
        s_dt = datetime.strptime(f"{today.year}-{start}", "%Y-%m-%d")
        e_dt = datetime.strptime(f"{today.year}-{end}", "%Y-%m-%d")
        in_season = s_dt <= today <= e_dt
        r["in_season"] = in_season
        if not in_season:
            nxt = s_dt if today < s_dt else s_dt.replace(year=today.year + 1)
            r.update(stage=0, stage_label="No seasonal restrictions",
                     prohibitions=[], permitted=["all outdoor water use"],
                     season_note=f"Restrictions apply {start} to {end}; next season starts {nxt:%Y-%m-%d}",
                     next_season_start=nxt.strftime("%Y-%m-%d"),
                     days_to_season=(nxt - today).days)
    if r.get("end_date") and r.get("stage", 0) > 0:
        e = datetime.strptime(r["end_date"], "%Y-%m-%d")
        r["days_remaining"] = max(0, (e - today).days)
    else:
        r["days_remaining"] = 0
    if r.get("last_verified") and r.get("in_season", True) and r.get("stage", 0) > 0:
        age = (today - datetime.strptime(r["last_verified"], "%Y-%m-%d")).days
        r["verified_age_days"] = age
        r["needs_verification"] = age > VERIFY_DAYS
    return r

# ── PAYLOAD BUILDER ───────────────────────────────────────────────────────────

def build_city_payload(city_key: str, config: dict) -> dict:
    """Build the full JSON payload for one city."""
    now_utc = datetime.now(timezone.utc).isoformat()

    # ── Station fetch: USGS (NYC) or Environment Canada (all others)
    station_data = {}
    if config.get("_fetch_usgs"):
        for key, station in config["stations"].items():
            print(f"    {station['name']} ({station['id']}) [USGS]...")
            station_data[key] = fetch_station_usgs(station)
    else:
        ids = realtime_ids()
        for key, station in config["stations"].items():
            print(f"    {station['name']} ({station['id']})...")
            if ids and station["id"] not in ids:
                print(f"      WARNING: {station['id']} is not in ECCC's real-time network; check the ID")
                station_data[key] = {"station_id": station["id"], "station_name": station["name"],
                                     "role": station.get("role", "unknown"), "status": "not_in_realtime_network"}
                continue
            station_data[key] = fetch_station(station)

    station_data = {k: mark_stale(v) for k, v in station_data.items()}
    restriction = apply_season(config["restriction"])

    payload = {
        "meta":             {**config["meta"], "generated_utc": now_utc,
                             "data_licences": ["Open Government Licence – Canada (Environment and Climate Change Canada)"]},
        "source":           config.get("source", {}),
        "storage":          config.get("storage", {}),
        "treatment":        config.get("treatment", {}),
        "restriction":      restriction,
        "snowpack":         config.get("snowpack", {}),
        "risk":             config.get("risk", {}),
        "use":              config.get("use", {}),
        "egress":           config.get("egress", {}),
        "watershed_inflow": station_data,
    }

    # Calgary: Glenmore reservoir
    if config.get("_fetch_glenmore"):
        print(f"    Glenmore Reservoir ({GLENMORE_STATION})...")
        # A change in the Alberta file must never take the rest of Calgary down with it.
        try:
            glenmore_result = fetch_glenmore()
        except Exception as e:
            glenmore_result = {"status": f"parse_error: {type(e).__name__}: {str(e)[:60]}"}
        payload["glenmore"] = glenmore_result
        print(f"    [Glenmore] status={glenmore_result.get('status')} pct={glenmore_result.get('pct_capacity')}")

    # NYC: DEP reservoir levels
    if config.get("_fetch_dep_reservoirs"):
        print(f"    NYC DEP reservoir levels...")
        payload["dep_reservoirs"] = fetch_nyc_dep_reservoirs()

    # NYC: Open Data water quality
    if config.get("_fetch_nyc_opendata"):
        print(f"    NYC Open Data drinking water quality...")
        payload["distribution_quality"] = fetch_nyc_opendata_wq()

    # Legacy compatibility keys
    if "watershed_context" in config:
        payload["watershed_context"] = config["watershed_context"]
    if "reservoirs" in config:
        payload["reservoirs"] = config["reservoirs"]

    return payload


# ── MAIN ──────────────────────────────────────────────────────────────────────

def main():
    print("waterwatch.criticalto.ca — national data fetch")
    print(f"  Time (UTC): {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')}")
    print(f"  Cities ({len(CITIES)}): {', '.join(CITIES.keys())}")

    out_dir = Path(__file__).parent.parent / "site" / "data"
    out_dir.mkdir(parents=True, exist_ok=True)

    results = {}
    for city_key, config in CITIES.items():
        print(f"\n  [{config['meta']['city']}]")
        try:
            payload  = build_city_payload(city_key, config)
            out_path = out_dir / f"{city_key}.json"
            with open(out_path, "w") as f:
                json.dump(payload, f, indent=2)
            print(f"  Written -> {out_path}")
            ok    = sum(1 for s in payload["watershed_inflow"].values() if str(s.get("status","")).startswith("ok"))
            total = len(payload["watershed_inflow"])
            print(f"  Stations: {ok}/{total} ok")
            for key, s in payload["watershed_inflow"].items():
                level  = f"{s['level_m']}m"         if s.get("level_m")       is not None else "n/a"
                flow   = f"{s['discharge_cms']} cms" if s.get("discharge_cms") is not None else "n/a"
                # FIX: sanitize status string — pipe character | in exception messages
                # causes Python format spec crash; also guard against None
                status_display = str(s.get("status") or "unknown").replace("|", "/")
                print(f"    {key:20} [{status_display:36}]  level={level}  flow={flow}")
            restriction = payload.get("restriction", {})
            stage = restriction.get("stage_label") or f"Stage {restriction.get('stage', 0)}"
            days  = restriction.get("days_remaining", 0)
            print(f"  Restriction: {stage}  ({days} days remaining)")
            results[city_key] = f"ok ({ok}/{total} stations)"
        except Exception as e:
            print(f"  ERROR: {e}")
            results[city_key] = f"error: {e}"

    print(f"\n  Summary:")
    for city, status in results.items():
        print(f"    {city:16} {status}")
    print("\n  Done.")


if __name__ == "__main__":
    main()
