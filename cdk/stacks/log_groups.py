from aws_cdk import ArnFormat, CustomResource, Duration, Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from constructs import Construct

from stacks.functions import log_group
from stacks.packages import HANDLERS

NAME = "undercover-log-groups"
# AWS makes the runtimes' log groups itself, so they aren't in the stack. The functions'
# are, but a function's last words can make its own again once the stack has deleted it.
PREFIXES = ["/aws/lambda/undercover-", "/aws/bedrock-agentcore/runtimes/undercover_"]


class LogGroups(Construct):
    """Deletes the log groups that deleting the stack would leave."""

    def __init__(self, scope: Construct, name: str) -> None:
        super().__init__(scope, name)
        logs = log_group(self, "Logs", NAME)
        # Without the usual policy for a function, which would let it make its own log
        # group again.
        role = iam.Role(
            self, "Role", assumed_by=iam.ServicePrincipal("lambda.amazonaws.com")
        )
        logs.grant_write(role)
        role.add_to_policy(
            iam.PolicyStatement(actions=["logs:DescribeLogGroups"], resources=["*"])
        )
        role.add_to_policy(
            iam.PolicyStatement(
                actions=["logs:DeleteLogGroup"],
                resources=[self.arn(prefix) for prefix in PREFIXES],
            )
        )
        function = lambda_.Function(
            self,
            "Function",
            function_name=NAME,
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=lambda_.Code.from_inline((HANDLERS / "log_groups.py").read_text()),
            timeout=Duration.minutes(2),
            role=role,
            log_group=logs,
        )
        self.left = CustomResource(
            self,
            "Left",
            service_token=function.function_arn,
            resource_type="Custom::LogGroups",
            properties={"Prefixes": PREFIXES},
        )

    def arn(self, prefix: str) -> str:
        return Stack.of(self).format_arn(
            service="logs",
            resource="log-group",
            resource_name=f"{prefix}*",
            arn_format=ArnFormat.COLON_RESOURCE_NAME,
        )

    def delete_last(self) -> None:
        """Delete them once every other part made so far is gone, and can't make them
        again. CloudFormation deletes what depends on a resource before the resource."""
        for part in self.node.scope.node.children:
            if part.node.id != self.node.id:
                part.node.add_dependency(self.left)
