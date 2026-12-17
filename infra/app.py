"""CDK entry point. `uv run --group infra python infra/app.py` writes the CloudFormation
template to cdk.out/ ("synth"). It only writes files: it needs no AWS login and costs nothing.
"""

from pathlib import Path

import aws_cdk as cdk
from partflow_stack import PartFlowStack

# The cdk CLI sets the output folder itself; running python directly needs it spelled out.
app = cdk.App(outdir=str(Path(__file__).parent / "cdk.out"))
# env is left unset on purpose: the stack stays "environment-agnostic", so synth needs no account.
PartFlowStack(app, "PartFlow")
app.synth()
