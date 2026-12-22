from typing import Any

from aws_cdk import CfnOutput, Stack
from aws_cdk import aws_apigatewayv2 as apigateway
from aws_cdk import aws_lambda as lambda_
from aws_cdk.aws_apigatewayv2_integrations import HttpLambdaIntegration
from constructs import Construct

from stacks.accounts import Accounts
from stacks.agents import Agents
from stacks.functions import allow, image_function
from stacks.gateway import Gateway
from stacks.images import Images
from stacks.install import Install
from stacks.log_groups import LogGroups
from stacks.packages import Packages
from stacks.prompts import Prompts
from stacks.records import Records
from stacks.sign_in import SignIn

# Seconds that finishing a run may take, more than our functions' 30: the judge has 60
# of them. The agent waits as long, in agents/claims_agent/api.py.
FINISHES = 90


class InfrastructureStack(Stack):
    def __init__(
        self, scope: Construct, construct_id: str, packages: Packages, **kwargs: Any
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.prompts = Prompts(self, "Prompts")
        records = Records(self, "Records", packages.app, self.prompts)
        # The address comes first and its routes last: the agents need the address, and
        # the app behind it needs the agents.
        api = apigateway.HttpApi(self, "Address", api_name="undercover")
        sign_in = SignIn(self, "SignIn")
        finish = self.finish_address(packages, sign_in)
        install = Install(packages, sign_in, api.api_endpoint, finish)
        gateway = Gateway(self, "Gateway", install)
        agents = Agents(self, "Agents", install, gateway.url)
        frontend = self.frontend_function(install)
        route(api, "/api/{path+}", self.app_function(install, agents))
        route(api, "/", frontend)
        route(api, "/{path+}", frontend)
        log_groups = LogGroups(self, "LogGroups")
        images = Images(self, "Images")
        accounts = Accounts(self, "Accounts", packages.app, install.sign_in)
        records.upgrade_last()
        images.delete_after_use()
        log_groups.delete_last()
        CfnOutput(self, "FrontendUrl", value=install.address)
        CfnOutput(self, "PasswordCommand", value=accounts.password_command)
        CfnOutput(self, "GatewayUrl", value=gateway.url)
        CfnOutput(self, "MemoryId", value=agents.claims_memory.memory_id)
        CfnOutput(self, "CopilotMemoryId", value=agents.copilot_memory.memory_id)

    def finish_address(self, packages: Packages, sign_in: SignIn) -> str:
        """Where the agent has a claim judged and finishes a run, which wait for the
        judge. An HTTP API ends any request at 30 seconds, so this is a second function
        from the app's image, with a URL of its own. The app's own function can't have
        it: that needs the agents, which need this address. The URL is as open as the
        HTTP API, and the app checks the agent's token itself."""
        finish = image_function(
            self,
            "api-finish",
            packages.app,
            memory=1024,
            COGNITO_USER_POOL_ID=sign_in.pool_id,
            COGNITO_CLIENT_ID=sign_in.frontend_client_id,
        )
        finish.node.default_child.add_property_override("Timeout", FINISHES)
        allow(finish.role, "cdk/policies/api_policy.json")
        return finish.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE).url

    def app_function(self, install: Install, agents: Agents) -> lambda_.Function:
        app = image_function(
            self,
            "api",
            install.packages.app,
            memory=1024,
            COGNITO_USER_POOL_ID=install.sign_in.pool_id,
            COGNITO_CLIENT_ID=install.sign_in.frontend_client_id,
            UNDERCOVER_AGENT_RUNTIME=agents.claims_agent.agent_runtime_arn,
            UNDERCOVER_COPILOT_RUNTIME=agents.copilot_agent.agent_runtime_arn,
        )
        allow(app.role, "cdk/policies/api_policy.json")
        self.prompts.give(app)
        agents.claims_agent.grant_invoke_runtime(app)
        agents.copilot_agent.grant_invoke_runtime(app)
        return app

    def frontend_function(self, install: Install) -> lambda_.Function:
        return image_function(
            self,
            "frontend-server",
            install.packages.frontend,
            memory=512,
            USER_POOL_ID=install.sign_in.pool_id,
            CLIENT_ID=install.sign_in.frontend_client_id,
        )


def route(api: apigateway.HttpApi, path: str, function: lambda_.Function) -> None:
    """Send a path's requests to a function, whatever their method."""
    integration = HttpLambdaIntegration(f"{function.node.id}Integration", function)
    api.add_routes(
        path=path, methods=[apigateway.HttpMethod.ANY], integration=integration
    )
