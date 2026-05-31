"""
Core scheduling engine for the Bus Charging Scheduler.

Design Principle:
    The engine is a simulation that generates candidate charging plans for each bus,
    scores them using pluggable rule functions from rules.py, and then assigns charger
    slots at each station. It does NOT hard-code any priority logic — all scoring
    decisions are delegated to the rules module.

Algorithm:
    Phase 1 — Plan Selection (per-bus):
        1. Determine schedulable stations for this bus's direction
        2. Generate all valid charging plans (subsets of stations that respect
           the 240km range constraint at every hop)
        3. Score each plan using weighted rule functions (assuming no waits)
        4. Select the plan with lowest weighted score

    Phase 2 — Charger Slot Assignment (global):
        5. For each station, collect all buses wanting to charge there
        6. Sort by (arrival_time, bus_id), assign charger slots greedily
        7. Compute wait times and update downstream arrival times
        8. Iterate until convergence (max 10 iterations)

    Phase 3 — Validation:
        9. Validate every bus schedule (range constraints, route order)
        10. Mark invalid buses and collect errors
"""

import itertools
from copy import deepcopy
from typing import List, Dict, Any, Optional, Tuple

from scheduler.models import (
    BusDefinition,
    Physics,
    RouteDefinition,
    StationDefinition,
    ScenarioDefinition,
    ChargingStop,
    BusSchedule,
    StationQueue,
    ScheduleResult,
    parse_hhmm,
)
from scheduler.rules import score_plan


# ─── Plan Generation ──────────────────────────────────────────────────────────

def _get_ordered_stations(
    bus: BusDefinition,
    route: RouteDefinition,
    station_ids: List[str],
) -> List[str]:
    """
    Get the schedulable stations in route order for this bus's direction.
    
    For BK direction: stations between origin and destination in forward order.
    For KB direction: stations between origin and destination in reverse order.
    """
    return route.stations_between(bus.origin, bus.destination, station_ids)


def _get_waypoints_in_order(
    bus: BusDefinition,
    route: RouteDefinition,
) -> List[str]:
    """
    Get all waypoints in travel order for this bus's direction.
    """
    wp = route.waypoints
    idx_o = wp.index(bus.origin)
    idx_d = wp.index(bus.destination)

    if idx_o < idx_d:
        return wp[idx_o:idx_d + 1]
    else:
        return list(reversed(wp[idx_d:idx_o + 1]))


def _distance_in_direction(
    a: str,
    b: str,
    route: RouteDefinition,
    bus: BusDefinition,
) -> float:
    """
    Compute distance from waypoint a to waypoint b in the bus's travel direction.
    """
    wp = route.waypoints
    idx_a = wp.index(a)
    idx_b = wp.index(b)

    if idx_a <= idx_b:
        return route.distance_between(a, b)
    else:
        return route.distance_between(b, a)


def generate_valid_plans(
    bus: BusDefinition,
    route: RouteDefinition,
    station_ids: List[str],
    physics: Physics,
) -> List[List[str]]:
    """
    Generate all valid ordered subsets of stations for this bus's direction
    that satisfy the range constraint at every hop.
    
    A valid plan has >= 2 stations where:
      - Distance from origin to first station <= battery_range_km
      - Distance between any two consecutive charging stations <= battery_range_km
      - Distance from last charging station to destination <= battery_range_km
    
    Returns:
        List of valid plans, each being an ordered list of station IDs.
    """
    ordered_stations = _get_ordered_stations(bus, route, station_ids)

    if len(ordered_stations) < 2:
        return []  # Cannot make a valid plan with fewer than 2 stations

    # Get waypoints in travel order for distance calculation
    travel_waypoints = _get_waypoints_in_order(bus, route)
    origin = travel_waypoints[0]
    destination = travel_waypoints[-1]

    valid_plans = []

    # Generate all subsets of size >= 2
    for size in range(2, len(ordered_stations) + 1):
        for combo in itertools.combinations(ordered_stations, size):
            plan = list(combo)

            # Check range constraint at every hop
            is_valid = True

            # Hop 1: origin → first station
            dist = _distance_in_direction(origin, plan[0], route, bus)
            if dist > physics.battery_range_km:
                is_valid = False

            # Intermediate hops: station[i] → station[i+1]
            if is_valid:
                for i in range(len(plan) - 1):
                    dist = _distance_in_direction(plan[i], plan[i + 1], route, bus)
                    if dist > physics.battery_range_km:
                        is_valid = False
                        break

            # Last hop: last station → destination
            if is_valid:
                dist = _distance_in_direction(plan[-1], destination, route, bus)
                if dist > physics.battery_range_km:
                    is_valid = False

            if is_valid:
                valid_plans.append(plan)

    return valid_plans


# ─── Tentative Schedule Building ──────────────────────────────────────────────

def _build_tentative_stops(
    bus: BusDefinition,
    plan: List[str],
    route: RouteDefinition,
    physics: Physics,
) -> List[ChargingStop]:
    """
    Build tentative ChargingStop objects for a plan, assuming no queue waits.
    
    Computes arrival times based on distance and speed, with charging duration
    at each stop.
    """
    departure_min = parse_hhmm(bus.departure_time)
    travel_waypoints = _get_waypoints_in_order(bus, route)
    origin = travel_waypoints[0]

    stops = []
    current_time = departure_min
    current_location = origin

    for station_id in plan:
        # Drive to this station
        dist = _distance_in_direction(current_location, station_id, route, bus)
        drive_time = (dist / physics.speed_kmh) * 60
        arrival_time = current_time + drive_time

        # No wait assumed in tentative schedule
        charge_start = arrival_time
        charge_end = charge_start + physics.charge_duration_min

        stops.append(ChargingStop(
            station_id=station_id,
            arrival_time_min=arrival_time,
            wait_time_min=0.0,
            charge_start_min=charge_start,
            charge_end_min=charge_end,
        ))

        current_time = charge_end
        current_location = station_id

    return stops


# ─── Charger Slot Assignment ──────────────────────────────────────────────────

def assign_charger_slots(
    all_bus_schedules: List[BusSchedule],
    stations: List[StationDefinition],
    physics: Physics,
) -> Dict[str, StationQueue]:
    """
    Assign charger slots at each station using greedy earliest-available-slot.
    
    For each station:
      1. Collect all buses wanting to charge there
      2. Sort by (arrival_time, bus_id) for deterministic ordering
      3. For each bus, assign to the charger that is free earliest
         at or after the bus's arrival time
      4. Record wait time if bus must queue
    
    Returns:
        Dict mapping station_id -> StationQueue
    """
    # Build station charger counts
    station_chargers = {st.id: st.charger_count for st in stations}
    station_queues: Dict[str, StationQueue] = {}

    for station in stations:
        station_id = station.id
        charger_count = station.charger_count

        # Collect all stops at this station
        bus_stops = []
        for sched in all_bus_schedules:
            for stop in sched.charging_stops:
                if stop.station_id == station_id:
                    bus_stops.append((sched.bus_id, sched.operator, sched.direction, stop))

        # Sort by (arrival_time, bus_id) for deterministic ordering
        bus_stops.sort(key=lambda x: (x[3].arrival_time_min, x[0]))

        # Track when each charger slot becomes free
        charger_free_times = [0.0] * charger_count

        queue_entries = []
        for bus_id, operator, direction, stop in bus_stops:
            # Find the charger that is free earliest at or after bus arrival
            best_charger = 0
            best_free_time = charger_free_times[0]
            for c in range(1, charger_count):
                if charger_free_times[c] < best_free_time:
                    best_charger = c
                    best_free_time = charger_free_times[c]

            # Charger is available at max(charger_free_time, arrival_time)
            available_at = max(best_free_time, stop.arrival_time_min)
            wait_time = available_at - stop.arrival_time_min

            # Update the stop in place
            stop.wait_time_min = wait_time
            stop.charge_start_min = available_at
            stop.charge_end_min = available_at + stop.charge_end_min - stop.charge_start_min + wait_time
            # Actually, charge_end should be charge_start + charge_duration
            stop.charge_end_min = available_at + (stop.charge_end_min - stop.charge_start_min)
            # Wait, this is getting circular. Let me recalculate properly.
            charge_duration = stop.charge_end_min - stop.charge_start_min
            stop.wait_time_min = wait_time
            stop.charge_start_min = available_at
            stop.charge_end_min = available_at + charge_duration

            # Hmm, the charge_duration we just computed already includes prior adjustments.
            # Let's use the physics charge_duration directly.
            stop.wait_time_min = wait_time
            stop.charge_start_min = available_at
            stop.charge_end_min = available_at + physics.charge_duration_min

            # Update charger free time
            charger_free_times[best_charger] = stop.charge_end_min

            queue_entries.append({
                "bus_id": bus_id,
                "operator": operator,
                "direction": direction,
                "arrival_time_min": stop.arrival_time_min,
                "wait_min": stop.wait_time_min,
                "charge_start_min": stop.charge_start_min,
                "charge_end_min": stop.charge_end_min,
            })

        station_queues[station_id] = StationQueue(
            station_id=station_id,
            queue=queue_entries,
        )

    return station_queues


def _update_downstream_times(
    schedule: BusSchedule,
    route: RouteDefinition,
    physics: Physics,
    bus: BusDefinition,
) -> None:
    """
    After charger slot assignment, update downstream arrival times for a bus.
    
    If a bus was delayed at station A, its arrival at station B needs to be
    pushed forward accordingly.
    """
    travel_waypoints = _get_waypoints_in_order(bus, route)

    for i in range(1, len(schedule.charging_stops)):
        prev_stop = schedule.charging_stops[i - 1]
        curr_stop = schedule.charging_stops[i]

        # Drive time from previous station to current station
        dist = _distance_in_direction(
            prev_stop.station_id, curr_stop.station_id, route, bus
        )
        drive_time = (dist / physics.speed_kmh) * 60

        # New arrival = previous charge end + drive time
        new_arrival = prev_stop.charge_end_min + drive_time

        if new_arrival > curr_stop.arrival_time_min:
            curr_stop.arrival_time_min = new_arrival


# ─── Validation ───────────────────────────────────────────────────────────────

def _validate_schedule(
    schedule: BusSchedule,
    bus: BusDefinition,
    route: RouteDefinition,
    physics: Physics,
    station_ids: List[str],
) -> None:
    """
    Validate a bus schedule against hard constraints.
    
    Checks:
      1. No segment exceeds battery_range_km
      2. Stations are in route order
      3. All stations are on the bus's route
    
    Sets schedule.is_valid and populates schedule.validation_errors.
    """
    errors = []
    travel_waypoints = _get_waypoints_in_order(bus, route)
    origin = travel_waypoints[0]
    destination = travel_waypoints[-1]

    ordered_stations = _get_ordered_stations(bus, route, station_ids)

    # Check each station is valid
    for stop in schedule.charging_stops:
        if stop.station_id not in station_ids:
            errors.append(f"Station '{stop.station_id}' is not a valid charging station.")
        if stop.station_id not in [w for w in travel_waypoints]:
            errors.append(f"Station '{stop.station_id}' is not on bus {bus.id}'s route.")

    # Check route order
    if len(schedule.charging_stops) >= 2:
        for i in range(len(schedule.charging_stops) - 1):
            s1 = schedule.charging_stops[i].station_id
            s2 = schedule.charging_stops[i + 1].station_id
            if s1 in ordered_stations and s2 in ordered_stations:
                if ordered_stations.index(s1) >= ordered_stations.index(s2):
                    errors.append(
                        f"Stations out of order: {s1} appears before {s2} "
                        f"but should be after in {bus.direction} direction."
                    )

    # Check range at every hop
    stops_locations = [origin] + [s.station_id for s in schedule.charging_stops] + [destination]
    for i in range(len(stops_locations) - 1):
        dist = _distance_in_direction(stops_locations[i], stops_locations[i + 1], route, bus)
        if dist > physics.battery_range_km:
            errors.append(
                f"Segment {stops_locations[i]} → {stops_locations[i+1]} is {dist:.0f} km, "
                f"exceeds battery range of {physics.battery_range_km:.0f} km."
            )

    # Check minimum charges
    if len(schedule.charging_stops) < 2:
        errors.append(
            f"Bus {bus.id} only charges {len(schedule.charging_stops)} time(s), "
            f"but needs at least 2 for a 540 km trip with 240 km range."
        )

    schedule.validation_errors = errors
    schedule.is_valid = len(errors) == 0


# ─── Main Scheduler ──────────────────────────────────────────────────────────

def run_scheduler(scenario: ScenarioDefinition) -> ScheduleResult:
    """
    Run the scheduling algorithm on a scenario.
    
    Phase 1: For each bus, generate valid plans, score them, select the best.
    Phase 2: Assign charger slots globally, updating wait times.
    Phase 3: Validate all schedules.
    
    Returns:
        A ScheduleResult with all bus schedules and station queues.
    """
    route = scenario.route
    physics = scenario.physics
    stations = scenario.stations
    station_ids = [s.id for s in stations]
    weights = scenario.weights

    # ─── Phase 1: Plan Selection ──────────────────────────────────────────
    bus_schedules: List[BusSchedule] = []

    for bus in scenario.buses:
        # Generate all valid plans
        valid_plans = generate_valid_plans(bus, route, station_ids, physics)

        if not valid_plans:
            # No valid plan exists — create an empty invalid schedule
            departure_min = parse_hhmm(bus.departure_time)
            travel_waypoints = _get_waypoints_in_order(bus, route)
            total_dist = _distance_in_direction(
                travel_waypoints[0], travel_waypoints[-1], route, bus
            )
            min_arrival = departure_min + (total_dist / physics.speed_kmh) * 60

            sched = BusSchedule(
                bus_id=bus.id,
                operator=bus.operator,
                direction=bus.direction,
                departure_time_min=departure_min,
                charging_stops=[],
                arrival_time_min=min_arrival,
                total_wait_min=0.0,
                total_trip_min=min_arrival - departure_min,
                is_valid=False,
                validation_errors=["No valid charging plan found for this bus."],
            )
            bus_schedules.append(sched)
            continue

        # Score each plan and select the best
        best_plan = None
        best_score = float("inf")
        best_stops = None

        for plan in valid_plans:
            stops = _build_tentative_stops(bus, plan, route, physics)
            plan_score = score_plan(bus, stops, scenario)

            if plan_score < best_score:
                best_score = plan_score
                best_plan = plan
                best_stops = stops

        # Build the schedule from the best plan
        departure_min = parse_hhmm(bus.departure_time)
        travel_waypoints = _get_waypoints_in_order(bus, route)
        destination = travel_waypoints[-1]

        # Compute arrival at destination
        last_stop = best_stops[-1]
        remaining_dist = _distance_in_direction(
            last_stop.station_id, destination, route, bus
        )
        remaining_drive = (remaining_dist / physics.speed_kmh) * 60
        arrival_min = last_stop.charge_end_min + remaining_drive

        sched = BusSchedule(
            bus_id=bus.id,
            operator=bus.operator,
            direction=bus.direction,
            departure_time_min=departure_min,
            charging_stops=best_stops,
            arrival_time_min=arrival_min,
            total_wait_min=0.0,  # Will be updated after charger slot assignment
            total_trip_min=arrival_min - departure_min,
            is_valid=True,  # Will be validated after assignment
        )
        bus_schedules.append(sched)

    # ─── Phase 2: Charger Slot Assignment (iterative) ─────────────────────
    MAX_ITERATIONS = 10

    for iteration in range(MAX_ITERATIONS):
        # Assign charger slots
        station_queues_dict = assign_charger_slots(bus_schedules, stations, physics)

        # Update downstream times for each bus
        changes_made = False
        for sched in bus_schedules:
            bus = next(b for b in scenario.buses if b.id == sched.bus_id)

            # Save old arrival times
            old_arrivals = [s.arrival_time_min for s in sched.charging_stops]

            _update_downstream_times(sched, route, physics, bus)

            # Check if anything changed
            new_arrivals = [s.arrival_time_min for s in sched.charging_stops]
            if old_arrivals != new_arrivals:
                changes_made = True

        if not changes_made:
            break  # Converged

    # ─── Finalize schedules ───────────────────────────────────────────────
    for sched in bus_schedules:
        bus = next(b for b in scenario.buses if b.id == sched.bus_id)

        # Recompute total wait and arrival time
        sched.total_wait_min = sum(s.wait_time_min for s in sched.charging_stops)

        if sched.charging_stops:
            travel_waypoints = _get_waypoints_in_order(bus, route)
            destination = travel_waypoints[-1]
            last_stop = sched.charging_stops[-1]
            remaining_dist = _distance_in_direction(
                last_stop.station_id, destination, route, bus
            )
            remaining_drive = (remaining_dist / physics.speed_kmh) * 60
            sched.arrival_time_min = last_stop.charge_end_min + remaining_drive

        sched.total_trip_min = sched.arrival_time_min - sched.departure_time_min

    # ─── Phase 3: Validation ──────────────────────────────────────────────
    for sched in bus_schedules:
        bus = next(b for b in scenario.buses if b.id == sched.bus_id)
        _validate_schedule(sched, bus, route, physics, station_ids)

    # Build final station queues
    final_station_queues = []
    for station in stations:
        sq = station_queues_dict.get(station.id, StationQueue(station_id=station.id, queue=[]))
        # Re-sort queue by charge_start_min for display
        sq.queue.sort(key=lambda x: (x["charge_start_min"], x["bus_id"]))
        final_station_queues.append(sq)

    # ─── Summary ──────────────────────────────────────────────────────────
    all_valid = all(s.is_valid for s in bus_schedules)

    total_wait = sum(s.total_wait_min for s in bus_schedules)
    avg_wait = total_wait / len(bus_schedules) if bus_schedules else 0

    # Per-operator stats
    operator_stats = {}
    for sched in bus_schedules:
        op = sched.operator
        if op not in operator_stats:
            operator_stats[op] = {"count": 0, "total_wait": 0.0, "total_trip": 0.0}
        operator_stats[op]["count"] += 1
        operator_stats[op]["total_wait"] += sched.total_wait_min
        operator_stats[op]["total_trip"] += sched.total_trip_min

    for op, stats in operator_stats.items():
        stats["avg_wait"] = stats["total_wait"] / stats["count"] if stats["count"] > 0 else 0
        stats["avg_trip"] = stats["total_trip"] / stats["count"] if stats["count"] > 0 else 0

    summary = {
        "total_buses": len(bus_schedules),
        "valid_buses": sum(1 for s in bus_schedules if s.is_valid),
        "invalid_buses": sum(1 for s in bus_schedules if not s.is_valid),
        "total_wait_min": total_wait,
        "avg_wait_min": avg_wait,
        "operator_stats": operator_stats,
        "iterations_to_converge": iteration + 1 if bus_schedules else 0,
    }

    return ScheduleResult(
        scenario=scenario,
        bus_schedules=bus_schedules,
        station_queues=final_station_queues,
        is_valid=all_valid,
        summary=summary,
    )
