import ast
import sys
from pathlib import Path

from aws_cdk import CfnResource, CustomResource, Stack, custom_resources
from aws_cdk import aws_iam as iam
from constructs import Construct

from stacks.functions import image_function, log_group
from stacks.packages import REPO
from stacks.prompts import Prompts

sys.path.append(str(REPO))  # Last, so this project's own modules come first.
from api.tables import TABLES, Table  # noqa: E402

# Seconds the seed may take, more than our functions' 30: emptying the tables again
# can mean many deletes.
SEEDS = 300
# What the seed does to the tables. It finds them with list_tables, which takes no
# table, and creates none, since they're all here.
WRITES = [
    "dynamodb:GetItem",
    "dynamodb:PutItem",
    "dynamodb:DeleteItem",
    "dynamodb:UpdateItem",
    "dynamodb:Scan",
    "dynamodb:BatchWriteItem",
]


class Records(Construct):
    """Every table, and a seed once they and the prompts are all there. A
    CreateTable request has the properties CloudFormation takes."""

    def __init__(
        self, scope: Construct, name: str, api_image: Path, prompts: Prompts
    ) -> None:
        super().__init__(scope, name)
        self.prompts = prompts
        self.tables = [self.table(table) for table in TABLES]
        self.seed(api_image)

    def table(self, table: Table) -> CfnResource:
        properties = table.request()
        if table.ttl:
            ttl = {"Enabled": True, "AttributeName": table.ttl}
            properties["TimeToLiveSpecification"] = ttl
        return CfnResource(
            self, table.name, type="AWS::DynamoDB::Table", properties=properties
        )

    def seed(self, api_image: Path) -> None:
        """The API's image runs the backend's seed. The deploy calls it when the
        stack is made and again only when the records' version changes, so it never
        replaces the handlers' work, which `npm run seed` still does on purpose."""
        function = image_function(
            self, "api-seed", api_image, memory=1024, handler="seed.handler"
        )
        function.node.default_child.add_property_override("Timeout", SEEDS)
        function.add_to_role_policy(
            iam.PolicyStatement(actions=["dynamodb:ListTables"], resources=["*"])
        )
        function.add_to_role_policy(
            iam.PolicyStatement(
                actions=WRITES,
                resources=[table.get_att("Arn").to_string() for table in self.tables],
            )
        )
        self.prompts.give(function)
        self.provider = custom_resources.Provider(
            self,
            "Seeder",
            on_event_handler=function,
            provider_function_name="undercover-seeder",
            log_group=log_group(self, "SeederLogs", "undercover-seeder"),
        )
        seeded = CustomResource(
            self,
            "Seeded",
            service_token=self.provider.service_token,
            resource_type="Custom::Seed",
            properties={"Version": records_version()},
        )
        seeded.node.add_dependency(*self.tables, self.prompts)

    def upgrade_last(self) -> None:
        """Move an earlier install's prompts to Bedrock once every other part made so
        far has been updated. A later step that failed would roll back to a build that
        takes the upgraded records for another's, and seeds over them."""
        stack = Stack.of(self)
        others = [each for each in stack.node.children if each is not self]
        upgraded = CustomResource(
            stack,
            "Upgraded",
            service_token=self.provider.service_token,
            resource_type="Custom::Upgrade",
            properties={"Version": records_version()},
        )
        upgraded.node.add_dependency(self, *others)


def records_version() -> int:
    """api/db.py's VERSION, read without importing it, since the packages it
    imports aren't in this project."""
    module = ast.parse((REPO / "api" / "db.py").read_text(encoding="utf-8"))
    for statement in module.body:
        match statement:
            case ast.Assign(targets=[ast.Name(id="VERSION")], value=value):
                return ast.literal_eval(value)
    raise ValueError("api/db.py has no VERSION")
