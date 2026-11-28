
'''import pandas as pd
import matplotlib.pyplot as plt
from pathlib import Path

file_path = "all_scenarios_preliminary_analysis.xlsx"
output_dir = Path("figures")
output_dir.mkdir(exist_ok=True)

overall = pd.read_excel(file_path, sheet_name="Overall valid runs")

conditions = overall["Condition"].tolist()

charts = [
    ("Success rate (%)", "Success Rate Comparison", "Success rate (%)", "success_rate.png"),
    ("Navigation failures", "Navigation Failures Comparison", "Number of failures", "navigation_failures.png"),
    ("Blocked-move rejections (total)", "Blocked-Move Rejections Comparison", "Number of rejections", "blocked_rejections.png")
]

for metric, title, ylabel, filename in charts:
    values = overall[metric].tolist()

    plt.figure(figsize=(7, 5))
    bars = plt.bar(conditions, values)

    plt.title(title)
    plt.ylabel(ylabel)
    plt.xlabel("Map condition")
    plt.bar_label(bars, fmt="%.2f" if "rate" in metric.lower() else "%g")
    plt.tight_layout()
    plt.savefig(output_dir / filename, dpi=300)
    plt.close()

print("Graphs saved successfully in the figures folder:")
for _, _, _, filename in charts:
    print(output_dir / filename)'''
    
'''import pandas as pd #mathematical analysis

file_path = "all_scenarios_preliminary_analysis.xlsx"

raw = pd.read_excel(file_path, sheet_name="All raw run records")
pairs = pd.read_excel(file_path, sheet_name="Pair quality")

print("\nOVERALL SUCCESS RATES")
valid = raw[raw["status"].isin(["success", "navigation_failure"])].copy()

for condition, group in valid.groupby("condition"):
    total = len(group)
    successes = (group["status"] == "success").sum()
    failures = (group["status"] == "navigation_failure").sum()
    rate = successes / total * 100 if total else 0

    print(f"\n{condition}")
    print(f"Valid runs: {total}")
    print(f"Successes: {successes}")
    print(f"Navigation failures: {failures}")
    print(f"Success rate: {rate:.2f}%")

print("\nBLOCKED-MOVE REJECTION REDUCTION")
totals = valid.groupby("condition")["blocked_move_rejections"].sum()

stale = totals.get("stale_map", 0)
updated = totals.get("updated_map", 0)

print(f"Stale map rejections: {stale}")
print(f"Updated map rejections: {updated}")

if stale:
    reduction = (stale - updated) / stale * 100
    print(f"Reduction: {reduction:.2f}%")

print("\nPAIR QUALITY")
print(f"Total pairs: {len(pairs)}")
print(f"Pairs with technical failures: {pairs['has_technical_failure'].sum()}")
print(
    "Pairs with both runs navigation-valid: "
    f"{pairs['all_runs_navigation_valid'].sum()}"
)

print("\nSCENARIO-LEVEL RESULTS")
scenario = valid.groupby(
    ["scenario_id", "scenario_name", "condition"]
).agg(
    valid_runs=("status", "size"),
    successful_runs=("success", "sum"),
    blocked_rejections=("blocked_move_rejections", "sum")
).reset_index()

scenario["success_rate_percent"] = (
    scenario["successful_runs"] / scenario["valid_runs"] * 100
)

print(scenario.to_string(index=False))'''
 

import pandas as pd

file_path = "all_scenarios_preliminary_analysis.xlsx"

df = pd.read_excel(file_path, sheet_name="All raw run records")

valid = df[df["status"].isin(["success", "navigation_failure"])].copy()

valid["successful"] = valid["status"].eq("success")

pivot_success = valid.pivot(
    index="pair_id",
    columns="condition",
    values="successful"
)

complete_success = pivot_success.dropna(
    subset=["stale_map", "updated_map"]
)

both_success = (
    complete_success["stale_map"] & complete_success["updated_map"]
).sum()

stale_only = (
    complete_success["stale_map"] & ~complete_success["updated_map"]
).sum()

updated_only = (
    ~complete_success["stale_map"] & complete_success["updated_map"]
).sum()

both_failed = (
    ~complete_success["stale_map"] & ~complete_success["updated_map"]
).sum()

print("MATCHED-PAIR SUCCESS COMPARISON")
print(f"Complete valid pairs: {len(complete_success)}")
print(f"Both succeeded: {both_success}")
print(f"Stale succeeded, updated failed: {stale_only}")
print(f"Updated succeeded, stale failed: {updated_only}")
print(f"Both failed: {both_failed}")

rejections = valid.pivot(
    index="pair_id",
    columns="condition",
    values="blocked_move_rejections"
).dropna(subset=["stale_map", "updated_map"])

rejections["reduction"] = (
    rejections["stale_map"] - rejections["updated_map"]
)

print("\nMATCHED-PAIR BLOCKED-MOVE REJECTIONS")
print(f"Pairs compared: {len(rejections)}")
print(f"Mean stale rejections: {rejections['stale_map'].mean():.2f}")
print(f"Mean updated rejections: {rejections['updated_map'].mean():.2f}")
print(f"Mean paired reduction: {rejections['reduction'].mean():.2f}")
print(f"Pairs with fewer rejections on updated map: {(rejections['reduction'] > 0).sum()}")
print(f"Pairs with equal rejections: {(rejections['reduction'] == 0).sum()}")
print(f"Pairs with more rejections on updated map: {(rejections['reduction'] < 0).sum()}")

print("\nPAIRED RESULTS BY SCENARIO")
scenario_ids = valid["scenario_id"].unique()

for scenario_id in sorted(scenario_ids):
    scenario = valid[valid["scenario_id"] == scenario_id]

    wide = scenario.pivot(
        index="pair_id",
        columns="condition",
        values="blocked_move_rejections"
    ).dropna(subset=["stale_map", "updated_map"])

    if len(wide) == 0:
        continue

    differences = wide["stale_map"] - wide["updated_map"]

    print(
        f"Scenario {scenario_id}: "
        f"{len(wide)} pairs, "
        f"mean reduction = {differences.mean():.2f}"
    )
