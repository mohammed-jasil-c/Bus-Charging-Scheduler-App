"""
Bus Charging Scheduler — Core Package

This package contains the scheduling engine, data models, pluggable rules,
and scenario loader for the Bus Charging Scheduler application.
"""

from scheduler.models import (
    Segment,
    RouteDefinition,
    StationDefinition,
    BusDefinition,
    Physics,
    Weights,
    ScenarioDefinition,
    ChargingStop,
    BusSchedule,
    StationQueue,
    ScheduleResult,
)
from scheduler.loader import load_scenario, list_scenarios
from scheduler.engine import run_scheduler

__all__ = [
    "Segment",
    "RouteDefinition",
    "StationDefinition",
    "BusDefinition",
    "Physics",
    "Weights",
    "ScenarioDefinition",
    "ChargingStop",
    "BusSchedule",
    "StationQueue",
    "ScheduleResult",
    "load_scenario",
    "list_scenarios",
    "run_scheduler",
]
