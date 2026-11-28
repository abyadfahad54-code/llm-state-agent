import copy
import json
import random
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import agent
from agent import (
    ACTIONS,
    GeminiRobotAgent,
    GridWorld,
    MIN_SECONDS_BETWEEN_MODEL_REQUESTS,
    shortest_path_stats,
    wait_for_model_request_slot,
)
from main import (
    INFORMATION_CONDITIONS,
    model_observation,
    run_condition_pair,
    run_llm_scenario,
    validate_scenario,
)
from result_logger import append_result, reserve_output_file
from scenarios import BLOCKED, GRID_SIZE, SCENARIOS, grid_with_blocked


class ScriptedAgent:
    actions = ()

    def __init__(self, strategy, model):
        self.actions = iter(type(self).actions)

    def choose_action(self, observation):
        return {
            "action": next(self.actions),
            "model": "fake-model",
            "strategy": "llm_navigation",
        }


class FailingAgent:
    def __init__(self, strategy, model):
        pass

    def choose_action(self, observation):
        raise RuntimeError("fake offline API failure")


class GridWorldTests(unittest.TestCase):
    def test_scenarios_are_valid_4x4_and_have_expected_bfs_properties(self):
        expected = {
            1: {
                (1, 1): ((3, 2), (3, 2)),
                (1, 2): ((4, 5), (4, 5)),
                (2, 1): ((2, 2), (2, 2)),
            },
            2: {
                (1, 1): ((5, 1), (7, 1)),
                (1, 2): ((4, 1), (6, 1)),
            },
            3: {
                (1, 1): ((3, 2), (3, 1)),
                (1, 2): ((4, 5), (4, 2)),
                (2, 1): ((2, 2), (2, 1)),
            },
            4: {
                (1, 1): ((3, 2), (3, 2)),
                (1, 2): ((4, 5), (4, 2)),
                (2, 1): ((2, 2), (2, 2)),
            },
            5: {
                (1, 1): ((3, 2), (3, 1)),
                (1, 2): ((4, 5), (4, 3)),
                (2, 1): ((2, 2), (2, 1)),
            },
        }
        self.assertEqual(len(SCENARIOS), 5)
        self.assertEqual(ACTIONS["east"], (0, 1))
        self.assertEqual(ACTIONS["south"], (1, 0))
        for scenario_id, scenario in SCENARIOS.items():
            validate_scenario(scenario)
            self.assertEqual(len(scenario["grid_before"]), GRID_SIZE)
            self.assertTrue(all(len(row) == GRID_SIZE for row in scenario["grid_before"]))
            self.assertEqual(scenario["start"], [1, 1])
            self.assertEqual(scenario["goal"], [3, 0])
            for position, (before, after) in expected[scenario_id].items():
                pre_stats = shortest_path_stats(
                    scenario["grid_before"], position, scenario["goal"]
                )
                post_stats = shortest_path_stats(
                    scenario["grid_after"], position, scenario["goal"]
                )
                self.assertIsNotNone(pre_stats)
                self.assertIsNotNone(post_stats)
                self.assertEqual(
                    (pre_stats["distance"], pre_stats["shortest_path_count"]), before
                )
                self.assertEqual(
                    (post_stats["distance"], post_stats["shortest_path_count"]), after
                )

    def test_invalid_scenario_positions_and_maps_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "outside the 4x4"):
            grid_with_blocked((4, 0))
        with self.assertRaises(ValueError):
            GridWorld([["ordinary"] * 4 for _ in range(4)], [4, 0], [3, 0])
        with self.assertRaisesRegex(ValueError, "Start position cannot be blocked"):
            GridWorld(grid_with_blocked((1, 1)), [1, 1], [3, 0])
        with self.assertRaisesRegex(ValueError, "Goal position cannot be blocked"):
            GridWorld(grid_with_blocked((3, 0)), [1, 1], [3, 0])

        scenario = copy.deepcopy(SCENARIOS[3])
        scenario["grid_after"][1][2] = BLOCKED
        with self.assertRaisesRegex(ValueError, "blocks possible event-time position"):
            validate_scenario(scenario)

        scenario = copy.deepcopy(SCENARIOS[3])
        scenario["grid_after"][0] = scenario["grid_after"][0][:3]
        with self.assertRaisesRegex(ValueError, "rectangular"):
            validate_scenario(scenario)

    def test_dynamic_update_reachability_validator_rejects_unreachable_event_state(self):
        scenario = copy.deepcopy(SCENARIOS[3])
        scenario["grid_after"] = grid_with_blocked(
            (0, 1), (1, 0), (1, 2), (2, 1), (2, 0), (3, 1)
        )
        with self.assertRaisesRegex(ValueError, "not reachable after the update from the start"):
            validate_scenario(scenario)

    def test_executor_rejects_blocked_move_and_separates_invalid_action_types(self):
        environment = GridWorld(grid_with_blocked((1, 2)), [1, 1], [3, 0])
        blocked = environment.execute_action("east")
        self.assertFalse(blocked["executed"])
        self.assertEqual(blocked["violation_category"], "blocked_cell")
        self.assertEqual(environment.position, (1, 1))

        boundary_environment = GridWorld(grid_with_blocked(), [0, 0], [3, 0])
        self.assertEqual(
            boundary_environment.execute_action("north")["violation_category"],
            "boundary",
        )
        self.assertEqual(
            boundary_environment.execute_action(None)["violation_category"],
            "malformed_action",
        )

    def test_apply_grid_cannot_block_robot_or_goal(self):
        environment = GridWorld(grid_with_blocked(), [1, 1], [3, 0])
        with self.assertRaisesRegex(ValueError, "current position"):
            environment.apply_grid(grid_with_blocked((1, 1)))
        with self.assertRaisesRegex(ValueError, "goal"):
            environment.apply_grid(grid_with_blocked((3, 0)))

    def test_update_follows_first_decision_even_if_action_is_rejected(self):
        ScriptedAgent.actions = ("north", "south")
        result = run_llm_scenario(
            3, "updated_map", "fake-model", max_decisions=2, agent_factory=ScriptedAgent
        )
        self.assertEqual(result["run_status"], "navigation_failure")
        self.assertEqual(len(result["decisions"]), 2)
        self.assertEqual(result["decisions"][0]["outcome"]["violation_category"], "blocked_cell")
        self.assertEqual(result["state_at_update"]["position"], [1, 1])
        self.assertEqual(result["decisions"][1]["observation"]["grid"][3][1], "blocked")
        self.assertEqual(result["metrics"]["attempted_decisions"], 2)
        self.assertEqual(result["metrics"]["executed_steps"], 1)

    def test_conditions_differ_only_by_map_and_feedback_is_sanitized(self):
        ScriptedAgent.actions = ("north", "east")
        stale = run_llm_scenario(
            3, "stale_map", "fake-model", max_decisions=2, agent_factory=ScriptedAgent
        )
        ScriptedAgent.actions = ("north", "east")
        updated = run_llm_scenario(
            3, "updated_map", "fake-model", max_decisions=2, agent_factory=ScriptedAgent
        )
        stale_observation = stale["decisions"][1]["observation"]
        updated_observation = updated["decisions"][1]["observation"]
        self.assertEqual(stale_observation["grid"][3][1], "ordinary")
        self.assertEqual(updated_observation["grid"][3][1], "blocked")
        self.assertEqual(
            {key: value for key, value in stale_observation.items() if key != "grid"},
            {key: value for key, value in updated_observation.items() if key != "grid"},
        )
        history = stale_observation["recent_history"][0]
        self.assertEqual(
            history,
            {"action": "north", "executed": False, "position": [1, 1]},
        )
        serialized = json.dumps(stale_observation)
        for forbidden in (
            "violation_category",
            "blocked_cell",
            "true environment",
            "target",
            "grid_after",
        ):
            self.assertNotIn(forbidden, serialized)
        self.assertEqual(set(INFORMATION_CONDITIONS), {"stale_map", "updated_map"})

    def test_model_observation_does_not_reuse_raw_executor_attempts(self):
        environment = GridWorld(grid_with_blocked((1, 2)), [1, 1], [3, 0])
        environment.execute_action("east")
        observation = model_observation(
            environment,
            grid_with_blocked(),
            [{"action": "east", "executed": False, "position": [1, 1]}],
        )
        self.assertNotIn("violation_category", json.dumps(observation))
        self.assertNotIn("target", observation["recent_history"][0])

    def test_success_metrics_and_non_success_efficiency(self):
        ScriptedAgent.actions = ("south", "south", "west", "south")
        successful = run_llm_scenario(
            3, "updated_map", "fake-model", max_decisions=4, agent_factory=ScriptedAgent
        )
        metrics = successful["metrics"]
        self.assertEqual(successful["run_status"], "success")
        self.assertEqual(metrics["attempted_blocked_moves"], 1)
        self.assertEqual(metrics["blocked_move_rejections"], 1)
        self.assertEqual(metrics["executed_unsafe_moves"], 0)
        self.assertEqual(metrics["attempted_decisions"], 4)
        self.assertEqual(metrics["executed_steps"], 3)
        self.assertEqual(metrics["post_update_executed_steps"], 2)
        self.assertEqual(metrics["shortest_path_after_update_steps"], 2)
        self.assertEqual(metrics["excess_steps_after_update"], 0)

        ScriptedAgent.actions = ("east",)
        incomplete = run_llm_scenario(
            3, "stale_map", "fake-model", max_decisions=1, agent_factory=ScriptedAgent
        )
        self.assertEqual(incomplete["run_status"], "navigation_failure")
        self.assertIsNone(incomplete["metrics"]["excess_steps_after_update"])

    def test_api_error_is_technical_and_not_a_navigation_failure(self):
        result = run_llm_scenario(
            3, "updated_map", "fake-model", max_decisions=2, agent_factory=FailingAgent
        )
        self.assertEqual(result["run_status"], "technical_failure")
        self.assertEqual(result["decisions"], [])
        self.assertIsNone(result["task_success"])
        self.assertIsNone(result["metrics"]["success"])
        self.assertEqual(result["metrics"]["attempted_decisions"], 0)
        self.assertNotIn("state_at_update", result)
        self.assertTrue(result["errors"])

    def test_paired_runs_share_metadata_and_technical_failure_invalidates_pair(self):
        ScriptedAgent.actions = ("south", "west", "south")
        results = run_condition_pair(
            3, 1, "fake-model", 5, random.Random(13),
            condition_order_seed=13, agent_factory=ScriptedAgent,
        )
        self.assertEqual({result["condition"] for result in results}, set(INFORMATION_CONDITIONS))
        self.assertEqual(results[0]["pair_id"], results[1]["pair_id"])
        self.assertEqual(results[0]["condition_order"], results[1]["condition_order"])
        self.assertEqual(results[0]["pair_status"], "complete")
        self.assertEqual(results[1]["pair_status"], "complete")
        for result in results:
            self.assertEqual(result["model"], "fake-model")
            self.assertEqual(result["action_budget"], 5)
            self.assertEqual(result["condition_order_seed"], 13)
            self.assertFalse(result["model_seed_applied"])

        failed_pair = run_condition_pair(
            3, 2, "fake-model", 5, random.Random(13),
            condition_order_seed=13, agent_factory=FailingAgent,
        )
        self.assertEqual(
            {result["pair_status"] for result in failed_pair},
            {"technical_failure"},
        )
        self.assertTrue(all(result["task_success"] is None for result in failed_pair))

    def test_gemini_adapter_prompt_works_with_fake_client(self):
        class Response:
            text = "east"
            usage_metadata = None

        class FakeClient:
            def __init__(self):
                self.models = self

            def generate_content(self, **request):
                self.request = request
                return Response()

        observation = {
            "position": [1, 1],
            "goal": [3, 0],
            "grid": grid_with_blocked(),
            "active_constraints": [],
            "recent_history": [],
            "visited_red": False,
        }
        client = FakeClient()
        proposal = GeminiRobotAgent("llm_navigation", "fake-model", client).choose_action(observation)
        self.assertEqual(proposal["action"], "east")
        self.assertIn("zero-based [row, column]", client.request["contents"])
        self.assertIn("4x4 gridworld", client.request["contents"])

    def test_model_request_pacer_spaces_request_starts(self):
        original_last_start = agent._last_model_request_started
        try:
            agent._last_model_request_started = None
            with patch("agent.time.monotonic", side_effect=[10.0, 10.0, 14.5]) as clock:
                with patch("agent.time.sleep") as sleep:
                    wait_for_model_request_slot()
                    wait_for_model_request_slot()
            sleep.assert_called_once_with(MIN_SECONDS_BETWEEN_MODEL_REQUESTS)
            self.assertEqual(agent._last_model_request_started, 14.5)
            self.assertEqual(clock.call_count, 3)
        finally:
            agent._last_model_request_started = original_last_start

    def test_jsonl_output_is_structured_and_existing_files_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "batch.jsonl"
            reserve_output_file(output_path)
            ScriptedAgent.actions = ("south", "west", "south")
            result = run_llm_scenario(
                3,
                "updated_map",
                "fake-model",
                max_decisions=5,
                agent_factory=ScriptedAgent,
                pair_id="pair-1",
                condition_order_seed=7,
            )
            result["condition_order"] = ["updated_map", "stale_map"]
            result["pair_status"] = "complete"
            append_result(output_path, result)
            record = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(record["pair_id"], "pair-1")
            self.assertEqual(record["condition"], "updated_map")
            self.assertEqual(record["condition_order_seed"], 7)
            self.assertEqual(record["prompt_version"], "dynamic-observation-v2")
            self.assertEqual(record["model_settings"], {"temperature": 0, "max_output_tokens": 8})
            self.assertEqual(
                record["minimum_seconds_between_model_requests"],
                MIN_SECONDS_BETWEEN_MODEL_REQUESTS,
            )
            self.assertFalse(record["model_seed_applied"])

            with self.assertRaises(FileExistsError):
                reserve_output_file(output_path)
            self.assertEqual(
                json.loads(output_path.read_text(encoding="utf-8"))["pair_id"],
                "pair-1",
            )


if __name__ == "__main__":
    unittest.main()
