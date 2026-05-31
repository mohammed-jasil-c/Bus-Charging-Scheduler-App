"""
Scenario file loader and validator.

Loads JSON scenario files into ScenarioDefinition dataclasses with full validation.
"""

import json
from pathlib import Path
from typing import List

from scheduler.models import (
    Segment,
    RouteDefinition,
    StationDefinition,
    BusDefinition,
    Physics,
    Weights,
    ScenarioDefinition,
)


def load_scenario(path: str | Path) -> ScenarioDefinition:
    """
    Load and validate a scenario from a JSON file.
    
    Args:
        path: Path to the scenario JSON file.
    
    Returns:
        A fully validated ScenarioDefinition.
    
    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the JSON structure is invalid or fails validation.
        json.JSONDecodeError: If the file is not valid JSON.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Scenario file not found: {path}")

    with open(path, encoding="utf-8") as f:
        raw = json.load(f)

    # ─── Parse route ──────────────────────────────────────────────────────
    route_data = raw.get("route")
    if not route_data:
        raise ValueError("Missing 'route' in scenario file.")

    segments = []
    for seg in route_data.get("segments", []):
        segments.append(Segment(
            from_waypoint=seg["from"],
            to_waypoint=seg["to"],
            distance_km=float(seg["distance_km"]),
        ))

    route = RouteDefinition(
        name=route_data.get("name", "Unnamed Route"),
        waypoints=route_data.get("waypoints", []),
        segments=segments,
    )

    # Validate route connectivity
    if len(route.waypoints) < 2:
        raise ValueError("Route must have at least 2 waypoints.")
    for i, seg in enumerate(route.segments):
        if seg.from_waypoint not in route.waypoints:
            raise ValueError(f"Segment {i} 'from' waypoint '{seg.from_waypoint}' not in waypoints.")
        if seg.to_waypoint not in route.waypoints:
            raise ValueError(f"Segment {i} 'to' waypoint '{seg.to_waypoint}' not in waypoints.")

    # ─── Parse physics ────────────────────────────────────────────────────
    physics_data = raw.get("physics")
    if not physics_data:
        raise ValueError("Missing 'physics' in scenario file.")

    physics = Physics(
        battery_range_km=float(physics_data["battery_range_km"]),
        charge_duration_min=int(physics_data["charge_duration_min"]),
        speed_kmh=float(physics_data["speed_kmh"]),
    )

    # ─── Parse stations ───────────────────────────────────────────────────
    stations_data = raw.get("stations", [])
    if not stations_data:
        raise ValueError("Missing or empty 'stations' in scenario file.")

    stations = []
    for st in stations_data:
        if st["id"] not in route.waypoints:
            raise ValueError(f"Station '{st['id']}' is not a waypoint on the route.")
        if int(st.get("charger_count", 0)) < 1:
            raise ValueError(f"Station '{st['id']}' must have at least 1 charger.")

        # Collect any extra keys as metadata
        known_keys = {"id", "name", "charger_count"}
        metadata = {k: v for k, v in st.items() if k not in known_keys}

        stations.append(StationDefinition(
            id=st["id"],
            name=st.get("name", st["id"]),
            charger_count=int(st["charger_count"]),
            metadata=metadata,
        ))

    # ─── Parse weights ────────────────────────────────────────────────────
    weights_data = raw.get("weights", {})
    weights = Weights(
        individual=float(weights_data.get("individual", 1.0)),
        operator=float(weights_data.get("operator", 1.0)),
        overall=float(weights_data.get("overall", 1.0)),
    )

    # ─── Parse buses ──────────────────────────────────────────────────────
    buses_data = raw.get("buses", [])
    if not buses_data:
        raise ValueError("Missing or empty 'buses' in scenario file.")

    buses = []
    for b in buses_data:
        if b["origin"] not in route.waypoints:
            raise ValueError(f"Bus '{b['id']}' origin '{b['origin']}' not a valid waypoint.")
        if b["destination"] not in route.waypoints:
            raise ValueError(f"Bus '{b['id']}' destination '{b['destination']}' not a valid waypoint.")

        # Collect any extra keys as metadata
        known_keys = {"id", "operator", "direction", "origin", "destination", "departure_time"}
        metadata = {k: v for k, v in b.items() if k not in known_keys}

        buses.append(BusDefinition(
            id=b["id"],
            operator=b["operator"],
            direction=b["direction"],
            origin=b["origin"],
            destination=b["destination"],
            departure_time=b["departure_time"],
            metadata=metadata,
        ))

    # ─── Build scenario ───────────────────────────────────────────────────
    scenario = ScenarioDefinition(
        scenario_id=raw.get("scenario_id", "unknown"),
        name=raw.get("name", "Unnamed Scenario"),
        description=raw.get("description", ""),
        route=route,
        physics=physics,
        stations=stations,
        weights=weights,
        buses=buses,
    )

    return scenario


def list_scenarios(scenarios_dir: str = "scenarios") -> List[dict]:
    """
    Scan the scenarios directory and return metadata for each scenario file.
    
    Returns:
        List of dicts [{id, name, description, path}] sorted by scenario_id.
    """
    scenarios_path = Path(scenarios_dir)
    if not scenarios_path.exists():
        return []

    results = []
    for f in sorted(scenarios_path.glob("*.json")):
        try:
            with open(f, encoding="utf-8") as fh:
                raw = json.load(fh)
            results.append({
                "id": raw.get("scenario_id", f.stem),
                "name": raw.get("name", f.stem),
                "description": raw.get("description", ""),
                "path": str(f),
            })
        except (json.JSONDecodeError, KeyError):
            # Skip invalid files
            continue

    results.sort(key=lambda x: x["id"])
    return results
