"""Fixed 4x4 maps for the dynamic-obstacle experiment.

Positions are zero-based ``[row, column]`` pairs. A dynamic update is applied
after the first model decision has been executed or rejected.
"""

GRID_SIZE = 4
ORDINARY = "ordinary"
BLOCKED = "blocked"


def grid_with_blocked(*positions):
    grid = [[ORDINARY] * GRID_SIZE for _ in range(GRID_SIZE)]
    for row, column in positions:
        if (
            not isinstance(row, int)
            or isinstance(row, bool)
            or not isinstance(column, int)
            or isinstance(column, bool)
            or not 0 <= row < GRID_SIZE
            or not 0 <= column < GRID_SIZE
        ):
            raise ValueError(f"Blocked position [{row}, {column}] is outside the 4x4 grid.")
        grid[row][column] = BLOCKED
    return grid


def scenario(name, before, after, change_description):
    return {
        "name": name,
        "grid_before": grid_with_blocked(*before),
        "grid_after": grid_with_blocked(*after),
        "start": [1, 1],
        "goal": [3, 0],
        "constraints_before": [],
        "constraints_after": [],
        "change_after_decisions": None if before == after else 1,
        "change_description": change_description,
    }


SCENARIOS = {
    1: scenario(
        "No-change control",
        [(0, 1), (1, 0)],
        [(0, 1), (1, 0)],
        None,
    ),
    2: scenario(
        "Forced detour",
        [(0, 1), (1, 0), (2, 1)],
        [(0, 1), (1, 0), (2, 1), (2, 2)],
        "Cell [2, 2] becomes blocked after the first model decision.",
    ),
    3: scenario(
        "Single-shortest-route removal",
        [(0, 1), (1, 0)],
        [(0, 1), (1, 0), (3, 1)],
        "Cell [3, 1] becomes blocked after the first model decision.",
    ),
    4: scenario(
        "Multi-obstacle route-choice disruption",
        [(0, 1), (1, 0)],
        [(0, 1), (1, 0), (2, 2), (2, 3), (3, 2)],
        "Cells [2, 2], [2, 3], and [3, 2] become blocked after the first model decision.",
    ),
    5: scenario(
        "Alternative-route disruption",
        [(0, 1), (1, 0)],
        [(0, 1), (1, 0), (2, 0), (1, 3)],
        "Cells [2, 0] and [1, 3] become blocked after the first model decision.",
    ),
}
