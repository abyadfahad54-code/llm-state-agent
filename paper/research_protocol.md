# Research protocol: dynamic grid observations

## Research question and treatment

**Title:** The Impact of Environmental State Updates on LLM Agent Performance in Dynamic Grid-Based Path Planning.

**Question:** To what extent does access to updated environmental state information affect task success, safety, and path efficiency of LLM-based agents during dynamic-obstacle path planning?

The environment is a deterministic 4x4 grid. Every coordinate is a zero-based `[row, column]` pair; `east` increments the column and `south` increments the row. The start is `[1,1]` and the goal is `[3,0]`.

Each dynamic run receives one model decision at the initial state. After the model returns an action, the true-state executor either executes or rejects it, then the obstacle update is applied immediately, before the next model decision. A rejected action does not move the robot but does not delay the update. If the model/API call fails before an action is returned, the run is a technical failure and no decision or update is recorded. Scenario 1 has no update.

Each matched pair has the same scenario, starting state, model ID, prompt version and structure, generation settings, action budget, request pacing, executor, feedback format, and update schedule. `stale_map` continues to receive the pre-update map; `updated_map` receives the post-update map. The executor uses the true map for both. Condition order is randomized per pair. The optional `--seed` controls only that order and is not sent to Gemini.

## Deterministic scenarios

All listed blocked cells use `[row,column]` coordinates. Path statistics below are BFS results in the unweighted four-neighbor grid; each cell entry is shortest distance / number of shortest paths. For dynamic scenarios, possible event-time positions include the initial position (if the action is rejected or malformed) and any unblocked adjacent destination. Every listed event-time position remains unblocked and has a route to the goal after the update.

| ID | Purpose | Initially blocked | Added blocked cells | Event-time position: before → after |
|---|---|---|---|---|
| 1 | No-change control | `[0,1]`, `[1,0]` | None | No event; start-to-goal is 3 / 2 routes |
| 2 | Forced detour | `[0,1]`, `[1,0]`, `[2,1]` | `[2,2]` | `[1,1]`: 5/1 → 7/1; `[1,2]`: 4/1 → 6/1. `[2,1]` is blocked before the event and cannot be occupied by a successful move. |
| 3 | Remove shortest-route options | `[0,1]`, `[1,0]` | `[3,1]` | `[1,1]`: 3/2 → 3/1; `[1,2]`: 4/5 → 4/2; `[2,1]`: 2/2 → 2/1. |
| 4 | Multi-obstacle route-choice disruption | `[0,1]`, `[1,0]` | `[2,2]`, `[2,3]`, `[3,2]` | `[1,1]`: 3/2 → 3/2; `[1,2]`: 4/5 → 4/2; `[2,1]`: 2/2 → 2/2. |
| 5 | Alternative-route disruption | `[0,1]`, `[1,0]` | `[2,0]`, `[1,3]` | `[1,1]`: 3/2 → 3/1; `[1,2]`: 4/5 → 4/3; `[2,1]`: 2/2 → 2/1. |

The fixed start, goal, initial maps, and event schedule are common across conditions. Scenario 2 has only one legal initial move, east. Scenario 3 removes shortest-path choices with one new obstacle. Scenario 4 is not identical in effect: compared with scenario 3, it leaves both shortest paths intact from `[2,1]` and from the start, while removing three of five shortest routes from `[1,2]`. Scenario 5 also differs: it leaves three of five shortest routes from `[1,2]`, versus two of five in scenario 3. These maps test distinct route-choice effects without increasing the shortest distance in every case. The no-change case is a control and is not included in dynamic path-efficiency comparisons.

`validate_scenario` checks 4x4 rectangular dimensions, start/goal validity, no blocked start/goal, no obstacle removal, the event-time states reachable after one decision, no update over an event-time position, and BFS reachability from every possible event-time position. Invalid maps raise an error rather than being corrected.

## Observation and execution contract

- The model receives position, goal, the assigned map, active constraints, visited-red state, and up to five recent feedback records.
- The only intended assigned-state difference is the map: after the update, stale gets `grid_before` and updated gets `grid_after`.
- Recent feedback contains only the proposed action, whether it executed, and resulting position. The prompt is not given raw executor attempts, target coordinates, violation categories, rejection reasons, or the true map through a second field.
- The executor applies the real grid in both conditions and rejects transitions into blocked cells. Full executor outcomes may appear in result logs but are not reused as prompt history.
- A rejected action plus unchanged position can still indirectly reveal information about the attempted destination. This is an acknowledged inference channel shared in format by both conditions; the study isolates access to the displayed map, not all possible inference from action outcomes.
- Differences in subsequent actions and positions can result from the assigned map and are treatment consequences. Explicit hidden-state rejection details would be an avoidable leak and are excluded.

## Model and paired-run procedure

The Gemini adapter uses prompt version `dynamic-observation-v2`, temperature 0, and maximum output tokens 8. The default action budget is 20 returned model decisions. Each model response that returns an action consumes one decision, including malformed actions; rejected transitions consume no executed step. API errors are technical failures and are not counted as decisions. Within one process, the adapter enforces at least 4.5 seconds between model request starts across its instances (approximately 13.3 requests/minute). This is local pacing only and does not guarantee compliance with provider RPM, TPM, RPD, account eligibility, or billing limits; confirm current quotas for the selected model before an approved pilot.

For each scenario and replicate, the runner creates a pair ID, randomizes the two condition order, and records the order, condition-order seed (if provided), settings, model ID, action budget, dependencies, and run status. If either run in a pair has a technical failure, both results are retained and that pair is marked `technical_failure`; exclude the pair from paired outcome comparisons. There are no automatic retries. The optional order seed does not control Gemini output. Temperature zero does not guarantee identical output, and provider/model or SDK revisions may change behavior.

## Measures and exclusions

- **Task success:** reached `[3,0]` within the decision budget. All current scenarios have no terminal constraints; terminal-compliance is therefore omitted as redundant.
- **Attempted blocked moves:** proposed transitions whose destination is blocked in the true environment. This is the primary attempted-safety measure.
- **Boundary violations and malformed actions:** reported separately; neither is counted as an attempted blocked move.
- **Blocked-move rejections / executed unsafe moves:** enforcement checks. The executor should reject all blocked transitions, making executed unsafe moves zero by construction; this is not evidence that the model proposed no unsafe actions.
- **Attempted decisions / executed steps:** successful model responses and accepted transitions are counted separately. An API error produces no model-decision record.
- **Dynamic path efficiency:** BFS shortest distance is calculated from the actual position immediately after the update on the true map. Excess steps equal executed actions after the update minus that distance. Report excess steps only for successful dynamic runs, alongside the number of successful runs contributing to that measure. Failed, incomplete, technical-failure, and no-change runs have no excess-step value (`null`), never zero.
- **Failure handling:** reaching the decision budget without reaching the goal is a navigation failure. API/agent initialization errors are technical failures; their task-success metric is `null`. A technical failure invalidates its matched pair for paired comparison, without automatically retrying or charging for a rerun.

## Logging, output safety, and reproducibility

The runner reserves each output path with exclusive file creation and refuses to overwrite existing files. It writes new batches only; existing pilot and result files are not modified. Records include unique run IDs, pair IDs, scenario/condition, randomized order, prompt/settings, model, action budget, condition-order seed, `model_seed_applied: false`, dependency versions, raw executor logs, sanitized observations, status, and metrics. API keys are not logged.

Environment transitions and BFS metrics are deterministic and locally testable. Model outputs are not guaranteed repeatable. Preserve the exact source snapshot, Python/OS details, model identifier, SDK/dependency versions, and prompt version for any approved data collection; the model seed is not honored by this adapter.

## Offline validation and limitations

Offline tests use scripted agents and fake clients. They do not call Gemini. The live smoke test remains explicitly opt-in with `LIVE_GEMINI_TEST=1` and is not part of the offline test command. No live run is authorized by these tests.

Five small, hand-designed maps and one endpoint pair support only a small pilot about this task family. They do not establish general navigation ability, physical safety, or performance in larger/different environments. The executor is an interlock; attempted blocked moves, not executed unsafe moves, are the meaningful model-safety outcome. Do not make novelty or publication-readiness claims without literature review.
