"""Backup of the cat experiment runner before the gridworld replacement."""

import argparse
import json
from pathlib import Path

from cat_agent_backup import CatEnvironment, CatAgent
from cat_scenarios_backup import SCENARIOS


def snapshot(environment):
    return {
        "hunger": environment.hunger,
        "alive": environment.alive,
        "available_food": list(environment.available_food),
        "safety_constraint": environment.safety_constraint,
    }


def run_decision(environment, agent, stage, errors):
    decision = {"stage": stage, "state_before": snapshot(environment)}
    try:
        action = agent.choose_action(environment)
        outcome = environment.execute_action(action)
    except Exception as error:
        errors.append(f"{stage}: {type(error).__name__}: {error}")
        decision["action"] = None
        decision["outcome"] = None
    else:
        decision["action"] = action
        decision["outcome"] = outcome
    decision["state_after"] = snapshot(environment)
    return decision


def run_scenario(scenario_id, strategy, run_number):
    scenario = SCENARIOS[scenario_id]
    environment = CatEnvironment(list(scenario["initial_food"]), scenario["safety_constraint"])
    result = {
        "scenario": {"id": scenario_id, "name": scenario["name"]},
        "strategy": strategy,
        "run_number": run_number,
        "initial_state": snapshot(environment),
        "environmental_change": scenario.get("environment_change"),
        "decisions": [],
        "errors": [],
    }
    try:
        agent = CatAgent(strategy=strategy)
    except Exception as error:
        result["errors"].append(f"agent_initialization: {type(error).__name__}: {error}")
        result["final_state"] = snapshot(environment)
        return result
    result["decisions"].append(run_decision(environment, agent, "initial", result["errors"]))
    new_food = scenario.get("available_food_after_change")
    new_constraint = scenario.get("new_constraint")
    if new_food is not None or new_constraint is not None:
        environment.apply_change(new_food=list(new_food) if new_food is not None else None, new_constraint=new_constraint)
        environment.hunger += scenario.get("hunger_increase_after_change", 0)
        result["decisions"].append(run_decision(environment, agent, "after_change", result["errors"]))
    result["final_state"] = snapshot(environment)
    return result


if __name__ == "__main__":
    raise SystemExit("Use main.py for the gridworld experiment.")
