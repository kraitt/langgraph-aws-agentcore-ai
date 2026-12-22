from hashlib import sha256
from pathlib import Path

from aws_cdk import CustomResource, Stack, custom_resources
from aws_cdk import aws_iam as iam
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from stacks.functions import image_function, log_group
from stacks.packages import REPO
from stacks.sign_in import SignIn

# What cognito/create_user_pool.py does to a pool it's given. The stack's pool has its
# domain, its scope and its clients already, so the script only looks for them.
ACTIONS = [
    "cognito-idp:DescribeUserPool",
    "cognito-idp:ListResourceServers",
    "cognito-idp:ListUserPoolClients",
    "cognito-idp:AdminCreateUser",
    "cognito-idp:AdminSetUserPassword",
]


class Accounts(Construct):
    """An account for each handler, which cognito/create_user_pool.py adds as the last
    step of the deploy, once every part made before this one is there, and the one
    password they all sign in with."""

    def __init__(
        self, scope: Construct, name: str, api_image: Path, sign_in: SignIn
    ) -> None:
        super().__init__(scope, name)
        others = [each for each in scope.node.children if each.node.id != name]
        password = secretsmanager.Secret(
            self,
            "Password",
            description="The password UnderCover's handlers sign in with",
            generate_secret_string=secretsmanager.SecretStringGenerator(
                password_length=24, exclude_punctuation=True
            ),
        )
        function = image_function(
            self, "api-accounts", api_image, memory=512, handler="accounts.handler"
        )
        function.add_to_role_policy(
            iam.PolicyStatement(actions=ACTIONS, resources=[sign_in.pool_arn])
        )
        password.grant_read(function)
        provider = custom_resources.Provider(
            self,
            "Adder",
            on_event_handler=function,
            provider_function_name="undercover-accounts",
            log_group=log_group(self, "AdderLogs", "undercover-accounts"),
        )
        # The deploy calls it when the stack is made and again only when one of these
        # properties changes.
        added = CustomResource(
            self,
            "Added",
            service_token=provider.service_token,
            resource_type="Custom::Accounts",
            properties={
                "UserPool": sign_in.pool_id,
                "PasswordSecret": password.secret_arn,
                "Handlers": digest("data/handlers.json"),
                "Script": digest("cognito/create_user_pool.py"),
            },
        )
        added.node.add_dependency(*others)
        self.password_command = (
            f"aws secretsmanager get-secret-value --region {Stack.of(self).region}"
            f" --secret-id {password.secret_arn} --query SecretString --output text"
        )


def digest(file: str) -> str:
    """A file's hash, which changes when the file does."""
    return sha256((REPO / file).read_bytes()).hexdigest()
