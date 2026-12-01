"""Baseline entry: a random cut (it should lose to the bar)."""
import json, random, sys
job = json.loads(sys.stdin.read())
rng = random.Random(job["seed"])
print(json.dumps({"assignment": [rng.randint(0, 1) for _ in range(job["n"])]}))
