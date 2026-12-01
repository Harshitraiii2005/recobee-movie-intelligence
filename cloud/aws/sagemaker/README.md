# SageMaker integration stub (not deployed: avoids paid instance hours)

`train_entry.py` is the entry point for a **SageMaker Processing job** that uses the AWS-managed scikit-learn container
(`sagemaker-scikit-learn:1.2-1-cpu-py3`). The Step Functions state `TrainOrScore` calls it. Inputs and outputs:

| Path in container | S3 | Contents |
|---|---|---|
| `/opt/ml/processing/input/features/` | `s3://<bucket>/processed/features/` | `movie_features.json` |
| `/opt/ml/processing/code/` | `s3://<bucket>/code/<git-sha>/` | this repo's `src/` |
| `/opt/ml/processing/output/model/` | `s3://<bucket>/models/<run-id>/` | `hit_model.joblib`, `model_report.json`, `model_card.json`, `model_scores.csv` (model versioning = run-id prefix, S3 versioning and the model card with artifact SHA-256 and data hashes; a model-registry entry is the next step) |

Run locally exactly as the container would:
```bash
SM_INPUT=data/processed SM_OUTPUT=/tmp/sm_out python cloud/aws/sagemaker/train_entry.py
```
Cost if launched: ml.t3.medium at about USD 0.05/hour, and a run takes under 2 minutes. Scoring stays batch; no always-on endpoint.
