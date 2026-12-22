import json
from pathlib import Path

from aws_cdk import Duration, RemovalPolicy, Stack
from aws_cdk import aws_ecr_assets as images
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from constructs import Construct

from stacks.packages import REPO


def image_function(
    scope: Construct,
    name: str,
    folder: Path,
    memory: int,
    handler: str | None = None,
    **environment: str,
) -> lambda_.DockerImageFunction:
    """The function undercover-<name>, from the image the deploy builds from a folder.
    It runs the image's own handler unless it's given another. Its environment is
    whatever else it's given."""
    function_name = f"undercover-{name}"
    return lambda_.DockerImageFunction(
        scope,
        name.title(),
        function_name=function_name,
        architecture=lambda_.Architecture.ARM_64,
        code=lambda_.DockerImageCode.from_image_asset(
            str(folder),
            cmd=[handler] if handler else None,
            platform=images.Platform.LINUX_ARM64,
        ),
        timeout=Duration.seconds(30),
        memory_size=memory,
        environment=environment,
        log_group=log_group(scope, f"{name.title()}Logs", function_name),
    )


def log_group(scope: Construct, name: str, function_name: str) -> logs.LogGroup:
    """A function's logs, kept for a week, or until the stack is deleted."""
    return logs.LogGroup(
        scope,
        name,
        log_group_name=f"/aws/lambda/{function_name}",
        retention=logs.RetentionDays.ONE_WEEK,
        removal_policy=RemovalPolicy.DESTROY,
    )


def allow(role: iam.IRole, policy_file: str) -> None:
    """Give a role what a policy file in the repo allows, in the stack's own account and
    region where the file says any."""
    stack = Stack.of(role)
    policy = (REPO / policy_file).read_text(encoding="utf-8")
    ours = policy.replace(":*:*:", f":{stack.region}:{stack.account}:")
    for statement in json.loads(ours)["Statement"]:
        role.add_to_principal_policy(iam.PolicyStatement.from_json(statement))
