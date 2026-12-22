from aws_cdk import CustomResource, Fn, SecretValue, Stack
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_lambda as lambda_
from constructs import Construct

from stacks.functions import log_group
from stacks.packages import HANDLERS

SCOPE = "undercover/agent"


class SignIn(Construct):
    def __init__(self, scope: Construct, name: str) -> None:
        super().__init__(scope, name)
        pool = self.pool()
        self.pool_id = pool.ref
        self.pool_arn = pool.attr_arn
        self.add_domain()
        self.frontend_client_id = self.frontend_client().ref
        agent = self.agent_client()
        self.agent_client_id = agent.ref
        self.agent_client_secret = SecretValue.resource_attribute(
            agent.attr_client_secret
        )
        region = Stack.of(self).region
        self.discovery_url = (
            f"https://cognito-idp.{region}.amazonaws.com/{self.pool_id}"
            "/.well-known/openid-configuration"
        )

    def pool(self) -> cognito.CfnUserPool:
        """No sign-up and no password resets, since we add each handler."""
        made = cognito.CfnUserPool
        return made(
            self,
            "Pool",
            user_pool_name="undercover-handlers",
            admin_create_user_config=made.AdminCreateUserConfigProperty(
                allow_admin_create_user_only=True
            ),
            username_configuration=made.UsernameConfigurationProperty(
                case_sensitive=False
            ),
            account_recovery_setting=made.AccountRecoverySettingProperty(
                recovery_mechanisms=[
                    made.RecoveryOptionProperty(name="admin_only", priority=1)
                ]
            ),
            policies=made.PoliciesProperty(
                password_policy=made.PasswordPolicyProperty(
                    minimum_length=8,
                    require_uppercase=False,
                    require_lowercase=False,
                    require_numbers=False,
                    require_symbols=False,
                )
            ),
        )

    def add_domain(self) -> None:
        """Where the agent asks for its tokens: agents/claims_agent/identity.py looks
        for the pool's own name there, in lower case."""
        lowercase = lambda_.Function(
            self,
            "Lowercase",
            function_name="undercover-lowercase",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=lambda_.Code.from_inline((HANDLERS / "lowercase.py").read_text()),
            log_group=log_group(self, "LowercaseLogs", "undercover-lowercase"),
        )
        own_name = CustomResource(
            self,
            "PoolName",
            service_token=lowercase.function_arn,
            properties={"Text": Fn.select(1, Fn.split("_", self.pool_id))},
        )
        cognito.CfnUserPoolDomain(
            self,
            "Domain",
            user_pool_id=self.pool_id,
            domain=f"undercover-{own_name.get_att_string('Text')}",
        )

    def frontend_client(self) -> cognito.CfnUserPoolClient:
        """No secret, since a browser can't keep one."""
        return cognito.CfnUserPoolClient(
            self,
            "FrontendClient",
            user_pool_id=self.pool_id,
            client_name="undercover-frontend",
            generate_secret=False,
            explicit_auth_flows=[
                "ALLOW_USER_PASSWORD_AUTH",
                "ALLOW_REFRESH_TOKEN_AUTH",
            ],
            prevent_user_existence_errors="ENABLED",
        )

    def agent_client(self) -> cognito.CfnUserPoolClient:
        """The agent signs in as itself, and is the only one given its scope. Users
        could sign in through it too if explicit_auth_flows were left out."""
        server, permission = SCOPE.split("/")
        resource_server = cognito.CfnUserPoolResourceServer(
            self,
            "ResourceServer",
            user_pool_id=self.pool_id,
            identifier=server,
            name=server,
            scopes=[
                cognito.CfnUserPoolResourceServer.ResourceServerScopeTypeProperty(
                    scope_name=permission,
                    scope_description="Work claims as our agent",
                )
            ],
        )
        client = cognito.CfnUserPoolClient(
            self,
            "AgentClient",
            user_pool_id=self.pool_id,
            client_name="undercover-agent",
            generate_secret=True,
            allowed_o_auth_flows_user_pool_client=True,
            allowed_o_auth_flows=["client_credentials"],
            allowed_o_auth_scopes=[SCOPE],
            explicit_auth_flows=["ALLOW_REFRESH_TOKEN_AUTH"],
            access_token_validity=1,  # In hours.
        )
        client.add_resource_dependency(resource_server)
        return client
