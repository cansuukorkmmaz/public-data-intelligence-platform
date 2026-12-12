"""Streamlit dashboard. It consumes only the public REST API, never the database directly."""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import altair as alt
import httpx
import pandas as pd
import streamlit as st

API_URL = os.getenv("PDIP_API_URL", "http://localhost:8000").rstrip("/")

st.set_page_config(page_title="Public Data Intelligence Platform", layout="wide")


@st.cache_data(ttl=300, show_spinner=False)
def api_get(path: str, params: dict[str, Any] | None = None) -> Any:
    response = httpx.get(f"{API_URL}{path}", params=params, timeout=20)
    response.raise_for_status()
    return response.json()


def frame(path: str, params: dict[str, Any] | None = None) -> pd.DataFrame:
    return pd.DataFrame(api_get(path, params))


st.title("Public Data Intelligence Platform")
st.caption("Open data for Türkiye: USGS earthquakes · Open-Meteo weather · ECB exchange rates")

try:
    api_get("/health")
except httpx.HTTPError as exc:
    st.error(f"API is not reachable at {API_URL}: {exc}")
    st.stop()

with st.sidebar:
    st.header("Filters")
    end = st.date_input("End date", value=datetime.now(tz=ZoneInfo("Europe/Istanbul")).date())
    start = st.date_input("Start date", value=end - timedelta(days=30))
    min_mag = st.slider("Minimum magnitude", 2.5, 7.0, 2.5, 0.1)
    window = {"start_date": start.isoformat(), "end_date": end.isoformat()}

tab_quakes, tab_city, tab_fx, tab_ops = st.tabs(
    ["Earthquakes", "City overview", "Exchange rates", "Pipeline health"]
)

with tab_quakes:
    page = api_get("/v1/earthquakes", {**window, "min_magnitude": min_mag, "limit": 500})
    quakes = pd.DataFrame(page["items"])
    c1, c2, c3 = st.columns(3)
    c1.metric("Earthquakes", page["total"])
    if quakes.empty:
        st.info("No earthquakes match the filters.")
    else:
        quakes["magnitude"] = quakes["magnitude"].astype(float)
        c2.metric("Largest magnitude", f"{quakes['magnitude'].max():.1f}")
        c3.metric("M4+ events", int((quakes["magnitude"] >= 4).sum()))
        st.map(quakes, latitude="latitude", longitude="longitude", size="magnitude")
        daily = frame("/v1/earthquakes/daily", window)
        if not daily.empty:
            chart = (
                alt.Chart(daily)
                .mark_bar()
                .encode(
                    x=alt.X("occurred_date:T", title="Date"),
                    y=alt.Y("sum(earthquake_count):Q", title="Earthquakes"),
                    color=alt.Color("region:N", title="Region"),
                    tooltip=[
                        "occurred_date:T",
                        "region:N",
                        "earthquake_count:Q",
                        "max_magnitude:Q",
                    ],
                )
            )
            st.altair_chart(chart, width="stretch")
        st.dataframe(
            quakes[["occurred_at", "magnitude", "depth_km", "place", "nearest_city_slug"]],
            hide_index=True,
            width="stretch",
        )

with tab_city:
    cities = frame("/v1/cities")
    slug = st.selectbox(
        "City",
        cities["city_slug"],
        format_func=lambda s: cities.set_index("city_slug").loc[s, "city_name"],
    )
    overview = frame(f"/v1/cities/{slug}/overview", window)
    if overview.empty:
        st.info("No data for this city and period yet.")
    else:
        for col in ("temperature_min_c", "temperature_max_c", "precipitation_mm", "usd_try"):
            overview[col] = overview[col].astype(float)
        radius = int(overview["radius_km"].iloc[0])
        k1, k2, k3 = st.columns(3)
        k1.metric("Avg. max temperature", f"{overview['temperature_max_c'].mean():.1f} °C")
        k2.metric("Total precipitation", f"{overview['precipitation_mm'].sum():.0f} mm")
        k3.metric(
            f"Earthquakes within {radius} km", int(overview["earthquakes_within_radius"].sum())
        )
        temps = overview.melt(
            id_vars="date_day",
            value_vars=["temperature_min_c", "temperature_max_c"],
            var_name="series",
            value_name="°C",
        )
        st.altair_chart(
            alt.Chart(temps).mark_line().encode(x="date_day:T", y="°C:Q", color="series:N"),
            width="stretch",
        )

with tab_fx:
    latest = frame("/v1/fx/latest")
    if latest.empty:
        st.info("No exchange-rate data yet.")
    else:
        cols = st.columns(len(latest))
        for col, row in zip(cols, latest.itertuples(), strict=True):
            change = float(row.change_pct_1d) if row.change_pct_1d is not None else None
            col.metric(
                f"{row.currency_code}/TRY",
                f"{float(row.try_per_unit):,.4f}",
                f"{change:+.2f}%" if change is not None else None,
            )
        currency = st.radio("Currency", ["USD", "EUR", "GBP", "CHF", "JPY"], horizontal=True)
        history = frame(f"/v1/fx/{currency}", window)
        if not history.empty:
            history = history.melt(
                id_vars="rate_date",
                value_vars=["try_per_unit", "moving_avg_7d", "moving_avg_30d"],
                var_name="series",
                value_name="TRY",
            )
            history["TRY"] = history["TRY"].astype(float)
            st.altair_chart(
                alt.Chart(history)
                .mark_line()
                .encode(
                    x="rate_date:T", y=alt.Y("TRY:Q", scale=alt.Scale(zero=False)), color="series:N"
                ),
                width="stretch",
            )

with tab_ops:
    st.subheader("Sources")
    st.dataframe(frame("/v1/pipeline/sources"), hide_index=True, width="stretch")
    st.subheader("Recent runs")
    st.dataframe(frame("/v1/pipeline/runs", {"limit": 50}), hide_index=True, width="stretch")
