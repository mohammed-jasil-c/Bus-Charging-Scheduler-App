"""
Bus Charging Scheduler — Streamlit Application

Main entry point for the Streamlit web app. Provides:
  - Scenario selection dropdown
  - Scenario input summary (buses, weights)
  - Per-bus timetable with complete timeline
  - Per-station queue view with tabs
"""

import streamlit as st
import pandas as pd
from pathlib import Path

from scheduler.loader import load_scenario, list_scenarios
from scheduler.engine import run_scheduler
from scheduler.models import format_hhmm, ScheduleResult


# ─── Page Configuration ──────────────────────────────────────────────────────

st.set_page_config(
    page_title="Bus Charging Scheduler",
    page_icon="🚌",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ─── Operator Colors ─────────────────────────────────────────────────────────

OPERATOR_COLORS = {
    "kpn":      "#2563EB",  # Blue
    "freshbus": "#16A34A",  # Green
    "flixbus":  "#EA580C",  # Orange
}

OPERATOR_BG_COLORS = {
    "kpn":      "#DBEAFE",
    "freshbus": "#DCFCE7",
    "flixbus":  "#FED7AA",
}


def format_wait(minutes: float) -> str:
    """Format wait time — show '—' for zero wait."""
    if minutes < 0.5:
        return "—"
    return f"{int(round(minutes))} min"


def format_duration(minutes: float) -> str:
    """Format a duration in minutes as 'Xh Ym'."""
    h = int(minutes) // 60
    m = int(minutes) % 60
    if h > 0:
        return f"{h}h {m:02d}m"
    return f"{m}m"


# ─── Custom CSS ───────────────────────────────────────────────────────────────

st.markdown("""
<style>
    /* Main title styling */
    .main-title {
        font-size: 2.2rem;
        font-weight: 700;
        color: #1E293B;
        margin-bottom: 0.2rem;
        display: flex;
        align-items: center;
        gap: 0.5rem;
    }
    .main-subtitle {
        font-size: 1rem;
        color: #64748B;
        margin-bottom: 1.5rem;
    }
    
    /* Section headers */
    .section-header {
        font-size: 1.3rem;
        font-weight: 600;
        color: #1E293B;
        margin: 1.5rem 0 0.8rem 0;
        padding-bottom: 0.4rem;
        border-bottom: 2px solid #E2E8F0;
    }
    
    /* Weight badges */
    .weight-container {
        display: flex;
        gap: 1rem;
        margin: 0.8rem 0;
        flex-wrap: wrap;
    }
    .weight-badge {
        display: inline-flex;
        align-items: center;
        gap: 0.4rem;
        padding: 0.4rem 0.8rem;
        border-radius: 0.5rem;
        font-size: 0.9rem;
        font-weight: 500;
    }
    .weight-badge.individual { background: #EDE9FE; color: #6D28D9; }
    .weight-badge.operator   { background: #FEF3C7; color: #B45309; }
    .weight-badge.overall    { background: #E0F2FE; color: #0369A1; }
    .weight-value {
        font-weight: 700;
        font-size: 1rem;
    }
    
    /* Operator badges */
    .op-kpn      { color: #2563EB; font-weight: 600; }
    .op-freshbus { color: #16A34A; font-weight: 600; }
    .op-flixbus  { color: #EA580C; font-weight: 600; }
    
    /* Summary stats */
    .stats-row {
        display: flex;
        gap: 1.5rem;
        margin: 1rem 0;
        flex-wrap: wrap;
    }
    .stat-card {
        background: #F8FAFC;
        border: 1px solid #E2E8F0;
        border-radius: 0.75rem;
        padding: 0.8rem 1.2rem;
        min-width: 140px;
    }
    .stat-label {
        font-size: 0.75rem;
        color: #94A3B8;
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }
    .stat-value {
        font-size: 1.3rem;
        font-weight: 700;
        color: #1E293B;
    }
    
    /* Scenario description */
    .scenario-desc {
        background: #F1F5F9;
        border-left: 4px solid #3B82F6;
        padding: 0.8rem 1rem;
        border-radius: 0 0.5rem 0.5rem 0;
        margin: 0.5rem 0 1rem 0;
        color: #475569;
        font-size: 0.95rem;
    }
    
    /* Validation error */
    .validation-error {
        background: #FEF2F2;
        border: 1px solid #FECACA;
        border-radius: 0.5rem;
        padding: 0.6rem 1rem;
        color: #DC2626;
        font-size: 0.9rem;
        margin: 0.3rem 0;
    }
</style>
""", unsafe_allow_html=True)


# ─── Title ────────────────────────────────────────────────────────────────────

st.markdown('<div class="main-title">🚌 Bus Charging Scheduler</div>', unsafe_allow_html=True)
st.markdown(
    '<div class="main-subtitle">'
    'Weighted scheduling engine for electric bus fleet charging — '
    'Bengaluru–Kochi Express Route'
    '</div>',
    unsafe_allow_html=True,
)


# ─── Scenario Selection ──────────────────────────────────────────────────────

scenarios = list_scenarios("scenarios")

if not scenarios:
    st.error("No scenario files found in the `scenarios/` directory.")
    st.stop()

scenario_options = {f"{s['name']}": s for s in scenarios}
selected_name = st.selectbox(
    "Select Scenario",
    options=list(scenario_options.keys()),
    help="Choose a scenario to run the scheduling algorithm on.",
)

selected_scenario_meta = scenario_options[selected_name]


# ─── Load and Run ─────────────────────────────────────────────────────────────

@st.cache_data
def load_and_run(path: str) -> dict:
    """Load scenario and run scheduler (cached for performance)."""
    scenario = load_scenario(path)
    result = run_scheduler(scenario)
    # Convert to a serializable format for caching
    return {
        "scenario": scenario,
        "result": result,
    }


try:
    data = load_and_run(selected_scenario_meta["path"])
    scenario = data["scenario"]
    result = data["result"]
except Exception as e:
    st.error(f"Error loading scenario: {e}")
    st.stop()


# ─── Scenario Description ────────────────────────────────────────────────────

st.markdown(
    f'<div class="scenario-desc">'
    f'<strong>{scenario.name}</strong> — {scenario.description}'
    f'</div>',
    unsafe_allow_html=True,
)


# ─── Validation Errors ───────────────────────────────────────────────────────

if not result.is_valid:
    invalid_buses = [s for s in result.bus_schedules if not s.is_valid]
    for sched in invalid_buses:
        for err in sched.validation_errors:
            st.error(f"⚠️ **{sched.bus_id}**: {err}")


# ═══════════════════════════════════════════════════════════════════════════════
# 📋 SCENARIO INPUT
# ═══════════════════════════════════════════════════════════════════════════════

st.markdown('<div class="section-header">📋 Scenario Input</div>', unsafe_allow_html=True)

# Weights display
w = scenario.weights
st.markdown(
    f'<div class="weight-container">'
    f'  <span class="weight-badge individual">🎯 Individual: <span class="weight-value">{w.individual}</span></span>'
    f'  <span class="weight-badge operator">🏢 Operator: <span class="weight-value">{w.operator}</span></span>'
    f'  <span class="weight-badge overall">🌐 Overall: <span class="weight-value">{w.overall}</span></span>'
    f'</div>',
    unsafe_allow_html=True,
)

# Bus input table
bus_input_data = []
for bus in scenario.buses:
    bus_input_data.append({
        "Bus ID": bus.id,
        "Operator": bus.operator.upper(),
        "Direction": bus.direction,
        "Origin": bus.origin,
        "Destination": bus.destination,
        "Departure": bus.departure_time,
    })

df_input = pd.DataFrame(bus_input_data)

# Show BK and KB side by side
col1, col2 = st.columns(2)

with col1:
    st.markdown("**Bengaluru → Kochi (BK)**")
    df_bk = df_input[df_input["Direction"] == "BK"].reset_index(drop=True)
    df_bk.index += 1
    st.dataframe(df_bk, use_container_width=True, hide_index=False)

with col2:
    st.markdown("**Kochi → Bengaluru (KB)**")
    df_kb = df_input[df_input["Direction"] == "KB"].reset_index(drop=True)
    df_kb.index += 1
    st.dataframe(df_kb, use_container_width=True, hide_index=False)


# ═══════════════════════════════════════════════════════════════════════════════
# 📊 SUMMARY STATS
# ═══════════════════════════════════════════════════════════════════════════════

st.markdown('<div class="section-header">📊 Schedule Summary</div>', unsafe_allow_html=True)

summary = result.summary
stat_cols = st.columns(5)

with stat_cols[0]:
    st.metric("Total Buses", summary["total_buses"])
with stat_cols[1]:
    st.metric("Valid Schedules", summary["valid_buses"])
with stat_cols[2]:
    st.metric("Invalid Schedules", summary["invalid_buses"])
with stat_cols[3]:
    st.metric("Total Wait", format_duration(summary["total_wait_min"]))
with stat_cols[4]:
    st.metric("Avg Wait/Bus", format_duration(summary["avg_wait_min"]))

# Per-operator stats
if summary.get("operator_stats"):
    op_cols = st.columns(len(summary["operator_stats"]))
    for i, (op, stats) in enumerate(sorted(summary["operator_stats"].items())):
        with op_cols[i]:
            st.markdown(f"**{op.upper()}** ({stats['count']} buses)")
            st.caption(f"Avg wait: {format_duration(stats['avg_wait'])} · Avg trip: {format_duration(stats['avg_trip'])}")


# ═══════════════════════════════════════════════════════════════════════════════
# 📅 PER-BUS TIMETABLE
# ═══════════════════════════════════════════════════════════════════════════════

st.markdown('<div class="section-header">📅 Per-Bus Timetable</div>', unsafe_allow_html=True)

# Build timetable rows — one row per bus with expanded charging stops
timetable_data = []

for sched in sorted(result.bus_schedules, key=lambda s: (s.direction, s.departure_time_min)):
    row = {
        "Bus ID": sched.bus_id,
        "Operator": sched.operator.upper(),
        "Dir": sched.direction,
        "Depart": format_hhmm(sched.departure_time_min),
    }

    # Add charging stops (up to 4 possible)
    for i, stop in enumerate(sched.charging_stops, 1):
        prefix = f"Stop {i}"
        row[f"{prefix} Stn"] = stop.station_id
        row[f"{prefix} Arrive"] = format_hhmm(stop.arrival_time_min)
        row[f"{prefix} Wait"] = format_wait(stop.wait_time_min)
        row[f"{prefix} Charge"] = f"{format_hhmm(stop.charge_start_min)}–{format_hhmm(stop.charge_end_min)}"

    row["Arrival"] = format_hhmm(sched.arrival_time_min)
    row["Total Trip"] = format_duration(sched.total_trip_min)
    row["Total Wait"] = format_wait(sched.total_wait_min)
    row["Valid"] = "✅" if sched.is_valid else "❌"

    timetable_data.append(row)

df_timetable = pd.DataFrame(timetable_data)

# Show BK and KB in separate sections for clarity
st.markdown("**Bengaluru → Kochi (BK)**")
df_tt_bk = df_timetable[df_timetable["Dir"] == "BK"].reset_index(drop=True)
df_tt_bk.index += 1
st.dataframe(df_tt_bk, use_container_width=True, hide_index=False)

st.markdown("**Kochi → Bengaluru (KB)**")
df_tt_kb = df_timetable[df_timetable["Dir"] == "KB"].reset_index(drop=True)
df_tt_kb.index += 1
st.dataframe(df_tt_kb, use_container_width=True, hide_index=False)

# Show validation errors if any
invalid_schedules = [s for s in result.bus_schedules if not s.is_valid]
if invalid_schedules:
    st.markdown("---")
    st.markdown("**⚠️ Validation Issues**")
    for sched in invalid_schedules:
        for err in sched.validation_errors:
            st.markdown(
                f'<div class="validation-error">❌ <strong>{sched.bus_id}</strong>: {err}</div>',
                unsafe_allow_html=True,
            )


# ═══════════════════════════════════════════════════════════════════════════════
# 🏭 PER-STATION VIEW
# ═══════════════════════════════════════════════════════════════════════════════

st.markdown('<div class="section-header">🏭 Per-Station Queue View</div>', unsafe_allow_html=True)

station_tabs = st.tabs([f"Station {sq.station_id}" for sq in result.station_queues])

for tab, sq in zip(station_tabs, result.station_queues):
    with tab:
        if not sq.queue:
            st.info(f"No buses charged at Station {sq.station_id}.")
            continue

        queue_data = []
        for i, entry in enumerate(sq.queue, 1):
            queue_data.append({
                "Order": i,
                "Bus ID": entry["bus_id"],
                "Operator": entry["operator"].upper(),
                "Direction": entry["direction"],
                "Arrived": format_hhmm(entry["arrival_time_min"]),
                "Wait": format_wait(entry["wait_min"]),
                "Charge Start": format_hhmm(entry["charge_start_min"]),
                "Charge End": format_hhmm(entry["charge_end_min"]),
            })

        df_queue = pd.DataFrame(queue_data)
        st.dataframe(df_queue, use_container_width=True, hide_index=True)

        # Station utilization info
        if sq.queue:
            first_charge = min(e["charge_start_min"] for e in sq.queue)
            last_charge = max(e["charge_end_min"] for e in sq.queue)
            total_charge_time = sum(
                e["charge_end_min"] - e["charge_start_min"] for e in sq.queue
            )
            window = last_charge - first_charge if last_charge > first_charge else 1
            utilization = (total_charge_time / window) * 100

            station_def = next(
                (s for s in scenario.stations if s.id == sq.station_id), None
            )
            charger_count = station_def.charger_count if station_def else 1

            info_cols = st.columns(4)
            with info_cols[0]:
                st.caption(f"Buses served: **{len(sq.queue)}**")
            with info_cols[1]:
                st.caption(f"Chargers: **{charger_count}**")
            with info_cols[2]:
                st.caption(f"Active window: **{format_hhmm(first_charge)}–{format_hhmm(last_charge)}**")
            with info_cols[3]:
                st.caption(f"Utilization: **{utilization:.0f}%**")


# ─── Footer ──────────────────────────────────────────────────────────────────

st.markdown("---")
st.caption(
    "Bus Charging Scheduler · Bengaluru–Kochi Express Route · "
    "Weighted greedy scheduling with pluggable rules · "
    f"Engine converged in {result.summary.get('iterations_to_converge', '?')} iteration(s)"
)
