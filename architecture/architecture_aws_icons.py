"""One-page production architecture with AWS icons (diagram as code), the compact twin of architecture.mmd.
Graphviz keeps every swimlane in one column (rank=same per lane), so the page stays readable at A4 landscape
width. Each node's last line states its status; the steps (1)-(8) on the arrows match README section 9.
Render (needs graphviz + `pip install diagrams`): python architecture/architecture_aws_icons.py
"""
from html import escape

from diagrams import Cluster, Diagram, Edge
from diagrams.aws.compute import AppRunner, Lambda
from diagrams.aws.cost import Budgets
from diagrams.aws.integration import SNS, SQS, StepFunctions
from diagrams.aws.management import Cloudwatch
from diagrams.aws.ml import Bedrock, Sagemaker
from diagrams.aws.security import IAMRole, SecretsManager
from diagrams.aws.storage import S3
from diagrams.onprem.ci import GithubActions
from diagrams.onprem.database import Mongodb
from diagrams.programming.language import Python

STATUS = {  # tag printed under each component, and the legend colours
    "deployed": ("DEPLOYED (Terraform)", "#1e7d3c", "#d8f0df"),
    "local": ("IMPLEMENTED, NOT DEPLOYED", "#2f5f9e", "#dde9f7"),
    "designed": ("DESIGNED ONLY", "#6b7280", "#f3f4f6"),
    "source": ("PUBLIC SOURCE", "#8a6414", "#fff7e0"),
}
LANE = {"bgcolor": "#fbfbfc", "pencolor": "#aab2bd", "fontsize": "21", "fontname": "Helvetica-Bold", "margin": "16"}
FLAT = {"constraint": "false"}  # an edge inside a lane must not push its target into another column


def node(cls, title: str, detail: str, status: str):
    """Icon node with an HTML label: bold title, detail lines, coloured status tag."""
    tag, colour, _ = STATUS[status]
    lines = [f"<b>{escape(title)}</b>"] + [escape(x) for x in detail.split("\n") if x]
    label = "<" + "<br/>".join(lines) + f'<br/><font color="{colour}" point-size="13"><b>{tag}</b></font>>'
    return cls(label, height=str(1.9 + 0.4 * len(lines)))


def same_column(lane, nodes):
    lane.dot.body.append("{rank=same; " + "; ".join(f'"{n._id}"' for n in nodes) + "}")


legend = "".join(f'<td bgcolor="{bg}" border="1" color="{fg}" cellpadding="6"><font color="{fg}"><b>{tag}</b></font></td>'
                 for tag, fg, bg in (STATUS[k] for k in ("deployed", "local", "designed")))
title = ('<<table border="0" cellspacing="10"><tr><td colspan="3"><font point-size="26"><b>Recobee movie intelligence: '
         'production workflow on AWS</b></font></td></tr><tr>' + legend + "</tr></table>>")

graph_attr = {"rankdir": "LR", "splines": "spline", "nodesep": "0.45", "ranksep": "1.5", "pad": "0.5", "newrank": "true",
              "fontname": "Helvetica", "label": title, "labelloc": "t"}
node_attr = {"fontname": "Helvetica", "fontsize": "16"}
edge_attr = {"fontname": "Helvetica", "fontsize": "16", "color": "#4a5361", "fontcolor": "#1f2933"}

with Diagram("architecture_aws_icons", filename="architecture/architecture_aws_icons", outformat="png", show=False,
             graph_attr=graph_attr, node_attr=node_attr, edge_attr=edge_attr):
    with Cluster("Sources", graph_attr=LANE) as lane:
        csm = node(Python, "UCI CSM dataset", "trailer + social stats", "source")
        tmdb = node(Python, "TMDB 5000", "metadata, cast", "source")
        api = node(Python, "TMDB / YouTube APIs", "optional live adapters", "source")
        same_column(lane, [csm, tmdb, api])

    with Cluster("Ingestion", graph_attr=LANE) as lane:
        sfn = node(StepFunctions, "Step Functions", "daily (EventBridge Scheduler)\npipeline.asl.json", "designed")
        ing = node(Lambda, "Lambda: ingest", "retries, sha256 watermark\ncode: src/ingestion", "local")
        same_column(lane, [sfn, ing])

    with Cluster("Storage: S3, versioned + SSE", graph_attr=LANE) as lane:
        raw = node(S3, "raw/", "immutable raw zone", "deployed")
        out = node(S3, "processed/ + rejects/", "lineage: input VersionId", "deployed")
        models = node(S3, "models/<run-id>/", "model, model_card, scores", "designed")
        same_column(lane, [raw, out, models])

    with Cluster("Processing", graph_attr=LANE) as lane:
        proc = node(Lambda, "Lambda: raw-processor", "validate + features\nidempotent by VersionId", "deployed")
        sm = node(Sagemaker, "SageMaker Processing", "weekly train, daily score\ncode: train_entry.py", "local")
        load = node(Lambda, "Lambda: mongo-upsert", "content-hash upserts\ncode: src/database", "local")
        same_column(lane, [proc, sm, load])

    with Cluster("Serving", graph_attr=LANE) as lane:
        mongo = node(Mongodb, "MongoDB Atlas M0", "movie_features\n(mongomock locally)", "local")
        br = node(Bedrock, "Bedrock: Claude Haiku", "grounded summaries, 4 checks\n(mock provider locally)", "local")
        app = node(AppRunner, "Streamlit dashboard", "App Runner (Dockerfile)", "local")
        same_column(lane, [br, mongo, app])

    with Cluster("Ops: security, monitoring, cost, delivery", graph_attr=LANE) as lane:
        iam = node(IAMRole, "IAM least-privilege role", "prefix-scoped, no * resources", "deployed")
        dlq = node(SQS, "SQS dead-letter queue", "after 2 async retries", "deployed")
        cw = node(Cloudwatch, "CloudWatch Logs + alarms", "Errors > 0, DLQ depth > 0", "deployed")
        sns = node(SNS, "SNS email alerts", "", "deployed")
        budget = node(Budgets, "Budget USD 5/month", "emails at 20% and 80%", "deployed")
        sec = node(SecretsManager, "Secrets Manager", "API keys, Mongo URI", "designed")
        ci = node(GithubActions, "GitHub Actions", "CI: ruff, pytest, terraform\nvalidate/test, checkov", "local")
        same_column(lane, [dlq, cw, sns])         # failure path
        same_column(lane, [iam, budget, sec, ci])  # governance and delivery

    # Data flow, numbered as in README section 9
    [csm, tmdb] >> ing
    api >> Edge(style="dashed") >> ing
    sfn >> Edge(label="(1) daily run", **FLAT) >> ing
    ing >> Edge(label="(2) new versions") >> raw
    raw >> Edge(label="(3) raw/*.csv event", penwidth="2.5") >> proc
    out << Edge(label="(4) clean rows + rejects", penwidth="2.5") << proc  # "<<": laid out left to right, arrow points left
    out >> Edge(label="(5) features") >> sm
    models << Edge(label="(5) model + scores") << sm
    out >> Edge(label="(6) changed titles") >> load
    models >> Edge(label="(6) scores") >> load
    load >> mongo
    mongo >> Edge(label="(7) changed titles / summaries", dir="both", **FLAT) >> br
    mongo >> Edge(label="(8) reads", **FLAT) >> app
    # Failure path and monitoring (red)
    proc >> Edge(label="fails: 2 retries", style="dashed", color="#b03a2e", fontcolor="#b03a2e") >> dlq
    proc >> Edge(label="JSON logs", style="dashed") >> cw
    dlq >> Edge(style="dashed", color="#b03a2e", **FLAT) >> cw
    cw >> Edge(label="alarm", style="dashed", color="#b03a2e", fontcolor="#b03a2e", **FLAT) >> sns
    # Layout only (invisible): Ops to the right of Serving, failure path left of governance.
    app >> Edge(style="invis") >> dlq
    dlq >> Edge(style="invis") >> iam
