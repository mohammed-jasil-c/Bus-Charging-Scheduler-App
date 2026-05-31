"""
Pluggable rule functions for the Bus Charging Scheduler.

Each rule is a pure function with signature:
    (bus: BusDefinition, stops: List[ChargingStop], scenario: ScenarioDefinition) -> float

Rules return a PENALTY score (higher = worse). The engine multiplies each score
by its corresponding weight from the scenario's weights block, then sums them.

To add a new rule:
  1. Define a function with the signature above
  2. Add it to the SOFT_RULES registry at the bottom of this file
  3. Add a matching key to the scenario JSON's 'weights' block if you want it tunable

That's it — no engine changes required.
"""

from typing import List, Callable, Tuple

from scheduler.models import (
    BusDefinition,
    ChargingStop,
    ScenarioDefinition,
    Physics,
    parse_hhmm,
)


# ─── Type alias for rule functions ────────────────────────────────────────────

RuleFn = Callable[[BusDefinition, List[ChargingStop], ScenarioDefinition], float]


# ─── Helper Functions ─────────────────────────────────────────────────────────

def compute_min_trip_time(bus: BusDefinition, scenario: ScenarioDefinition) -> float:
    """
    Compute the minimum possible trip time for a bus (driving time + mandatory charging).
    
    Minimum trip = (total_distance / speed) * 60 + (num_charges * charge_duration)
    A bus on the 540km route needs at least 2 charges.
    """
    route = scenario.route
    physics = scenario.physics

    # Get the ordered waypoints for this bus's direction
    if bus.direction == "BK":
        origin, destination = bus.origin, bus.destination
    else:
        origin, destination = bus.origin, bus.destination

    # Total distance
    wp = route.waypoints
    idx_o = wp.index(origin)
    idx_d = wp.index(destination)

    if idx_o < idx_d:
        # Forward
        total_dist = route.distance_between(origin, destination)
    else:
        # Reverse — sum segments in reverse
        total_dist = route.distance_between(destination, origin)

    # Driving time in minutes
    driving_min = (total_dist / physics.speed_kmh) * 60

    # Minimum number of charges: ceil(total_dist / battery_range) - 1, but at least 2
    import math
    min_charges = max(2, math.ceil(total_dist / physics.battery_range_km) - 1)

    # But we need to check: the spec says the bus must charge at least 2 times
    # for a 540km trip with 240km range. 540/240 = 2.25, so 2 charges minimum.
    charging_time = min_charges * physics.charge_duration_min

    return driving_min + charging_time


# ─── Rule Functions ───────────────────────────────────────────────────────────

def rule_individual_wait(
    bus: BusDefinition,
    stops: List[ChargingStop],
    scenario: ScenarioDefinition,
) -> float:
    """
    Penalises long total wait times for a single bus.
    
    Returns the sum of wait_time_min across all charging stops.
    Lower is better for the individual passenger.
    """
    return sum(s.wait_time_min for s in stops)


def rule_operator_fairness(
    bus: BusDefinition,
    stops: List[ChargingStop],
    scenario: ScenarioDefinition,
) -> float:
    """
    Penalises plans where this bus's operator would face disproportionately
    high wait times relative to the average across all operators.
    
    This rule encourages the scheduler to spread wait time more evenly
    across operators rather than letting one operator absorb all delays.
    
    The penalty is the absolute deviation of this bus's wait from the
    per-bus average wait, scaled by operator fleet size. Buses from larger
    operators get a larger penalty for deviating, encouraging fairness.
    """
    this_operator = bus.operator
    this_wait = sum(s.wait_time_min for s in stops)

    # Count buses per operator
    operator_counts = {}
    for b in scenario.buses:
        operator_counts[b.operator] = operator_counts.get(b.operator, 0) + 1

    total_buses = len(scenario.buses)
    if total_buses <= 1:
        return 0.0

    # Fleet share: fraction of buses belonging to this operator
    fleet_share = operator_counts.get(this_operator, 1) / total_buses

    # Penalty: this bus's wait * fleet share
    # This means operators with more buses get more penalised for high waits
    # (encouraging the scheduler to keep their per-bus waits low)
    return this_wait * fleet_share


def rule_overall_network(
    bus: BusDefinition,
    stops: List[ChargingStop],
    scenario: ScenarioDefinition,
) -> float:
    """
    Penalises plans that push total trip duration above the minimum possible.
    
    The penalty is the excess trip time (actual - minimum), which incentivises
    the scheduler to minimise overall network congestion and delays.
    """
    min_trip = compute_min_trip_time(bus, scenario)

    # Compute actual trip time from departure to last charge end + remaining drive
    departure_min = parse_hhmm(bus.departure_time)

    if not stops:
        return 0.0

    # Trip time = last charge end - departure + drive from last station to destination
    route = scenario.route
    physics = scenario.physics

    last_stop = stops[-1]
    last_station = last_stop.station_id

    # Distance from last station to destination
    if bus.direction == "BK":
        remaining_dist = route.distance_between(last_station, bus.destination)
    else:
        remaining_dist = route.distance_between(bus.destination, last_station)

    remaining_drive = (remaining_dist / physics.speed_kmh) * 60
    actual_trip = (last_stop.charge_end_min + remaining_drive) - departure_min

    return max(0.0, actual_trip - min_trip)


# ─── Rule Registry ────────────────────────────────────────────────────────────
# This is the ONLY place you touch to add/remove/reweight rules.
# Each entry is (rule_name, rule_function).
# The rule_name must match a key in the scenario's weights dict.

SOFT_RULES: List[Tuple[str, RuleFn]] = [
    ("individual", rule_individual_wait),
    ("operator",   rule_operator_fairness),
    ("overall",    rule_overall_network),
]


def score_plan(
    bus: BusDefinition,
    stops: List[ChargingStop],
    scenario: ScenarioDefinition,
) -> float:
    """
    Score a candidate charging plan using all registered rules.
    
    Returns total weighted penalty (lower is better).
    """
    weights = scenario.weights
    weight_map = {
        "individual": weights.individual,
        "operator":   weights.operator,
        "overall":    weights.overall,
    }

    total = 0.0
    for rule_name, rule_fn in SOFT_RULES:
        w = weight_map.get(rule_name, 1.0)
        total += w * rule_fn(bus, stops, scenario)

    return total
