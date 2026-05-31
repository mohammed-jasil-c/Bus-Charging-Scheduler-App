# Architecture — Bus Charging Scheduler

This document describes the architecture, design decisions, and extensibility strategy for the Bus Charging Scheduler.

---

## Table of Contents

1. [Scheduling Approach](#1-scheduling-approach)
2. [Data Structure Design](#2-data-structure-design)
3. [Anticipated Future Changes](#3-anticipated-future-changes)
4. [How to Change a Weight](#4-how-to-change-a-weight)
5. [How to Add a New Rule](#5-how-to-add-a-new-rule)
6. [Assumptions](#6-assumptions)

---

## 1. Scheduling Approach

### Chosen: Greedy Simulation with Pluggable Rules

The scheduler uses a **two-phase greedy simulation**:

1. **Phase 1 — Plan Selection**: For each bus independently, enumerate all valid charging plans (subsets of stations satisfying range constraints), score each using weighted rule functions, and select the lowest-scoring plan.

2. **Phase 2 — Charger Slot Assignment**: After all buses have selected plans, globally assign charger slots at each station using a greedy earliest-available-slot algorithm. Iterate to propagate delays downstream.

### Why Not Alternatives?

| Approach | Why Not |
|----------|---------|
| **Integer Linear Programming (ILP)** | Overkill for this problem size (20 buses, 4 stations). ILP requires a solver dependency (e.g., PuLP, OR-Tools), adds complexity, and is harder to extend with new rules. The problem structure (per-bus plan selection + shared station resources) doesn't map cleanly to a single LP formulation without significant constraint engineering. |
| **Genetic Algorithm / Metaheuristic** | Non-deterministic results make testing and debugging harder. The search space is small enough (each bus has ~5-11 valid plans) that exhaustive evaluation is feasible. GA adds tuning parameters (mutation rate, population size) that are themselves hard to justify for this problem size. |
| **Pure FCFS (First Come First Served)** | FCFS doesn't optimise — it just assigns chargers in arrival order without considering alternative plans. Buses that could avoid contention by choosing a different station set won't do so. FCFS ignores the weights entirely. |
| **Global Optimiser (jointly optimise all buses)** | With 20 buses and ~5+ plans each, the joint space is 5^20 ≈ 10^14 combinations. Even with pruning, this is intractable for real-time use. The two-phase approach is a practical approximation. |

### Why Greedy Works Here

- **Small plan space per bus**: With 4 stations and ≥ 2 required, each bus has at most C(4,2) + C(4,3) + C(4,4) = 6 + 4 + 1 = 11 candidate plans. Many are pruned by range constraints, leaving ~5-8 valid plans per bus.
- **Deterministic**: Same input → same output. Easy to test, debug, and explain.
- **Extensible**: Adding a new rule is adding a function, not restructuring a solver formulation.
- **Fast**: Runs in milliseconds for 20 buses. Scales linearly with bus count for plan selection, and O(n log n) per station for slot assignment.

---

## 2. Data Structure Design

### Scenario File Schema

The scenario JSON file is the **single source of truth** for a scheduling run. Every parameter that affects the schedule is encoded in the file — no magic constants in code.

```json
{
  "scenario_id": "string",
  "name": "string",
  "description": "string",
  "route": {
    "name": "string",
    "waypoints": ["string"],
    "segments": [{"from": "string", "to": "string", "distance_km": number}]
  },
  "physics": {
    "battery_range_km": number,
    "charge_duration_min": number,
    "speed_kmh": number
  },
  "stations": [{"id": "string", "name": "string", "charger_count": number}],
  "weights": {"individual": number, "operator": number, "overall": number},
  "buses": [{
    "id": "string", "operator": "string", "direction": "string",
    "origin": "string", "destination": "string", "departure_time": "HH:MM"
  }]
}
```

### Why Each Field Exists

| Field | Purpose | Enables |
|-------|---------|---------|
| `scenario_id` | Unique identifier for the scenario | Deterministic referencing, logging |
| `route.waypoints` | Ordered list of all points on the route | Direction-aware station ordering, distance calculations |
| `route.segments` | Pairwise distances between consecutive waypoints | Flexible distance changes without recalculating |
| `physics.battery_range_km` | Maximum distance on a single charge | Range constraint validation |
| `physics.charge_duration_min` | Time to charge (fixed) | Charger slot duration calculation |
| `physics.speed_kmh` | Travel speed | Arrival time calculation |
| `stations[].charger_count` | Number of parallel chargers | Multi-charger slot assignment |
| `weights` | Rule scoring multipliers | Tunable priorities without code changes |
| `buses[].direction` | Travel direction (BK or KB) | Station ordering for plan generation |
| `buses[].metadata` | Extensible key-value store | Future fields (priority, driver_shift, etc.) |
| `stations[].metadata` | Extensible key-value store | Future fields (peak_hours, electricity_cost, etc.) |

### Output Models

| Model | Purpose |
|-------|---------|
| `ChargingStop` | One stop at one station: arrival, wait, charge start/end |
| `BusSchedule` | Complete timeline for one bus: all stops, total wait, validity |
| `StationQueue` | Ordered list of buses at one station: who charged when |
| `ScheduleResult` | Everything: all bus schedules, all station queues, summary stats |

---

## 3. Anticipated Future Changes

### 3.1 More Stations Added to the Route

**How to handle**: Add the new station to `route.waypoints`, add a new segment to `route.segments`, and add a station entry to `stations[]`.

```json
"waypoints": ["Bengaluru", "A", "B", "E", "C", "D", "Kochi"],
"segments": [
  {"from": "B", "to": "E", "distance_km": 50},
  {"from": "E", "to": "C", "distance_km": 50}
],
"stations": [
  ...existing...,
  {"id": "E", "name": "Station E", "charger_count": 1}
]
```

**No engine changes needed.** The plan generator already enumerates all station subsets dynamically from the scenario data.

### 3.2 Multiple Chargers at a Single Station

**How to handle**: Change `charger_count` in the station definition.

```json
{"id": "B", "name": "Station B", "charger_count": 2}
```

**No engine changes needed.** The `assign_charger_slots` function already tracks `charger_count` independent free-time slots per station.

### 3.3 Changing Segment Distances

**How to handle**: Edit the `distance_km` value in the relevant segment.

```json
{"from": "A", "to": "B", "distance_km": 150}
```

**No engine changes needed.** All distance calculations use `RouteDefinition.distance_between()` which sums segments dynamically.

### 3.4 New Operators

**How to handle**: Just use the new operator name in `buses[].operator`.

```json
{"id": "bus-BK-11", "operator": "newoperator", "direction": "BK", ...}
```

**No schema change needed.** Operator names are strings — the engine treats them generically. The operator fairness rule dynamically counts operators from the bus list.

### 3.5 Priority Buses (VIP / Emergency)

**How to handle**: Add `"priority": true` to a bus entry's metadata.

```json
{"id": "bus-BK-01", ..., "priority": true}
```

Then add a rule in `rules.py`:

```python
def rule_priority_penalty(bus, stops, scenario):
    if bus.metadata.get("priority"):
        return sum(s.wait_time_min for s in stops) * 3.0  # Triple penalty for VIP waits
    return 0.0

SOFT_RULES.append(("priority", rule_priority_penalty))
```

**Engine change: none.** The metadata dict on `BusDefinition` is already extensible.

### 3.6 Time-of-Day Electricity Pricing

**How to handle**: Add `"peak_hours"` to station metadata.

```json
{"id": "B", "name": "Station B", "charger_count": 1, "peak_hours": ["18:00-21:00"]}
```

Then add a rule:

```python
def rule_electricity_cost(bus, stops, scenario):
    penalty = 0.0
    for stop in stops:
        station = next(s for s in scenario.stations if s.id == stop.station_id)
        if is_peak_hour(stop.charge_start_min, station.metadata.get("peak_hours", [])):
            penalty += 10.0  # Penalty for charging during peak
    return penalty
```

### 3.7 Driver Shift Constraints (Max Trip Duration)

**How to handle**: Add `"driver_shift_end"` to bus metadata.

```json
{"id": "bus-BK-01", ..., "driver_shift_end": "23:00"}
```

Then add a hard validation check or soft rule:

```python
def rule_driver_shift(bus, stops, scenario):
    shift_end = bus.metadata.get("driver_shift_end")
    if not shift_end:
        return 0.0
    shift_end_min = parse_hhmm(shift_end)
    last_stop_end = stops[-1].charge_end_min if stops else 0
    overshoot = max(0, last_stop_end - shift_end_min)
    return overshoot * 5.0  # Heavy penalty per minute of overtime
```

### 3.8 Multiple Routes Sharing the Same Charging Station

**How to handle**: Extend the scenario to include multiple route definitions. Stations remain shared — the `stations[]` array is already independent of routes.

The engine would need to process buses from different routes, but the core scheduling logic (plan generation, scoring, slot assignment) works per-station regardless of which route a bus is on.

### 3.9 Different Bus Battery Sizes per Operator

**How to handle**: Add `"battery_range_km"` to bus metadata.

```json
{"id": "bus-BK-01", ..., "battery_range_km": 300}
```

The plan generator would check `bus.metadata.get("battery_range_km", physics.battery_range_km)` instead of using the global value. This requires a small engine change in `generate_valid_plans`.

### 3.10 Minimum Dwell Time at a Station (Driver Rest)

**How to handle**: Add `"min_dwell_min"` to station metadata.

```json
{"id": "B", ..., "min_dwell_min": 10}
```

The charger slot assignment would enforce that a bus stays at least `min_dwell_min` minutes, even if charging finishes sooner. A small change in `assign_charger_slots`.

### 3.11 Reservation / Pre-booking of Charger Slots

**How to handle**: Add `"reservations"` to station metadata.

```json
{"id": "B", ..., "reservations": [{"bus_id": "bus-BK-01", "time": "20:30"}]}
```

The slot assignment would need to pre-block charger slots for reserved buses, then assign remaining slots to others. This requires a moderate engine change but no schema change.

### 3.12 Partial Charging (Charge to X%, Not Always 100%)

**How to handle**: Add `"charge_level"` to bus metadata or make `charge_duration_min` variable per stop.

The plan generator would need to calculate remaining range based on partial charge levels. This requires engine changes but the data model (metadata dict) already supports it.

### 3.13 Dynamic Speed Variation per Segment

**How to handle**: Add `"speed_kmh"` to each segment.

```json
{"from": "A", "to": "B", "distance_km": 120, "speed_kmh": 80}
```

The engine would use per-segment speed instead of the global `physics.speed_kmh`. Requires a small change in `_distance_in_direction` and `_build_tentative_stops`.

---

## 4. How to Change a Weight

### Step 1: Open the Scenario File

```bash
# Example: edit Scenario 4
nano scenarios/scenario_4_operator_heavy.json
```

### Step 2: Edit the Weights Block

```json
"weights": {
    "individual": 1.0,
    "operator": 3.0,    ← Changed from 2.0 to 3.0
    "overall": 0.5      ← Changed from 1.0 to 0.5
}
```

### Step 3: Reload the App

Refresh the Streamlit app in your browser, or restart it:

```bash
streamlit run app.py
```

The scheduler will re-run with the new weights. That's it — no code changes needed.

### What the Weights Do

| Weight | Higher Value Means |
|--------|-------------------|
| `individual` | Prioritise minimising each bus's personal wait time |
| `operator` | Prioritise fairness across operators (spread wait evenly) |
| `overall` | Prioritise minimising total trip duration across the network |

---

## 5. How to Add a New Rule

### Step 1: Define the Rule Function

In `scheduler/rules.py`:

```python
def rule_station_spread(
    bus: BusDefinition,
    stops: List[ChargingStop],
    scenario: ScenarioDefinition,
) -> float:
    """
    Penalises plans that bunch all charges at adjacent stations.
    Encourages spreading charges across the route.
    """
    if len(stops) < 2:
        return 0.0
    
    # Penalty = inverse of average gap between charging stations
    station_ids = [s.station_id for s in stops]
    gaps = []
    for i in range(len(station_ids) - 1):
        dist = _distance_between_stations(station_ids[i], station_ids[i+1], scenario)
        gaps.append(dist)
    
    avg_gap = sum(gaps) / len(gaps) if gaps else 1
    # Lower gap = higher penalty (we want spread out stations)
    return max(0, 200 - avg_gap)  # Penalty decreases as gap increases
```

### Step 2: Register It

At the bottom of `rules.py`:

```python
SOFT_RULES.append(("station_spread", rule_station_spread))
```

### Step 3: Make It Tunable (Optional)

In the scenario JSON:

```json
"weights": {
    "individual": 1.0,
    "operator": 1.0,
    "overall": 1.0,
    "station_spread": 1.5
}
```

**No engine changes required.** The engine's `score_plan` function automatically picks up new entries from `SOFT_RULES` and looks up their weight from the scenario's `weights` dict (defaulting to 1.0 if not specified).

---

## 6. Assumptions

These assumptions were made where the specification was silent or ambiguous.

### Physical Assumptions

| # | Assumption | Rationale |
|---|-----------|-----------|
| 1 | Speed is constant at 60 km/h for all segments, all times of day | The spec provides a single `speed_kmh` value. Real-world speed variation is a future extension. |
| 2 | Buses depart with a full battery (240 km range) | Not explicitly stated, but logically required — buses start at a terminal where they charge before departing. |
| 3 | Charging always takes exactly 25 minutes (full charge) | The spec says `charge_duration_min: 25`. Partial charging is a future extension. |
| 4 | Battery consumption is purely distance-based | No factors for terrain, load, weather, or AC usage. Simplifies to range = battery_range_km. |

### Station Assumptions

| # | Assumption | Rationale |
|---|-----------|-----------|
| 5 | Bengaluru and Kochi are NOT schedulable charging stations | The spec states they have "slow chargers" only, excluded from the en-route scheduling. |
| 6 | All 4 intermediate stations (A, B, C, D) have exactly 1 charger each | As specified in the scenario files. Easily changed per-scenario. |
| 7 | A charger is occupied for the full 25-minute duration | No partial charging or early departure. |

### Scheduling Assumptions

| # | Assumption | Rationale |
|---|-----------|-----------|
| 8 | When two buses arrive at a station at exactly the same time, ties are broken by bus_id alphabetically | Ensures deterministic, reproducible results. |
| 9 | A bus can charge at 2, 3, or 4 stations | The range constraint (540 km ÷ 240 km = 2.25) requires at least 2 charges. More charges are allowed if they reduce overall penalty. |
| 10 | Charging starts only after queuing completes | If a charger is occupied, the arriving bus must wait in queue. |
| 11 | Buses cannot skip a station they've already passed | Charging must happen in route order for the bus's direction. |
| 12 | Each bus independently selects its best plan | Plans are scored per-bus in Phase 1, then conflicts are resolved globally in Phase 2. |
| 13 | The scheduler does not re-optimise plans after discovering conflicts | Phase 1 is a one-shot selection. Only Phase 2 (slot assignment) is iterative. |

### UI Assumptions

| # | Assumption | Rationale |
|---|-----------|-----------|
| 14 | Times are displayed as HH:MM (24-hour format) | Consistent with Indian time conventions and the spec's departure time format. |
| 15 | Wait time of 0 is displayed as "—" for cleaner tables | Makes it easy to spot which buses actually had to wait. |
| 16 | Buses are sorted by direction (BK first, then KB) then by departure time | Natural reading order for a bi-directional route. |

---

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────┐
│                     Streamlit UI                        │
│  ┌─────────────┐  ┌──────────────┐  ┌───────────────┐  │
│  │  Scenario    │  │  Per-Bus     │  │  Per-Station   │  │
│  │  Selector    │  │  Timetable   │  │  Queue View    │  │
│  └──────┬──────┘  └──────┬───────┘  └───────┬───────┘  │
│         │                │                   │          │
└─────────┼────────────────┼───────────────────┼──────────┘
          │                │                   │
          ▼                │                   │
┌─────────────────┐        │                   │
│  loader.py      │        │                   │
│  load_scenario()│        │                   │
└────────┬────────┘        │                   │
         │                 │                   │
         ▼                 ▼                   ▼
┌──────────────────────────────────────────────────────────┐
│                    engine.py                             │
│                                                          │
│  ┌──────────────┐  ┌──────────────┐  ┌───────────────┐  │
│  │ Phase 1:     │  │ Phase 2:     │  │ Phase 3:      │  │
│  │ Plan         │──│ Charger Slot │──│ Validation    │  │
│  │ Selection    │  │ Assignment   │  │               │  │
│  └──────┬───────┘  └──────────────┘  └───────────────┘  │
│         │                                                │
│         ▼                                                │
│  ┌──────────────┐                                        │
│  │ rules.py     │  ← Pluggable rule functions            │
│  │ SOFT_RULES   │                                        │
│  └──────────────┘                                        │
│                                                          │
└──────────────────────────────────────────────────────────┘
         │
         ▼
┌──────────────────┐
│   models.py      │
│   Dataclasses    │
│   Time utils     │
└──────────────────┘
         │
         ▼
┌──────────────────┐
│   scenarios/*.json│
│   (Data files)   │
└──────────────────┘
```

---

*Last updated: May 2026*
