.PHONY: install install-dev all pipeline eda model llm test dashboard lint deploy teardown \
        tf-init tf-plan tf-apply tf-destroy tf-test tf-test-failure tf-check docker-build docker-run zip
SHELL := /bin/bash
TF = terraform -chdir=infra/terraform
EVIDENCE = cloud/aws/evidence

install:  ; pip install -r requirements.txt
install-dev: ; pip install -r requirements-dev.txt
all: pipeline eda model llm test
pipeline: ; python -m src.pipeline
eda:      ; python -m src.eda.run_eda
model:    ; python -m src.models.train
llm:      ; python -m src.llm.run_samples
test:     ; python -m pytest -q tests
dashboard:; streamlit run dashboard/app.py
lint:     ; ruff check . && $(TF) fmt -check -recursive && bash -n cloud/aws/*.sh

# ---- AWS slice, primary path: Terraform (see infra/terraform/README.md and docs/DEPLOY_CHECKLIST.md)
tf-init:    ; $(TF) init
tf-plan:    ; $(TF) plan -out=tfplan   # review it; tf-apply applies exactly this plan
tf-apply:   ; mkdir -p $(EVIDENCE) && set -o pipefail && $(TF) apply -no-color tfplan | tee $(EVIDENCE)/terraform_apply.txt
tf-destroy: ; $(TF) destroy
tf-test:    ; mkdir -p $(EVIDENCE) && $(TF) state list | tee $(EVIDENCE)/terraform_state_list.txt && \
              $(TF) output -no-color > $(EVIDENCE)/terraform_outputs.txt && \
              AWS_REGION=$$($(TF) output -raw region) bash cloud/aws/smoke_test.sh "$$($(TF) output -raw bucket_name)" "$$($(TF) output -raw function_name)"
tf-test-failure: ; AWS_REGION=$$($(TF) output -raw region) bash cloud/aws/smoke_test.sh --failure "$$($(TF) output -raw bucket_name)" "$$($(TF) output -raw function_name)"
# Offline checks, no AWS credentials needed (also run in CI)
tf-check:   ; $(TF) fmt -check -recursive && $(TF) init -backend=false -input=false >/dev/null && $(TF) validate && $(TF) test

# ---- AWS slice, no-Terraform fallback (bash + AWS CLI)
deploy:   ; bash cloud/aws/deploy.sh
teardown: ; bash cloud/aws/teardown.sh

# ---- Dashboard container (path to App Runner / Cloud Run)
docker-build: ; docker build -t recobee-dashboard .
docker-run:   docker-build ; docker run --rm -p 8501:8501 recobee-dashboard

# ---- Submission zip, one folder above the repo. Leaves out local state, caches, secrets and tfvars (your email).
ZIP = ../recobee-movie-intelligence-HarshitRai.zip
zip: ; rm -f $(ZIP) && cd .. && zip -qr $(notdir $(ZIP)) $(notdir $(CURDIR)) -x '*/.git/*' '*/.venv/*' '*/.terraform/*' '*.tfstate*' \
        '*/.env' '*.tfvars' '*/tfplan' '*/__pycache__/*' '*/.pytest_cache/*' '*/.ruff_cache/*' '*/infra/terraform/build/*' '*.DS_Store' \
        && ls -lh $(notdir $(ZIP))
