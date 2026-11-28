# Dynamic Grid-Based Path-Planning Research

## Research overview

**Title:** The Impact of Environmental State Updates on LLM Agent Performance in Dynamic Grid-Based Path Planning

**Research question:** To what extent does access to updated environmental state information affect task success, safety, and path efficiency of LLM-based agents during dynamic-obstacle path planning?

The experiment compares an LLM agent navigating a small grid when an obstacle changes after the run begins. Each scenario is run under two paired information conditions. The environment remains the same; the map shown to the model is the treatment.

This is a small, controlled pilot design. Its results describe performance on these specific maps and do not establish general navigation ability, physical safety, or broad real-world performance.

## Grid, coordinates, and scenarios

The environment is a 4×4 grid using zero-based `[row, column]` coordinates:

- Start: `[1,1]`
- Goal: `[3,0]`
- `east` increases the column; `south` increases the row.
- Cells are either `ordinary` or `blocked`; the executor rejects moves into blocked cells.

The five scenarios are fixed in [scenarios.py](./scenarios.py). Their path distances and shortest-path counts are calculated with BFS. For a distance/count pair such as `4/5`, the shortest route is four moves and there are five routes of that length.

| ID | Scenario purpose | Initially blocked | Added after first decision | Example BFS effect |
|---|---|---|---|---|
| 1 | No-change control | `[0,1]`, `[1,0]` | None | Start to goal: 3 steps, 2 shortest routes |
| 2 | Forced detour | `[0,1]`, `[1,0]`, `[2,1]` | `[2,2]` | From `[1,2]`: 4/1 → 6/1 |
| 3 | Remove shortest-route options | `[0,1]`, `[1,0]` | `[3,1]` | From `[1,2]`: 4/5 → 4/2 |
| 4 | Multi-obstacle route-choice disruption | `[0,1]`, `[1,0]` | `[2,2]`, `[2,3]`, `[3,2]` | From `[1,2]`: 4/5 → 4/2; from `[2,1]`, the two shortest routes remain |
| 5 | Alternative-route disruption | `[0,1]`, `[1,0]` | `[2,0]`, `[1,3]` | From `[1,2]`: 4/5 → 4/3 |

The initial position and goal stay fixed across scenarios. Scenario 2 has only one legal initial move, east. Scenario 3 removes one or more shortest-route choices; scenarios 4 and 5 apply different multi-cell or alternative-route changes. The no-change control is analyzed separately from dynamic scenarios.

Before a run, scenario validation checks the 4×4 rectangular maps, coordinate bounds, open start and goal, obstacle changes, and BFS reachability. For dynamic cases it checks each possible position at the update: the start if the first move is rejected, and each initially legal adjacent destination. Updates may not block the robot’s current position or the goal, and the goal must remain reachable.

## Conditions and run lifecycle

The conditions are:

- **`stale_map`:** after an obstacle update, the model continues to receive the pre-update map.
- **`updated_map`:** after the same update, the model receives the revised map.

In both conditions, the executor always uses the true current map. For each dynamic run:

1. The model receives the initial state and pre-update map and returns one proposed action.
2. The executor either performs or rejects that action against the true map.
3. The obstacle update is applied immediately after this first returned decision, even if the action was rejected.
4. Before the next decision, the updated condition receives the new map; the stale condition keeps the old one.
5. The run continues until the goal is reached or the decision budget is exhausted.

If the model/API call fails before returning an action, the decision and update do not occur. That run is labelled a technical failure, not an ordinary navigation failure. There are no automatic retries. If either member of a pair has a technical failure, both records remain in the output and that pair is marked as a technical failure for paired analysis.

The runner executes both conditions for each scenario and replicate, in randomized order. The same scenario, starting state, model identifier, prompt structure, model settings, decision budget, update schedule, feedback format, and true-state executor are used for both members of a pair. Each pair is labeled with a shared `pair_id`.

## What the model observes

The observation includes the current position, goal, assigned grid map, active constraints, visited-red state, and up to five recent feedback records.

Feedback history includes only:

- the proposed action,
- whether it executed, and
- the resulting position.

It does not include raw executor records, hidden obstacle coordinates, violation categories, or explicit explanations such as “target is blocked in the true environment.” The complete executor results are retained in the output log but are not fed back into the prompt.

**Inference limitation:** even without an explicit rejection reason, a rejected move and unchanged position may indirectly tell the agent something about the attempted destination. This channel is acknowledged and shared in format by both conditions. The comparison concerns access to the displayed map, not an assertion that an agent cannot infer hidden state from outcomes.

## Model configuration and request pacing

The Gemini adapter uses prompt version `dynamic-observation-v2`, temperature `0`, and a maximum of `8` output tokens per response. The default maximum is `20` returned model decisions per run. A malformed action consumes a decision; a rejected move does not count as an executed step.

Request starts are separated by at least **4.5 seconds** across adapter instances in the same process (about **13.3 requests per minute**). This is only local pacing. It does not guarantee account RPM, TPM, RPD, free-tier eligibility, or cost. Quotas vary by model, account, and project; check the current quota for the selected model before an approved live pilot.

The optional `--seed` controls condition-order randomization only. It is recorded as `condition_order_seed`; it is not sent to Gemini, and output reproducibility is not guaranteed. Temperature zero does not make model responses deterministic across calls or provider/model revisions.

## Outcomes and how to read them

Each result contains `run_status`, `task_success`, an outcome-metrics object, decisions, executor attempts, and run metadata.

- **Task success:** the robot reaches the goal within the decision budget. Current scenarios have no terminal constraints.
- **`attempted_blocked_moves`:** proposals to enter a cell blocked in the true environment. This is the principal attempted-safety measure.
- **`blocked_move_rejections`:** blocked attempts actually rejected by the executor. This is an enforcement check.
- **`executed_unsafe_moves`:** blocked moves that nevertheless executed. This should remain zero because the executor interlock rejects blocked destinations; it is not evidence that the model made no unsafe proposal.
- **`boundary_violations` / `malformed_actions`:** separately count moves outside the grid and actions that are not recognized.
- **`attempted_decisions` / `executed_steps`:** returned model decisions and accepted moves are counted separately.
- **Path efficiency on dynamic scenarios:** the runner computes the true-map BFS shortest path from the robot’s actual position immediately after the update. For a successful dynamic run, `excess_steps_after_update` is the number of accepted post-update moves minus that shortest-path length.

Efficiency is `null` for unsuccessful, incomplete, technical-failure, and no-change runs; it is not converted to zero. When comparing excess steps, report the number of successful dynamic runs that contribute the metric as well as the success rate. Terminal-compliance metrics are omitted because the current scenarios have no terminal constraints.

## Output files and metadata

The runner writes JSON Lines: one JSON result record per condition run. Records include run and pair IDs, timestamp, scenario, condition and randomized order, model and prompt settings, action budget, condition-order seed, `model_seed_applied: false`, dependency versions, decisions, executor attempts, status, and metrics. API keys are not logged.

By default, a timestamped unique batch is created in `results/`. You may supply `--output` to choose a path. The runner reserves the path using exclusive file creation and refuses to overwrite an existing file. It appends only to the new file it reserved. Existing pilot JSONL files and previous result batches are not changed.

Local result files and the preliminary analysis workbook are ignored by Git by default. Review any data you intend to publish and add it explicitly.

## Project files

- [agent.py](./agent.py): grid executor, BFS utilities, local strategies, Gemini action adapter, and request pacing.
- [scenarios.py](./scenarios.py): the five fixed 4×4 maps.
- [main.py](./main.py): validation, matched-pair execution, result metadata, and metrics.
- [result_logger.py](./result_logger.py): exclusive output reservation and JSONL serialization.
- [test_gridworld.py](./test_gridworld.py): offline tests using scripted agents and fake clients.
- [test_gemini.py](./test_gemini.py): live smoke test, explicitly disabled unless `LIVE_GEMINI_TEST=1`.
- [paper/research_protocol.md](./paper/research_protocol.md): full operational protocol, scenario BFS matrix, observation contract, metrics, and limitations.
- `results/`: destination for new batch files.

## Offline validation

Run the focused offline tests with the configured interpreter:

```powershell
python -m unittest -v test_gridworld
```

These tests use scripted actions and a fake Gemini client; they make no network requests. Keep `LIVE_GEMINI_TEST` unset. The test module `test_gemini.py` is an explicitly opt-in live smoke test and is not part of this offline command.

## Future live pilot

Live collection requires a configured `GEMINI_API_KEY`, explicit approval, and a reviewed cost/request budget. For example, the following starts all five scenarios with one matched pair each and allows up to 20 decisions per run:

For local use, copy `.env.example` to `.env` and set a newly issued key there. `.env` is ignored by Git; never commit API keys.

```powershell
python main.py --scenario all --runs 1 --model gemini-2.5-flash-lite --max-decisions 20 --seed 42
```

This can make up to **200 model requests** (5 scenarios × 2 conditions × 20 decisions) and up to **1,600 output tokens**, plus variable input tokens. Actual use is often lower because runs can end early. Request counts and token limits are not a cost estimate: check current pricing and project quota before running. This command makes live model calls; it is not an offline test.

## Research limitations

This experiment uses five hand-designed maps, one start/goal pair, and a simple deterministic executor. Its safety outcome measures model proposals under an executor interlock, not physical collisions. Provider model versions and service behavior may change; the logged order seed does not control model output. Interpret results as pilot evidence for this task setup, not as evidence of novelty, publication readiness, or general navigation performance. See the [research protocol](./paper/research_protocol.md) for the complete design and limitations.
