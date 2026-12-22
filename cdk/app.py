"""The CDK app, which the CDK CLI runs: UnderCover as one stack."""

import aws_cdk as cdk

from stacks import packages
from stacks.infrastructure_stack import InfrastructureStack

app = cdk.App()
stack = InfrastructureStack(
    app,
    "UnderCover",
    packages.make(),
    description="UnderCover: its claims app, frontend and agents",
)
cdk.Tags.of(stack).add("project", "undercover")
app.synth()
