
import pandas as pd
from scipy.stats import wilcoxon, binomtest

file_path = "all_scenarios_preliminary_analysis.xlsx"
df = pd.read_excel(file_path, sheet_name="All raw run records")

valid = df[df["status"].isin(["success", "navigation_failure"])].copy()

success = valid.pivot(
    index="pair_id",
    columns="condition",
    values="success"
).dropna(subset=["stale_map", "updated_map"])

stale_success = success["stale_map"].astype(bool)
updated_success = success["updated_map"].astype(bool)

stale_only = int((stale_success & ~updated_success).sum())
updated_only = int((~stale_success & updated_success).sum())

print("PAIRED NAVIGATION SUCCESS")
print(f"Stale-only successes: {stale_only}")
print(f"Updated-only successes: {updated_only}")

if stale_only + updated_only == 0:
    print("McNemar exact test: no discordant pairs; no evidence of a difference.")
else:
    result = binomtest(
        updated_only,
        stale_only + updated_only,
        p=0.5
    )
    print(f"Exact paired binary test p-value: {result.pvalue:.4f}")

rejections = valid.pivot(
    index="pair_id",
    columns="condition",
    values="blocked_move_rejections"
).dropna(subset=["stale_map", "updated_map"])

differences = rejections["stale_map"] - rejections["updated_map"]

print("\nBLOCKED-MOVE REJECTION DIFFERENCES")
print(f"Complete pairs: {len(differences)}")
print(f"Mean difference: {differences.mean():.3f}")
print(f"Median difference: {differences.median():.3f}")
print(f"Pairs with positive reduction: {(differences > 0).sum()}")
print(f"Pairs with no change: {(differences == 0).sum()}")
print(f"Pairs with negative reduction: {(differences < 0).sum()}")

nonzero = differences[differences != 0]

if len(nonzero) > 0:
    result = wilcoxon(
        nonzero,
        alternative="two-sided",
        method="exact"
    )
    print(f"Wilcoxon signed-rank p-value: {result.pvalue:.4f}")
else:
    print("Wilcoxon test: all paired differences are zero.")
