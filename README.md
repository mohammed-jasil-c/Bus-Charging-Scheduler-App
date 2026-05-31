# Bus Charging Scheduler

A weighted scheduling engine for electric bus fleet charging on the **Bengaluru–Kochi Express** route. Built with Python and Streamlit.

The scheduler reads scenario files (JSON), runs a greedy simulation with pluggable scoring rules, and displays per-bus timetables and per-station charging queues.

## Live Demo

Deployed on Streamlit Community Cloud: [Bus Charging Scheduler App](https://bus-charging-scheduler-app.streamlit.app/)

## Run Locally

```bash
# Clone the repository
git clone https://github.com/mohammed-jasil-c/Bus-Charging-Scheduler-App.git
cd Bus-Charging-Scheduler-App

# Install dependencies
pip install -r requirements.txt

# Run the app
streamlit run app.py
```

The app will open at `http://localhost:8501`.

## Project Structure

```
bus-charging-scheduler/
├── app.py                        # Streamlit entry point
├── scheduler/
│   ├── __init__.py               # Package exports
│   ├── engine.py                 # Core scheduling engine
│   ├── rules.py                  # Pluggable soft/hard rules
│   ├── models.py                 # Dataclasses for all data structures
│   └── loader.py                 # Scenario file loader + validator
├── scenarios/
│   ├── scenario_1_even_spacing.json
│   ├── scenario_2_bunched_start.json
│   ├── scenario_3_asymmetric_load.json
│   ├── scenario_4_operator_heavy.json
│   └── scenario_5_worst_case.json
├── requirements.txt
├── README.md
└── ARCHITECTURE.md
```

## How to Change a Weight

Open the relevant scenario file in `scenarios/`. Edit the `weights` block:

```json
"weights": {
    "individual": 1.0,
    "operator": 2.0,
    "overall": 1.0
}
```

Reload the app. Done. No code changes required.

## How to Add a New Scenario

1. Create a new JSON file in `scenarios/` following the schema documented in [ARCHITECTURE.md](ARCHITECTURE.md)
2. It will automatically appear in the dropdown when the app is reloaded

## How to Add a New Rule

1. Define a new function in `scheduler/rules.py` with the standard signature:

```python
def rule_my_new_rule(bus, stops, scenario) -> float:
    """Penalises plans where [describe what this penalises]."""
    # Your scoring logic here
    return penalty_score
```

2. Add it to the `SOFT_RULES` registry at the bottom of `rules.py`:

```python
SOFT_RULES.append(("my_new_rule", rule_my_new_rule))
```

3. Add a matching key to the scenario JSON's `weights` block if you want it tunable:

```json
"weights": {
    "individual": 1.0,
    "operator": 1.0,
    "overall": 1.0,
    "my_new_rule": 1.5
}
```

That's it. No engine changes required.

## The 5 Scenarios

| Scenario | Description | Key Feature |
|----------|-------------|-------------|
| **Even Spacing** | 20 buses, 15-min intervals | Baseline case |
| **Bunched Start** | 8-min cluster for first 7 buses | Tests queue buildup |
| **Asymmetric Load** | 10 BK buses, only 4 KB | Directional imbalance |
| **Operator Heavy** | KPN dominates BK (8/10), operator weight=2.0 | Fairness testing |
| **Worst Case** | All 20 buses in 72 min (8-min spacing) | Maximum contention |

## Route Details

**Bengaluru → A → B → C → D → Kochi** (540 km total)

| Segment | Distance |
|---------|----------|
| Bengaluru → A | 100 km |
| A → B | 120 km |
| B → C | 100 km |
| C → D | 120 km |
| D → Kochi | 100 km |

- Battery range: 240 km
- Charging time: 25 minutes
- Speed: 60 km/h
- Each station has 1 charger

## Assumptions

| Area | Assumption |
|------|-----------|
| Speed | Constant 60 km/h throughout the route |
| Tie-breaking | When two buses arrive at the same time, break ties by bus_id alphabetically |
| Charging frequency | A bus can charge at 2, 3, or 4 stations (scheduler optimises) |
| Endpoints | Bengaluru and Kochi are not schedulable charging stations (slow chargers only) |
| Invalid plans | If no valid charging plan exists, the bus is marked invalid and surfaced in the UI |
| Queue behavior | Charging starts after queuing — charger is occupied while another bus charges |
| Charging duration | Fixed 25 minutes regardless of current battery level (full charge assumed) |
| Battery at start | All buses depart with a full battery (240 km range) |

## Technology

- **Python 3.10+**
- **Streamlit** — Web UI framework
- **Pandas** — Data tables and display
- No external solver dependencies (pure Python scheduling algorithm)

## License

MIT
