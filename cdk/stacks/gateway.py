import json
from pathlib import Path
from typing import Any

from aws_cdk import Stack
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from constructs import Construct

from stacks.functions import image_function
from stacks.install import Install
from stacks.sign_in import SCOPE, SignIn

# agents/claims_agent/gateway.py knows the two targets by these names.
APP = "undercover-app"
CONTEXT = "undercover-context"


class Gateway(Construct):
    def __init__(
        self,
        scope: Construct,
        name: str,
        install: Install,
    ) -> None:
        super().__init__(scope, name)
        sign_in, packages = install.sign_in, install.packages
        api = packages.agent_api | {"servers": [{"url": install.address}]}
        self.clients = [sign_in.agent_client_id, sign_in.frontend_client_id]
        self.engine = agentcore.PolicyEngine(
            self, "PolicyEngine", policy_engine_name="undercover_policy_engine"
        )
        self.gateway = self.make_gateway(sign_in)
        self.url = self.gateway.gateway_url
        self.targets = [
            self.app_target(sign_in, api),
            self.context_target(packages.context),
        ]
        self.add_policies()

    def make_gateway(self, sign_in: SignIn) -> agentcore.Gateway:
        """It takes tokens from our user pool, made for one of our app clients."""
        return agentcore.Gateway(
            self,
            "Gateway",
            gateway_name="undercover-gateway",
            description="Our systems as tools for the agents",
            exception_level=agentcore.GatewayExceptionLevel.DEBUG,
            # Instructions alone: AWS refuses an empty configuration, and with none the
            # CDK adds a search tool.
            protocol_configuration=agentcore.McpProtocolConfiguration(
                instructions="Our systems as tools for the agents"
            ),
            authorizer_configuration=agentcore.GatewayAuthorizer.using_custom_jwt(
                discovery_url=sign_in.discovery_url, allowed_clients=self.clients
            ),
            policy_engine_configuration=agentcore.GatewayPolicyEngineConfig(
                policy_engine=self.engine, mode=agentcore.PolicyEngineMode.ENFORCE
            ),
        )

    def app_target(
        self, sign_in: SignIn, api: dict[str, Any]
    ) -> agentcore.GatewayTarget:
        """The app's operations, each called as the agent whoever calls the Gateway."""
        agent = agentcore.OAuth2CredentialProvider.using_custom(
            self,
            "AgentProvider",
            o_auth2_credential_provider_name="undercover-agent",
            client_id=sign_in.agent_client_id,
            client_secret=sign_in.agent_client_secret,
            discovery_url=sign_in.discovery_url,
        )
        target = agentcore.GatewayTarget.for_open_api(
            self,
            "AppTarget",
            gateway=self.gateway,
            gateway_target_name=APP,
            description="Routes of the app for the claim agent",
            api_schema=agentcore.ApiSchema.from_inline(json.dumps(api)),
            credential_provider_configurations=[
                agentcore.GatewayCredentialProvider.from_oauth_identity(
                    agent, scopes=[SCOPE]
                )
            ],
        )
        target.node.default_child.add_property_override(
            "CredentialProviderConfigurations.0.CredentialProvider"
            ".OauthCredentialProvider.GrantType",
            "CLIENT_CREDENTIALS",
        )
        return target

    def context_target(self, folder: Path) -> agentcore.GatewayTarget:
        """The context layer, on an address that only the Gateway's role may call."""
        function = image_function(self, "context-server", folder, memory=512)
        url = function.add_function_url(auth_type=lambda_.FunctionUrlAuthType.AWS_IAM)
        allowed = self.gateway.role.add_to_principal_policy(
            iam.PolicyStatement(
                actions=["lambda:InvokeFunctionUrl", "lambda:InvokeFunction"],
                resources=[function.function_arn],
            )
        )
        target = agentcore.GatewayTarget.for_mcp_server(
            self,
            "ContextTarget",
            gateway=self.gateway,
            gateway_target_name=CONTEXT,
            description="Definitions plans rules and documents",
            endpoint=f"{url.url}mcp",  # The address ends in a slash.
            credential_provider_configurations=[
                agentcore.GatewayCredentialProvider.from_iam_role(
                    service="lambda", region=Stack.of(self).region
                )
            ],
        )
        # The Gateway asks the function for its tools as the target is made or changed.
        target.node.add_dependency(allowed.policy_dependable)
        return target

    def add_policies(self) -> None:
        """The app's tools for the agent alone, the context layer's for either caller,
        and a payment over $1,000 for nobody. AWS refuses a permit with no condition."""
        by_agent = (
            f'principal.hasTag("scope") && principal.getTag("scope") like "*{SCOPE}*"'
        )
        ours = " || ".join(
            f'principal.getTag("client_id") == "{client}"' for client in self.clients
        )
        by_either = f'principal.hasTag("client_id") && ({ours})'
        too_much = 'context.input.amount.greaterThan(decimal("1000.00"))'
        app_tools, context_tools = f"in {action(APP)}", f"in {action(CONTEXT)}"
        payment = f"== {action(f'{APP}___pay_claim')}"
        permit = self.policy(
            "undercover_allow_app_tools", "permit", app_tools, by_agent
        )
        self.policy(
            "undercover_allow_context_tools", "permit", context_tools, by_either
        )
        limit = self.policy("undercover_payment_limit", "forbid", payment, too_much)
        # AWS refuses to forbid what nothing permits yet, as too restrictive.
        limit.node.add_dependency(permit)

    def policy(
        self, name: str, effect: str, actions: str, condition: str
    ) -> agentcore.Policy:
        cedar = f"""{effect}(
  principal is AgentCore::OAuthUser,
  action {actions},
  resource == AgentCore::Gateway::"{self.gateway.gateway_arn}"
)
when {{
  {condition}
}};"""
        policy = agentcore.Policy(
            self,
            name,
            policy_engine=self.engine,
            policy_name=name,
            statement=agentcore.PolicyStatement.from_cedar(cedar),
        )
        # A policy names the targets' tools, so AWS refuses it before they're there.
        policy.node.add_dependency(*self.targets)
        return policy


def action(name: str) -> str:
    return f'AgentCore::Action::"{name}"'
