"""
Data models for the Bus Charging Scheduler.

All input (scenario definition) and output (schedule results) data structures
are defined here as Python dataclasses. Times are stored internally as float
minutes from midnight (e.g., 19:00 = 1140.0).
"""

from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any


# ─── Time Utilities ───────────────────────────────────────────────────────────

def parse_hhmm(s: str) -> float:
    """Convert 'HH:MM' string to minutes from midnight."""
    parts = s.split(":")
    return int(parts[0]) * 60 + int(parts[1])


def format_hhmm(minutes: float) -> str:
    """Convert minutes from midnight to 'HH:MM' string."""
    total = int(round(minutes))
    h = total // 60
    m = total % 60
    return f"{h:02d}:{m:02d}"


# ─── Input Models ─────────────────────────────────────────────────────────────

@dataclass
class Segment:
    """A single segment of the route between two consecutive waypoints."""
    from_waypoint: str
    to_waypoint: str
    distance_km: float


@dataclass
class RouteDefinition:
    """
    The full route with ordered waypoints and segments.
    
    Waypoints are in order from origin to destination (e.g., Bengaluru→A→B→C→D→Kochi).
    Segments connect consecutive waypoints.
    """
    name: str
    waypoints: List[str]
    segments: List[Segment]

    def distance_between(self, a: str, b: str) -> float:
        """
        Returns cumulative distance from waypoint a to waypoint b (in route order).
        
        a must appear before b in the waypoints list. If a == b, returns 0.
        Raises ValueError if waypoints are not found or in wrong order.
        """
        if a == b:
            return 0.0

        try:
            idx_a = self.waypoints.index(a)
            idx_b = self.waypoints.index(b)
        except ValueError as e:
            raise ValueError(f"Waypoint not found in route: {e}")

        if idx_a > idx_b:
            raise ValueError(
                f"Waypoint '{a}' (index {idx_a}) appears after '{b}' (index {idx_b}) "
                f"in route order. Use the correct direction."
            )

        total = 0.0
        for seg in self.segments:
            seg_from = self.waypoints.index(seg.from_waypoint)
            seg_to = self.waypoints.index(seg.to_waypoint)
            if seg_from >= idx_a and seg_to <= idx_b:
                total += seg.distance_km

        return total

    def stations_between(self, a: str, b: str, all_station_ids: List[str]) -> List[str]:
        """
        Returns schedulable stations between waypoints a and b, in route order.
        
        Excludes a and b themselves. Only includes waypoints that are in all_station_ids.
        For KB direction, pass with a and b swapped relative to the route, and the
        caller should reverse the result.
        """
        try:
            idx_a = self.waypoints.index(a)
            idx_b = self.waypoints.index(b)
        except ValueError as e:
            raise ValueError(f"Waypoint not found in route: {e}")

        if idx_a < idx_b:
            # Forward direction (BK)
            between = self.waypoints[idx_a + 1: idx_b]
        else:
            # Reverse direction (KB)
            between = self.waypoints[idx_b + 1: idx_a]
            between = list(reversed(between))

        return [w for w in between if w in all_station_ids]


@dataclass
class StationDefinition:
    """A charging station with a unique ID, name, and number of chargers."""
    id: str
    name: str
    charger_count: int
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class BusDefinition:
    """
    A bus scheduled to travel on the route.
    
    direction is "BK" (Bengaluru→Kochi) or "KB" (Kochi→Bengaluru).
    departure_time is in "HH:MM" format.
    """
    id: str
    operator: str
    direction: str  # "BK" or "KB"
    origin: str
    destination: str
    departure_time: str  # "HH:MM"
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Physics:
    """Physical constants governing the simulation."""
    battery_range_km: float
    charge_duration_min: int
    speed_kmh: float


@dataclass
class Weights:
    """Weights for the scoring rules. Higher weight = more influence."""
    individual: float
    operator: float
    overall: float


@dataclass
class ScenarioDefinition:
    """
    Complete scenario definition — the single source of truth for a scheduling run.
    
    Contains all route, physics, station, weight, and bus data needed to produce
    a schedule.
    """
    scenario_id: str
    name: str
    description: str
    route: RouteDefinition
    physics: Physics
    stations: List[StationDefinition]
    weights: Weights
    buses: List[BusDefinition]


# ─── Output Models ────────────────────────────────────────────────────────────

@dataclass
class ChargingStop:
    """A single charging stop for a bus at a specific station."""
    station_id: str
    arrival_time_min: float       # minutes from midnight
    wait_time_min: float          # time queued before charger is free
    charge_start_min: float       # when charging actually begins
    charge_end_min: float         # when charging completes


@dataclass
class BusSchedule:
    """Complete schedule for a single bus, including all charging stops."""
    bus_id: str
    operator: str
    direction: str
    departure_time_min: float
    charging_stops: List[ChargingStop]
    arrival_time_min: float       # final arrival at destination
    total_wait_min: float         # total queuing time across all stops
    total_trip_min: float         # total trip duration (departure to arrival)
    is_valid: bool
    validation_errors: List[str] = field(default_factory=list)


@dataclass
class StationQueue:
    """
    Ordered queue of buses that charge at a specific station.
    
    Each entry in the queue is a dict with:
    {bus_id, operator, direction, charge_start_min, charge_end_min, wait_min}
    """
    station_id: str
    queue: List[Dict[str, Any]]


@dataclass
class ScheduleResult:
    """
    Complete result of a scheduling run.
    
    Contains all bus schedules, station queues, overall validity, and summary stats.
    """
    scenario: ScenarioDefinition
    bus_schedules: List[BusSchedule]
    station_queues: List[StationQueue]
    is_valid: bool
    summary: Dict[str, Any]
