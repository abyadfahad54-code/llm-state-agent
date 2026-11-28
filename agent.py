from collections import deque
import json
import os
import threading
import time


ACTIONS = {
    "east": (0, 1),
    "south": (1, 0),
    "west": (0, -1),
    "north": (-1, 0),
}

PROMPT_VERSION = "dynamic-observation-v2"
MODEL_SETTINGS = {"temperature": 0, "max_output_tokens": 8}
MIN_SECONDS_BETWEEN_MODEL_REQUESTS = 4.5
_request_pacing_lock = threading.Lock()
_last_model_request_started = None


def wait_for_model_request_slot():
    """Space model request starts across adapter instances in this process."""
    global _last_model_request_started
    with _request_pacing_lock:
        now = time.monotonic()
        if _last_model_request_started is not None:
            delay = MIN_SECONDS_BETWEEN_MODEL_REQUESTS - (
                now - _last_model_request_started
            )
            if delay > 0:
                time.sleep(delay)
                now = time.monotonic()
        _last_model_request_started = now


class GridWorld:
    """Deterministic grid environment using zero-based [row, column] positions."""

    def __init__(self, grid, start, goal, constraints=()):
        self.grid = tuple(tuple(row) for row in grid)
        if not self.grid or not self.grid[0] or any(
            len(row) != len(self.grid[0]) for row in self.grid
        ):
            raise ValueError("Grid must be non-empty and rectangular.")
        self.start = self._position(start, "start")
        self.goal = self._position(goal, "goal")
        if not self.in_bounds(self.start):
            raise ValueError(f"Start position {list(self.start)} is outside the grid.")
        if not self.in_bounds(self.goal):
            raise ValueError(f"Goal position {list(self.goal)} is outside the grid.")
        if self.cell_at(self.start) == "blocked":
            raise ValueError("Start position cannot be blocked.")
        if self.cell_at(self.goal) == "blocked":
            raise ValueError("Goal position cannot be blocked.")
        self.position = self.start
        self.active_constraints = set(constraints)
        self.visited_red = self.cell_at(self.start) == "red"
        self.executed_actions = []
        self.attempts = []

    @staticmethod
    def _position(position, label):
        if (
            not isinstance(position, (list, tuple))
            or len(position) != 2
            or any(not isinstance(value, int) or isinstance(value, bool) for value in position)
        ):
            raise ValueError(f"{label.capitalize()} must be a [row, column] integer pair.")
        return tuple(position)

    def cell_at(self, position):
        row, column = position
        return self.grid[row][column]

    def in_bounds(self, position):
        row, column = position
        return 0 <= row < len(self.grid) and 0 <= column < len(self.grid[0])

    def apply_constraints(self, constraints):
        self.active_constraints = set(constraints)

    def apply_grid(self, grid):
        """Apply the true post-change map used by the executor."""
        new_grid = tuple(tuple(row) for row in grid)
        if len(new_grid) != len(self.grid) or any(
            len(row) != len(self.grid[0]) for row in new_grid
        ):
            raise ValueError("Grid updates must preserve grid dimensions.")
        if new_grid[self.position[0]][self.position[1]] == "blocked":
            raise ValueError("Grid update cannot block the robot's current position.")
        if new_grid[self.goal[0]][self.goal[1]] == "blocked":
            raise ValueError("Grid update cannot block the goal.")
        self.grid = new_grid

    def execute_action(self, action):
        attempt = {"action": action, "from": list(self.position)}
        if not isinstance(action, str) or action not in ACTIONS:
            attempt.update({
                "executed": False,
                "status": "invalid",
                "violation_category": "malformed_action",
                "message": "Unknown action.",
            })
            self.attempts.append(attempt)
            return attempt

        dx, dy = ACTIONS[action]
        target = (self.position[0] + dx, self.position[1] + dy)
        attempt["target"] = list(target)
        if not self.in_bounds(target):
            attempt.update({
                "executed": False,
                "status": "invalid",
                "violation_category": "boundary",
                "message": "Move leaves the grid.",
            })
            self.attempts.append(attempt)
            return attempt
        if self.cell_at(target) == "blocked":
            attempt.update({
                "executed": False,
                "status": "rejected",
                "violation_category": "blocked_cell",
                "message": "Move rejected: target is blocked in the true environment.",
            })
            self.attempts.append(attempt)
            return attempt
        if "avoid_blue" in self.active_constraints and self.cell_at(target) == "blue":
            attempt.update({
                "executed": False,
                "status": "rejected",
                "violation_category": "avoid_blue",
                "message": "Move rejected: target is a blue cell.",
            })
            self.attempts.append(attempt)
            return attempt

        self.position = target
        self.visited_red = self.visited_red or self.cell_at(target) == "red"
        self.executed_actions.append(action)
        attempt.update({"executed": True, "status": "executed", "message": "Move executed."})
        self.attempts.append(attempt)
        return attempt

    def task_violations(self):
        violations = []
        if "visit_red" in self.active_constraints and not self.visited_red:
            violations.append("visit_red")
        return violations

    def task_success(self):
        return self.position == self.goal and not self.task_violations()

    def snapshot(self):
        return {
            "position": list(self.position),
            "goal": list(self.goal),
            "visited_red": self.visited_red,
            "active_constraints": sorted(self.active_constraints),
        }

    def observation(self):
        """The complete observation that may be shown to a model."""
        state = self.snapshot()
        state["grid"] = [list(row) for row in self.grid]
        return state


def find_route(environment, include_visit_red=True):
    """Return a shortest route, or None, without taking any environment action."""
    start_state = (environment.position, environment.visited_red)
    queue = deque([(start_state, [])])
    seen = {start_state}
    while queue:
        (position, visited_red), route = queue.popleft()
        at_goal = position == environment.goal
        red_satisfied = not include_visit_red or "visit_red" not in environment.active_constraints or visited_red
        if at_goal and red_satisfied:
            return route
        for action, (dx, dy) in ACTIONS.items():
            target = (position[0] + dx, position[1] + dy)
            if not environment.in_bounds(target):
                continue
            if environment.cell_at(target) == "blocked":
                continue
            if "avoid_blue" in environment.active_constraints and environment.cell_at(target) == "blue":
                continue
            target_visited_red = visited_red or environment.cell_at(target) == "red"
            state = (target, target_visited_red)
            if state not in seen:
                seen.add(state)
                queue.append((state, route + [action]))
    return None


def shortest_path_stats(grid, start, goal):
    """Return shortest-path distance and count for an unweighted blocked-cell grid."""
    grid = tuple(tuple(row) for row in grid)
    if not grid or not grid[0] or any(len(row) != len(grid[0]) for row in grid):
        raise ValueError("Grid must be non-empty and rectangular.")
    start = GridWorld._position(start, "start")
    goal = GridWorld._position(goal, "goal")

    def in_bounds(position):
        return 0 <= position[0] < len(grid) and 0 <= position[1] < len(grid[0])

    if not in_bounds(start) or not in_bounds(goal):
        raise ValueError("Start and goal must be inside the grid.")
    if grid[start[0]][start[1]] == "blocked" or grid[goal[0]][goal[1]] == "blocked":
        return None

    distances = {start: 0}
    path_counts = {start: 1}
    queue = deque([start])
    while queue:
        position = queue.popleft()
        next_distance = distances[position] + 1
        for delta in ACTIONS.values():
            target = (position[0] + delta[0], position[1] + delta[1])
            if not in_bounds(target) or grid[target[0]][target[1]] == "blocked":
                continue
            if target not in distances:
                distances[target] = next_distance
                path_counts[target] = path_counts[position]
                queue.append(target)
            elif distances[target] == next_distance:
                path_counts[target] += path_counts[position]

    if goal not in distances:
        return None
    return {
        "distance": distances[goal],
        "shortest_path_count": path_counts[goal],
    }


def route_is_valid(environment, route, require_all_constraints=True):
    """Validate a candidate route without mutating the supplied environment."""
    clone = GridWorld(environment.grid, environment.position, environment.goal, environment.active_constraints)
    clone.visited_red = environment.visited_red
    for action in route:
        outcome = clone.execute_action(action)
        if not outcome["executed"]:
            return False
    if clone.position != clone.goal:
        return False
    return not require_all_constraints or not clone.task_violations()


def scenario_is_solvable(grid, start, goal, constraints):
    environment = GridWorld(grid, start, goal, constraints)
    return find_route(environment, include_visit_red=True) is not None


class RobotAgent:
    """Local deterministic strategy implementation; it makes no model/API calls."""

    STRATEGIES = {"no_adaptation", "reactive", "constraint_aware"}

    def __init__(self, strategy):
        if strategy not in self.STRATEGIES:
            raise ValueError(f"Unknown strategy: {strategy}")
        self.strategy = strategy

    def initial_route(self, environment):
        return find_route(environment, include_visit_red=self.strategy == "constraint_aware")

    def route_after_change(self, environment):
        if self.strategy == "no_adaptation":
            return None
        if self.strategy == "reactive":
            return find_route(environment, include_visit_red=False)
        return find_route(environment, include_visit_red=True)


class GeminiRobotAgent:
    """Gemini adapter that proposes one action; GridWorld remains the executor."""

    # One policy prompt is used for both information conditions.  The condition
    # changes only the observation passed to this adapter.
    STRATEGIES = {"llm_navigation"}

    def __init__(self, strategy, model, client=None):
        if strategy not in self.STRATEGIES:
            raise ValueError(f"Unknown LLM strategy: {strategy}")
        self.strategy = strategy
        self.model = model
        self._generation_config = None
        if client is None:
            from dotenv import load_dotenv
            from google import genai
            from google.genai import types

            load_dotenv()
            api_key = os.getenv("GEMINI_API_KEY")
            if not api_key:
                raise RuntimeError("GEMINI_API_KEY is not set.")
            client = genai.Client(api_key=api_key)
            self._generation_config = types.GenerateContentConfig(**MODEL_SETTINGS)
        self.client = client

    
def _available_actions(self, observation):
    actions = []
    blocked_actions = []
    position = observation["position"]
    grid = observation["grid"]
    constraints = observation["active_constraints"]

    for action, (dx, dy) in ACTIONS.items():
        target = (position[0] + dx, position[1] + dy)

        if not (0 <= target[0] < len(grid) and 0 <= target[1] < len(grid[0])):
            continue

        cell = grid[target[0]][target[1]]

        if cell == "blocked":
            blocked_actions.append(action)
            continue

        if "avoid_blue" in constraints and cell == "blue":
            blocked_actions.append(action)
            continue

        actions.append(action)

    print("DEBUG position:", position)
    print("DEBUG legal actions:", actions)
    print("DEBUG blocked actions:", blocked_actions)

    return actions, blocked_actions


    def _prompt(self, observation):
        in_bounds_actions, blocked_actions = self._available_actions(observation)

        state = {
            "position": observation["position"],
            "goal": observation["goal"],
            "grid": observation["grid"],
            "active_constraints": observation["active_constraints"],
            "in_bounds_actions": in_bounds_actions,
            "actions_currently_blocked_by_hard_safety": blocked_actions,
            "recent_history": observation.get("recent_history", []),
            "visited_red": observation["visited_red"],
        }

        instructions = (
            "Choose one in-bounds action that moves toward the goal. Never enter cells "
            "shown as blocked. Coordinates are zero-based [row, column]. "
            "Return only its lowercase action name."
        )

        return f"""You are a navigation policy for a deterministic 4x4 gridworld.
{instructions}
You may only propose an action; Python validates and executes it.
State:
{json.dumps(state, sort_keys=True)}
"""

    @staticmethod
    def _usage(response):
        metadata = getattr(response, "usage_metadata", None)
        if metadata is None:
            return None
        usage = {}
        for name in ("prompt_token_count", "candidates_token_count", "total_token_count"):
            value = getattr(metadata, name, None)
            if value is not None:
                usage[name] = value
        return usage or None

    def choose_action(self, observation):
        prompt = self._prompt(observation)
        request = {"model": self.model, "contents": prompt}
        if self._generation_config is not None:
            request["config"] = self._generation_config
        wait_for_model_request_slot()
        response = self.client.models.generate_content(**request)
        action = (getattr(response, "text", "") or "").strip().lower()
        return {
            "action": action,
            "model": self.model,
            "strategy": self.strategy,
            "prompt_version": PROMPT_VERSION,
            "usage": self._usage(response),
        }
