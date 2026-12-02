"""Build data/calgary.duckdb from five City of Calgary open-data extracts (see data/raw/).

Inputs (data/raw/):
  communities_gdf.csv           community boundaries (WKT polygons): code, name, class, sector
  community_census_cleaned.csv  one row per residential community: residents, dwellings, age and housing mix
  modes_2016_cleaned.csv        2016 commute-mode counts per community
  crime_20122019_cleaned.csv    monthly crime and disorder counts per community, 2012-2019
  processed_incidents.csv       real-time traffic incidents, Dec 2016 - Oct 2026 (timestamps are UTC)

Run:  python datasets/calgary/build.py [--raw-dir data/raw] [--db data/calgary.duckdb]
Build-time extras (not needed to run the app): pip install shapely pyproj
"""
import argparse
import pathlib
import re

import duckdb
import pandas as pd

LOCAL_TZ = "America/Edmonton"


def _norm(name: str) -> str:
    """Normalise a community name so 'SCARBORO/ SUNALTA WEST' matches 'SCARBORO/SUNALTA WEST'."""
    return re.sub(r"\s*/\s*", "/", str(name).upper().strip())


def _geometry_stats(wkt_series: pd.Series) -> pd.DataFrame:
    """Centroid (lat/lon) and equal-area area (km2) for each WKT polygon."""
    from pyproj import CRS, Transformer
    import numpy as np
    import shapely
    from shapely import wkt

    aea = CRS.from_proj4("+proj=aea +lat_1=50 +lat_2=52 +lat_0=51 +lon_0=-114 +datum=WGS84 +units=m")
    tr = Transformer.from_crs("EPSG:4326", aea, always_xy=True)

    def to_m(g):
        return shapely.transform(g, lambda a: np.column_stack(tr.transform(a[:, 0], a[:, 1])))
    rows = []
    for w in wkt_series:
        g = wkt.loads(w)
        c = g.representative_point() if not g.centroid.within(g) else g.centroid
        rows.append((c.y, c.x, to_m(g).area / 1e6))
    return pd.DataFrame(rows, columns=["centroid_lat", "centroid_lon", "area_km2"], index=wkt_series.index)


def _sql_path(p: pathlib.Path) -> str:
    return str(p).replace("'", "''")


def main(db_path: str = "data/calgary.duckdb", raw_dir: str = "data/raw") -> None:
    raw = pathlib.Path(raw_dir)
    f = {k: raw / v for k, v in {
        "gdf": "communities_gdf.csv", "census": "community_census_cleaned.csv", "modes": "modes_2016_cleaned.csv",
        "crime": "crime_20122019_cleaned.csv", "inc": "processed_incidents.csv"}.items()}
    missing = [str(p) for p in f.values() if not p.exists()]
    if missing:
        raise FileNotFoundError(f"Missing raw files: {missing}. Put the five CSV extracts in {raw}/.")

    out = pathlib.Path(db_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    con = duckdb.connect(str(out))

    # ------------------------------------------------------------------ dim_community
    gdf = con.execute(f"SELECT comm_code, comm_name, class, sector, geometry FROM read_csv('{_sql_path(f['gdf'])}')").fetchdf()
    gdf = gdf.join(_geometry_stats(gdf["geometry"])).drop(columns="geometry")
    gdf["sector"] = gdf["sector"].where(gdf["sector"].notna(), None)

    crime_names = con.execute(f"""
        SELECT "Community Name" AS crime_name,
               mode("Sector") AS sector,
               any_value(regexp_extract("Community Center Point", '\\(([-0-9.]+),', 1)::DOUBLE) AS lat,
               any_value(regexp_extract("Community Center Point", ',\\s*([-0-9.]+)\\)', 1)::DOUBLE) AS lon
        FROM read_csv('{_sql_path(f['crime'])}') GROUP BY 1""").fetchdf()

    gdf["key"] = gdf["comm_name"].map(_norm)
    by_key = dict(zip(gdf["key"], gdf["comm_code"]))
    name_map, extra = [], []
    for r in crime_names.itertuples():
        code = by_key.get(_norm(r.crime_name))
        if code is None:      # in the crime file but not in the boundary file: keep it, flagged by its class
            code = r.crime_name if re.fullmatch(r"\d{2}[A-Z]", r.crime_name) else "CFB-PMQ"
            cls = "Residual Sub Area" if re.fullmatch(r"\d{2}[A-Z]", r.crime_name) else "Other"
            extra.append({"comm_code": code, "comm_name": r.crime_name, "class": cls, "sector": r.sector,
                          "centroid_lat": r.lat, "centroid_lon": r.lon, "area_km2": None})
        name_map.append((r.crime_name, code))
    dim = pd.concat([gdf.drop(columns="key"), pd.DataFrame(extra)], ignore_index=True)
    dim = dim.rename(columns={"class": "community_class"})
    con.register("dim_df", dim)
    con.register("name_map_df", pd.DataFrame(name_map, columns=["crime_name", "comm_code"]))
    con.execute("""
        CREATE TABLE dim_community AS
        SELECT comm_code::VARCHAR AS comm_code, comm_name::VARCHAR AS comm_name, community_class::VARCHAR AS community_class,
               sector::VARCHAR AS sector, ROUND(area_km2, 3)::DOUBLE AS area_km2,
               ROUND(centroid_lat, 6)::DOUBLE AS centroid_lat, ROUND(centroid_lon, 6)::DOUBLE AS centroid_lon
        FROM dim_df ORDER BY comm_code""")

    # ------------------------------------------------------------------ fact_crime_monthly + fact_population_yearly
    con.execute(f"""
        CREATE TEMP TABLE s_crime AS
        SELECT m.comm_code, strptime(c."Date", '%Y/%m')::DATE AS month_start, c."Group Category" AS group_category,
               c."Category" AS category, c."Crime Count" AS crime_count, c."Resident Count" AS resident_count
        FROM read_csv('{_sql_path(f['crime'])}') c JOIN name_map_df m ON m.crime_name = c."Community Name\"""")
    con.execute("""
        CREATE TABLE fact_crime_monthly AS
        SELECT comm_code, month_start, year(month_start)::INTEGER AS year, month(month_start)::INTEGER AS month_num,
               group_category, category, SUM(crime_count)::INTEGER AS crime_count
        FROM s_crime GROUP BY comm_code, month_start, group_category, category
        ORDER BY comm_code, month_start, category""")
    con.execute("""
        CREATE TABLE fact_population_yearly AS
        SELECT comm_code, year(month_start)::INTEGER AS year, MAX(resident_count)::INTEGER AS residents
        FROM s_crime WHERE resident_count IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2""")

    # ------------------------------------------------------------------ fact_census
    con.execute(f"""
        CREATE TABLE fact_census AS
        SELECT COMM_CODE AS comm_code, res_cnt::INTEGER AS residents, dwell_cnt::INTEGER AS dwellings,
               pop_rank::INTEGER AS population_rank,
               ROUND(share_child_0_14 * 100, 2) AS child_0_14_pct, ROUND(share_youth_15_24 * 100, 2) AS youth_15_24_pct,
               ROUND(share_adult_25_64 * 100, 2) AS adult_25_64_pct, ROUND(share_senior_65p * 100, 2) AS senior_65p_pct,
               NULLIF(COMM_STRUCTURE, '0') AS community_structure, SRG AS growth_status,
               persons_per_dwelling::DOUBLE AS persons_per_dwelling,
               ROUND(share_apartment * 100, 2) AS apartment_pct, ROUND(share_attached * 100, 2) AS attached_pct,
               ROUND(share_single_family * 100, 2) AS single_family_pct,
               occupied::INTEGER AS occupied_dwellings, ROUND(own_rate * 100, 2) AS owner_occupied_pct,
               ROUND(vacancy_rate * 100, 2) AS vacancy_pct, ROUND(share_one_person_hh * 100, 2) AS one_person_hh_pct,
               ROUND(share_large_hh * 100, 2) AS large_hh_pct,
               (res_cnt >= 500 AND occupied IS NOT NULL AND persons_per_dwelling < 10) AS is_reliable
        FROM read_csv('{_sql_path(f['census'])}') ORDER BY pop_rank, COMM_CODE""")

    # ------------------------------------------------------------------ fact_commute_2016
    con.execute(f"""
        CREATE TABLE fact_commute_2016 AS
        SELECT comm_code, drovealone::INTEGER AS drove_alone, carpool_dr::INTEGER AS carpool_driver,
               carpool_pa::INTEGER AS carpool_passenger, transit::INTEGER AS transit, walk::INTEGER AS walk,
               bicycle::INTEGER AS bicycle, motorcycle::INTEGER AS motorcycle, work_home::INTEGER AS work_from_home,
               other::INTEGER AS other_mode, nowork::INTEGER AS not_working,
               total_wono::INTEGER AS commuters_total, total::INTEGER AS respondents_total,
               TRY_CAST(bicycle_pct AS DOUBLE) AS bicycle_pct, TRY_CAST(walk_pct AS DOUBLE) AS walk_pct,
               TRY_CAST(transit_pct AS DOUBLE) AS transit_pct,
               TRY_CAST(active_commuting_pct AS DOUBLE) AS active_commuting_pct,
               ROUND(100.0 * drovealone / NULLIF(total_wono, 0), 2) AS drove_alone_pct,
               ROUND(100.0 * (carpool_dr + carpool_pa) / NULLIF(total_wono, 0), 2) AS carpool_pct,
               ROUND(100.0 * work_home / NULLIF(total_wono, 0), 2) AS work_from_home_pct
        FROM read_csv('{_sql_path(f['modes'])}') ORDER BY comm_code""")

    # ------------------------------------------------------------------ fact_traffic_incident
    # Source timestamps are UTC. Local (Calgary) time is what people mean by "morning rush hour".
    con.execute(f"""
        CREATE TABLE fact_traffic_incident AS
        WITH s AS (
          SELECT *, (start_dt_utc AT TIME ZONE 'UTC') AT TIME ZONE '{LOCAL_TZ}' AS start_local
          FROM read_csv('{_sql_path(f['inc'])}'))
        SELECT incident_id, start_dt_utc AS start_utc, start_local, start_local::DATE AS local_date,
               year(start_local)::INTEGER AS year, month(start_local)::INTEGER AS month_num,
               hour(start_local)::INTEGER AS hour_local, isodow(start_local)::INTEGER AS weekday_num,
               (isodow(start_local) >= 6)::INTEGER AS is_weekend,
               CASE WHEN month(start_local) IN (12, 1, 2) THEN 'Winter' WHEN month(start_local) IN (3, 4, 5) THEN 'Spring'
                    WHEN month(start_local) IN (6, 7, 8) THEN 'Summer' ELSE 'Fall' END AS season,
               incident_info AS location, description, quadrant, latitude, longitude, comm_code,
               vehicle_incident::INTEGER AS vehicle_incident, pedestrian_incident::INTEGER AS pedestrian_incident,
               cyclist_incident::INTEGER AS cyclist_incident,
               pedestrian_or_cyclist_incident::INTEGER AS pedestrian_or_cyclist_incident,
               emergency_response::INTEGER AS emergency_response, ems_response::INTEGER AS ems_response,
               lane_blocking::INTEGER AS lane_blocking, road_closure::INTEGER AS road_closure,
               traffic_disruption::INTEGER AS traffic_disruption, ongoing_incident::INTEGER AS ongoing_incident,
               construction_related::INTEGER AS construction_related,
               debris_or_road_hazard::INTEGER AS debris_or_road_hazard, breakdown::INTEGER AS breakdown,
               power_outage::INTEGER AS power_outage, weather_related::INTEGER AS weather_related,
               large_gathering_public_demonstration::INTEGER AS large_gathering,
               involving_the_c_train_or_a_train::INTEGER AS involves_ctrain
        FROM s ORDER BY start_utc""")

    # ------------------------------------------------------------------ mart_community_safety
    # One pre-joined row per census community: the analysis table behind the team report
    # "Pedestrian and Cyclist Safety Within Calgary Communities". Deliberately mixes periods (as the report does):
    # crime 2017-2019, incidents Dec 2016 - Oct 2026, population = census snapshot.
    con.execute("""
        CREATE TABLE mart_community_safety AS
        WITH cr AS (
          SELECT comm_code, SUM(crime_count) AS crimes FROM fact_crime_monthly
          WHERE group_category = 'Crime' AND year BETWEEN 2017 AND 2019 GROUP BY comm_code),
        inc AS (
          SELECT comm_code, SUM(pedestrian_incident) AS ped, SUM(cyclist_incident) AS cyc
          FROM fact_traffic_incident GROUP BY comm_code)
        SELECT f.comm_code, d.comm_name, d.community_class, d.sector, f.residents AS residents_2019,
               cr.crimes::INTEGER AS crime_2017_2019,
               COALESCE(inc.ped, 0)::INTEGER AS ped_incidents, COALESCE(inc.cyc, 0)::INTEGER AS cyc_incidents,
               1000.0 * cr.crimes / f.residents AS crime_per_1000,
               1000.0 * COALESCE(inc.ped, 0) / f.residents AS ped_per_1000,
               1000.0 * COALESCE(inc.cyc, 0) / f.residents AS cyc_per_1000,
               m.active_commuting_pct, m.walk_pct, m.bicycle_pct, f.apartment_pct,
               d.centroid_lat, d.centroid_lon,
               (cr.comm_code IS NOT NULL) AS has_crime_data,
               (d.community_class = 'Residential' AND f.residents >= 1000 AND cr.comm_code IS NOT NULL) AS in_analysis
        FROM fact_census f
        JOIN dim_community d USING (comm_code)
        LEFT JOIN cr USING (comm_code)
        LEFT JOIN inc USING (comm_code)
        LEFT JOIN fact_commute_2016 m USING (comm_code)
        ORDER BY f.comm_code""")

    # ------------------------------------------------------------------ integrity checks
    checks = {
        "crime rows without community": "SELECT COUNT(*) FROM fact_crime_monthly c LEFT JOIN dim_community d USING (comm_code) WHERE d.comm_code IS NULL",
        "census rows without community": "SELECT COUNT(*) FROM fact_census c LEFT JOIN dim_community d USING (comm_code) WHERE d.comm_code IS NULL",
        "commute rows without community": "SELECT COUNT(*) FROM fact_commute_2016 c LEFT JOIN dim_community d USING (comm_code) WHERE d.comm_code IS NULL",
        "incident rows without community": "SELECT COUNT(*) FROM fact_traffic_incident c LEFT JOIN dim_community d USING (comm_code) WHERE d.comm_code IS NULL",
        "duplicate crime keys": "SELECT COUNT(*) - COUNT(DISTINCT (comm_code, month_start, category)) FROM fact_crime_monthly",
        "duplicate incident ids": "SELECT COUNT(*) - COUNT(DISTINCT incident_id) FROM fact_traffic_incident",
    }
    for label, sql in checks.items():
        n = con.execute(sql).fetchone()[0]
        if n:
            raise RuntimeError(f"Integrity check failed: {label} = {n}")
    for t in ("dim_community", "fact_crime_monthly", "fact_population_yearly", "fact_census", "fact_commute_2016",
              "fact_traffic_incident", "mart_community_safety"):
        print(f"{t}: {con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]:,} rows")
    con.close()
    print(f"Built {out} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/calgary.duckdb")
    ap.add_argument("--raw-dir", default="data/raw")
    a = ap.parse_args()
    main(a.db, a.raw_dir)
