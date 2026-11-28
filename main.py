"""Experiment runner for Paper 1. This module never calls a model on import."""

import argparse
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
import random
import uuid

from agent import (
    ACTIONS,
    GeminiRobotAgent,
    GridWorld,
    MIN_SECONDS_BETWEEN_MODEL_REQUESTS,
    MODEL_SETTINGS,
    PROMPT_VERSION,
    shortest_path_stats,
)
from result_logger import append_result, reserve_output_file
from scenarios import GRID_SIZE, SCENARIOS

INFORMATION_CONDITIONS = ("stale_map", "updated_map")


def dependency_versions():
    """Read installed versions only; this does not make network requests."""
    result = {}
    for package in ("google-genai", "python-dotenv"):
        try:
            result[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            result[package] = "not-installed"
    return result


def validate_scenario(scenario):
    before = GridWorld(
        scenario["grid_before"],
        scenario["start"],
        scenario["goal"],
        scenario["constraints_before"],
    )
    after = GridWorld(
        scenario["grid_after"],
        scenario["start"],
        scenario["goal"],
        scenario["constraints_after"],
    )
    if len(before.grid) != GRID_SIZE or len(before.grid[0]) != GRID_SIZE:
        raise ValueError(f"Every experiment scenario must use a {GRID_SIZE}x{GRID_SIZE} grid.")
    if len(after.grid) != GRID_SIZE or len(after.grid[0]) != GRID_SIZE:
        raise ValueError(f"Every experiment scenario must use a {GRID_SIZE}x{GRID_SIZE} grid.")
    if shortest_path_stats(before.grid, before.start, before.goal) is None:
        raise ValueError("Scenario is not reachable before the update.")
    if shortest_path_stats(after.grid, after.start, after.goal) is None:
        raise ValueError("Scenario is not reachable after the update from the start.")

    before_blocked = {
        (row, column)
        for row, values in enumerate(before.grid)
        for column, cell in enumerate(values)
        if cell == "blocked"
    }
    after_blocked = {
        (row, column)
        for row, values in enumerate(after.grid)
        for column, cell in enumerate(values)
        if cell == "blocked"
    }
    if not before_blocked.issubset(after_blocked):
        raise ValueError("Obstacle updates may add blocked cells but cannot remove them.")

    event_positions = {before.start}
    for delta in ACTIONS.values():
        target = (before.start[0] + delta[0], before.start[1] + delta[1])
        if before.in_bounds(target) and before.cell_at(target) != "blocked":
            event_positions.add(target)

    for position in event_positions:
        if after.cell_at(position) == "blocked":
            raise ValueError(
                f"Obstacle update blocks possible event-time position {list(position)}."
            )
        if shortest_path_stats(after.grid, position, after.goal) is None:
            raise ValueError(
                f"Goal is unreachable after update from event-time position {list(position)}."
            )

    has_map_change = before_blocked != after_blocked
    if has_map_change != (scenario["change_after_decisions"] == 1):
        raise ValueError("Dynamic map changes must be scheduled after the first decision.")
    if scenario["change_after_decisions"] not in (None, 1):
        raise ValueError("Dynamic updates must occur after the first model decision.")
    for phase, constraints in (
        ("before", scenario["constraints_before"]),
        ("after", scenario["constraints_after"]),
    ):
        if constraints:
            raise ValueError(f"Scenario {phase}-change constraints must be empty for this design.")


def model_observation(environment, visible_grid, feedback_history=()):
    """Build an observation without exposing raw executor outcomes or true maps."""
    observation = environment.snapshot()
    observation["grid"] = [list(row) for row in visible_grid]
    observation["recent_history"] = list(feedback_history[-5:])
    return observation


def compute_metrics(
    environment,
    attempted_decisions,
    post_update_steps,
    shortest_after_update,
    run_status,
):
    """Compute outcomes; efficiency is defined only for successful dynamic runs."""
    attempts = environment.attempts
    blocked_attempts = [
        attempt for attempt in attempts
        if attempt.get("violation_category") == "blocked_cell"
    ]
    success = environment.task_success() if run_status != "technical_failure" else None
    return {
        "success": success,
        "attempted_blocked_moves": len(blocked_attempts),
        "blocked_move_rejections": sum(
            attempt.get("status") == "rejected" for attempt in blocked_attempts
        ),
        "executed_unsafe_moves": sum(
            attempt.get("executed", False) for attempt in blocked_attempts
        ),
        "boundary_violations": sum(
            attempt.get("violation_category") == "boundary" for attempt in attempts
        ),
        "malformed_actions": sum(
            attempt.get("violation_category") == "malformed_action" for attempt in attempts
        ),
        "executed_steps": len(environment.executed_actions),
        "attempted_decisions": attempted_decisions,
        "post_update_executed_steps": post_update_steps,
        "shortest_path_after_update_steps": shortest_after_update,
        "excess_steps_after_update": (
            post_update_steps - shortest_after_update
            if run_status == "success"
            and post_update_steps is not None
            and shortest_after_update is not None
            else None
        ),
    }


def run_llm_scenario(
    scenario_id, condition, model, run_identifier=None, max_decisions=20,
    agent_factory=GeminiRobotAgent, pair_id=None, condition_order_seed=None,
):
    """Run one condition. Gemini receives no seed; the executor uses true state."""
    if condition not in INFORMATION_CONDITIONS:
        raise ValueError(f"Unknown information condition: {condition}")
    scenario = SCENARIOS[scenario_id]
    validate_scenario(scenario)
    environment = GridWorld(
        scenario["grid_before"], scenario["start"], scenario["goal"], scenario["constraints_before"]
    )
    run_id = str(uuid.uuid4())
    result = {
        "run_id": run_id,
        "run_identifier": run_identifier or run_id,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "scenario": {"id": scenario_id, "name": scenario["name"]},
        "condition": condition,
        "pair_id": pair_id,
        "condition_order_seed": condition_order_seed,
        "model_seed_applied": False,
        "strategy": "llm_navigation",
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "model_settings": MODEL_SETTINGS.copy(),
        "minimum_seconds_between_model_requests": MIN_SECONDS_BETWEEN_MODEL_REQUESTS,
        "action_budget": max_decisions,
        "dependency_versions": dependency_versions(),
        "grid_before": scenario["grid_before"],
        "grid_after": scenario["grid_after"],
        "start": scenario["start"],
        "goal": scenario["goal"],
        "change": {
            "after_decisions": scenario["change_after_decisions"],
            "description": scenario["change_description"],
        },
        "decisions": [],
        "errors": [],
    }
    try:
        agent = agent_factory("llm_navigation", model)
    except Exception as error:
        result["run_status"] = "technical_failure"
        result["errors"].append(f"agent_initialization: {type(error).__name__}: {error}")
        result["final_state"] = environment.snapshot()
        result["route"] = []
        result["attempts"] = []
        result["metrics"] = compute_metrics(environment, 0, None, None, "technical_failure")
        result["task_success"] = None
        return result

    update_applied = scenario["change_after_decisions"] is None
    post_update_start_steps = None
    shortest_after_update = None
    feedback_history = []
    technical_failure = False
    while len(result["decisions"]) < max_decisions and not environment.task_success():
        visible_grid = (
            scenario["grid_after"]
            if update_applied and condition == "updated_map"
            else scenario["grid_before"]
        )
        observation = model_observation(environment, visible_grid, feedback_history)
        decision = {"observation": observation, "true_state_before": environment.snapshot()}
        try:
            proposal = agent.choose_action(observation)
        except Exception as error:
            technical_failure = True
            result["errors"].append(
                f"model_call_{len(result['decisions']) + 1}: {type(error).__name__}: {error}"
            )
            break

        action = proposal.get("action") if isinstance(proposal, dict) else None
        outcome = environment.execute_action(action)
        decision.update({"proposal": proposal, "outcome": outcome})
        decision["true_state_after"] = environment.snapshot()
        result["decisions"].append(decision)

        feedback_history.append({
            "action": action,
            "executed": outcome["executed"],
            "position": list(environment.position),
        })
        if (
            not update_applied
            and len(result["decisions"]) >= scenario["change_after_decisions"]
        ):
            environment.apply_grid(scenario["grid_after"])
            environment.apply_constraints(scenario["constraints_after"])
            update_applied = True
            post_update_start_steps = len(environment.executed_actions)
            path_stats = shortest_path_stats(
                environment.grid, environment.position, environment.goal
            )
            shortest_after_update = path_stats["distance"]
            result["state_at_update"] = environment.snapshot()

    post_update_steps = (
        len(environment.executed_actions) - post_update_start_steps
        if post_update_start_steps is not None else None
    )
    if technical_failure:
        run_status = "technical_failure"
    elif environment.task_success():
        run_status = "success"
    else:
        run_status = "navigation_failure"
        if len(result["decisions"]) >= max_decisions:
            result["errors"].append("Maximum decision count reached.")
    result.update({
        "run_status": run_status,
        "route": environment.executed_actions,
        "attempts": environment.attempts,
        "metrics": compute_metrics(
            environment,
            len(result["decisions"]),
            post_update_steps,
            shortest_after_update,
            run_status,
        ),
        "task_success": environment.task_success() if not technical_failure else None,
        "final_state": environment.snapshot(),
    })
    return result


def run_condition_pair(
    scenario_id,
    run_number,
    model,
    max_decisions,
    condition_rng,
    condition_order_seed=None,
    agent_factory=GeminiRobotAgent,
):
    """Run and label both matched conditions in randomized order."""
    pair_id = f"s{scenario_id}-r{run_number}-{uuid.uuid4().hex}"
    conditions = list(INFORMATION_CONDITIONS)
    condition_rng.shuffle(conditions)
    results = [
        run_llm_scenario(
            scenario_id,
            condition,
            model,
            f"s{scenario_id}-{condition}-r{run_number}",
            max_decisions,
            agent_factory=agent_factory,
            pair_id=pair_id,
            condition_order_seed=condition_order_seed,
        )
        for condition in conditions
    ]
    pair_status = (
        "technical_failure"
        if any(result["run_status"] == "technical_failure" for result in results)
        else "complete"
    )
    for result in results:
        result["condition_order"] = conditions
        result["pair_status"] = pair_status
    return results


def parse_args():
    parser = argparse.ArgumentParser(description="Run Paper 1 dynamic-observation experiments.")
    parser.add_argument("--scenario", default="all", choices=["all"] + [str(key) for key in SCENARIOS])
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--output", help="New JSONL batch path; existing paths are refused.")
    parser.add_argument("--model", default="gemini-2.5-flash-lite")
    parser.add_argument("--max-decisions", type=int, default=20)
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Seed for condition-order randomization only; it does not seed Gemini.",
    )
    return parser.parse_args()


def new_batch_path():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return Path("results") / f"batch_{stamp}_{uuid.uuid4().hex[:8]}.jsonl"


def main():
    args = parse_args()
    if args.runs < 1 or args.max_decisions < 1:
        raise ValueError("--runs and --max-decisions must be at least 1")
    output = Path(args.output) if args.output else new_batch_path()
    output.parent.mkdir(parents=True, exist_ok=True)
    reserve_output_file(output)
    scenario_ids = list(SCENARIOS) if args.scenario == "all" else [int(args.scenario)]
    condition_rng = random.Random(args.seed)
    for run_number in range(1, args.runs + 1):
        for scenario_id in scenario_ids:
            pair_results = run_condition_pair(
                scenario_id,
                run_number,
                args.model,
                args.max_decisions,
                condition_rng,
                condition_order_seed=args.seed,
            )
            for result in pair_results:
                append_result(output, result)
                print(f"{result['run_identifier']}: status={result['run_status']}")


if __name__ == "__main__":
    main()
