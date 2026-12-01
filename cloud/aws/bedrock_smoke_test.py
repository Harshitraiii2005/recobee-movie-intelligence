"""Runnable Bedrock integration stub: summarise one title with Claude on Amazon Bedrock.

Prereqs: AWS credentials (aws configure), Bedrock model access enabled for the model in your region
(Console > Bedrock > Model access), and IAM permission bedrock:InvokeModel on that model.
Run:   AWS_REGION=us-east-1 python cloud/aws/bedrock_smoke_test.py "Annabelle"
Cost:  one call ~ 850 tokens on Claude 3 Haiku ~ USD 0.0005.
The output passes through the same quality checks as the mock provider; on failure the template fallback is used.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import pandas as pd  # noqa: E402

from src.config import load_config  # noqa: E402
from src.llm.run_samples import benchmarks  # noqa: E402
from src.llm.summary import BedrockProvider, build_input, summarize  # noqa: E402

title = sys.argv[1] if len(sys.argv) > 1 else "Annabelle"
cfg = load_config()
df = pd.read_json(cfg["paths"]["processed_dir"] / "movie_features.json").merge(
    pd.read_csv(cfg["paths"]["processed_dir"] / "model_scores.csv")[["movie_id", "hit_probability_oof"]], on="movie_id", how="left")
row = df[df.movie_name == title].iloc[0].to_dict()
provider = BedrockProvider(os.getenv("BEDROCK_MODEL_ID", cfg["llm"]["bedrock_model_id"]), os.getenv("AWS_REGION"))
res = summarize(build_input(row, benchmarks(df)), provider)
print(json.dumps({"provider": res.provider, "checks_passed": res.checks_passed, "problems": res.problems, "output": res.output}, indent=1))
