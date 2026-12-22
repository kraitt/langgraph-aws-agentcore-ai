"""The stack's template, made from stand-ins for the packages."""

import hashlib
import json
import re
from pathlib import Path

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from stacks import guardrail, packages, prompts
from stacks.infrastructure_stack import InfrastructureStack
from stacks.packages import REPO, Packages
from stacks.records import TABLES

PAY = {
    "post": {"operationId": "pay_claim", "responses": {"200": {"description": "Paid"}}}
}
API = {
    "openapi": "3.1.0",
    "info": {"title": "UnderCover Agent", "version": "1"},
    "paths": {"/api/claims/pay": PAY},
}


@pytest.fixture(scope="module")
def assembly(tmp_path_factory):
    folders = {}
    for name in ["app", "context", "frontend", "claims_agent", "copilot"]:
        folders[name] = tmp_path_factory.mktemp(name)
        (folders[name] / "code.py").write_text(f"# {name}\n")
        (folders[name] / "Dockerfile").write_text("FROM scratch\n")
    app = cdk.App()
    InfrastructureStack(app, "UnderCover", Packages(**folders, agent_api=API))
    return app.synth()


@pytest.fixture(scope="module")
def template(assembly):
    """The template. Template refuses one whose resources depend on each other."""
    return Template.from_json(assembly.get_stack_by_name("UnderCover").template)


def only(template, kind, **properties):
    """The one resource of a kind with these properties."""
    matching = {"Properties": Match.object_like(properties)}
    [found] = template.find_resources(kind, matching).values()
    return found


def images(assembly):
    """The images the deploy builds."""
    manifest = Path(assembly.directory) / "UnderCover.assets.json"
    return json.loads(manifest.read_text(encoding="utf-8"))["dockerImages"].values()


def environment(template, kind, setting="EnvironmentVariables", **properties):
    found = only(template, kind, **properties)["Properties"][setting]
    return found.get("Variables", found)


def test_there_is_one_stack(assembly, template):
    assert [stack.stack_name for stack in assembly.stacks] == ["UnderCover"]
    template.resource_count_is("AWS::CloudFormation::Stack", 0)
    assert len(template.to_json()["Resources"]) < 200


@pytest.mark.parametrize("table", TABLES, ids=lambda table: table.name)
def test_each_table_is_as_the_backend_defines_it(template, table):
    made = only(template, "AWS::DynamoDB::Table", TableName=table.table_name)
    ttl = made["Properties"].pop("TimeToLiveSpecification", None)
    assert made["Properties"] == table.request()
    assert ttl == ({"Enabled": True, "AttributeName": table.ttl} if table.ttl else None)


def test_there_are_no_other_tables(template):
    template.resource_count_is("AWS::DynamoDB::Table", len(TABLES))


def test_the_records_are_seeded_once_every_table_is_there(template):
    seeded = only(template, "Custom::Seed")
    tables = template.find_resources("AWS::DynamoDB::Table")
    assert set(tables) <= set(seeded["DependsOn"])


def test_a_deploy_seeds_again_only_for_a_new_version_of_the_records(template):
    """CloudFormation calls the seed again only when its properties change."""
    seeded = only(template, "Custom::Seed")["Properties"]
    assert set(seeded) == {"ServiceToken", "Version"}
    db = (REPO / "api" / "db.py").read_text(encoding="utf-8")
    assert re.search(rf"^VERSION = {seeded['Version']}\b", db, re.MULTILINE)


@pytest.mark.parametrize(
    "name",
    ["undercover-api", "undercover-context-server", "undercover-frontend-server"],
)
def test_each_part_runs_from_an_image_which_the_deploy_builds(assembly, template, name):
    found = only(template, "AWS::Lambda::Function", FunctionName=name)["Properties"]
    assert found["PackageType"] == "Image"
    assert found["Architectures"] == ["arm64"]
    assert not {"Handler", "Runtime", "ImageConfig"} & set(found)
    [image] = [
        each
        for each in images(assembly)
        for pushed in each["destinations"].values()
        if pushed["imageTag"] in json.dumps(found["Code"]["ImageUri"])
    ]
    assert image["source"]["platform"] == "linux/arm64"


def test_the_seed_runs_from_the_apis_image(template):
    kind = "AWS::Lambda::Function"
    api = only(template, kind, FunctionName="undercover-api")["Properties"]
    seed = only(template, kind, FunctionName="undercover-api-seed")["Properties"]
    assert seed["ImageConfig"] == {"Command": ["seed.handler"]}
    assert seed["Code"] == api["Code"]
    assert seed["Timeout"] == 300


def test_a_run_is_finished_by_the_apis_image_with_no_way_to_the_agents(template):
    kind = "AWS::Lambda::Function"
    api = only(template, kind, FunctionName="undercover-api")["Properties"]
    finish = only(template, kind, FunctionName="undercover-api-finish")["Properties"]
    assert finish["Code"] == api["Code"]
    assert "ImageConfig" not in finish
    assert set(finish["Environment"]["Variables"]) == {
        "COGNITO_USER_POOL_ID",
        "COGNITO_CLIENT_ID",
    }
    assert api["Timeout"] == 30


def test_finishing_a_run_outlasts_the_judge_and_the_agent_waits_for_it(template):
    """The function also saves the grades, and the agent waits for it to start."""
    judge = seconds("api/judge.py", "LONGEST")
    agent = seconds("agents/claims_agent/api.py", "FINISH_TIMEOUT")
    kind = "AWS::Lambda::Function"
    finish = only(template, kind, FunctionName="undercover-api-finish")["Properties"]
    assert judge + 20 <= finish["Timeout"] <= agent


def seconds(file, name):
    """A number of seconds that a module of the backend's or an agent's has."""
    code = (REPO / file).read_text(encoding="utf-8")
    [found] = re.findall(rf"^{name} = (\d+)\b", code, re.MULTILINE)
    return int(found)


def test_no_function_made_from_an_image_has_the_name_it_had_as_a_zip(template):
    """CloudFormation can't replace a function with one of the same name, and a change
    from zip to image replaces it, so an earlier install couldn't be updated."""
    parts = ["app", "seed", "context", "frontend"]
    zips = {f"undercover-{part}" for part in parts}
    for found in template.find_resources("AWS::Lambda::Function").values():
        if found["Properties"].get("PackageType") == "Image":
            assert found["Properties"]["FunctionName"] not in zips


def test_the_seed_writes_only_our_tables_and_makes_none(template):
    tables = set(template.find_resources("AWS::DynamoDB::Table"))
    [policy] = [
        found["Properties"]["PolicyDocument"]["Statement"]
        for name, found in template.find_resources("AWS::IAM::Policy").items()
        if name.startswith("RecordsApiSeedServiceRole")
    ]
    listing, writes, _ = policy
    assert listing == {
        "Action": "dynamodb:ListTables",
        "Effect": "Allow",
        "Resource": "*",
    }
    assert {arn["Fn::GetAtt"][0] for arn in writes["Resource"]} == tables
    assert not {"dynamodb:CreateTable", "dynamodb:DeleteTable"} & set(writes["Action"])


@pytest.mark.parametrize("prompt", ["claim", "recipe"])
def test_each_prompt_and_its_version_come_from_its_file(template, prompt):
    text = (packages.INFRASTRUCTURE / "prompts" / f"{prompt}.md").read_text("utf-8")
    kind, name = "AWS::Bedrock::Prompt", f"undercover-{prompt}"
    [made] = only(template, kind, Name=name)["Properties"]["Variants"]
    assert made["TemplateConfiguration"] == {"Text": {"Text": text}}
    [made_id] = template.find_resources(kind, {"Properties": {"Name": name}})
    arn = {"Fn::GetAtt": [made_id, "Arn"]}
    version = only(template, "AWS::Bedrock::PromptVersion", PromptArn=arn)
    # A changed text publishes a new version, and the one before it stays.
    assert (
        hashlib.sha256(text.encode()).hexdigest()
        in (version["Properties"]["Description"])
    )
    assert version["UpdateReplacePolicy"] == "Retain"
    assert version.get("DeletionPolicy", "Delete") == "Delete"


def test_the_app_knows_the_prompts_as_the_stack_makes_them():
    code = (REPO / "api" / "prompts.py").read_text(encoding="utf-8")
    assert f'SHIPPED = "{prompts.SHIPPED}"' in code
    assert f'VARIANT = "{prompts.VARIANT}"' in code
    assert 'TITLE = "undercover-{}"' in code


def test_only_the_app_and_the_seed_reach_the_prompts_and_no_others(template):
    made = set(template.find_resources("AWS::Bedrock::Prompt"))
    reaching = {}
    for name, found in template.find_resources("AWS::IAM::Policy").items():
        for statement in found["Properties"]["PolicyDocument"]["Statement"]:
            if "bedrock:GetPrompt" in statement["Action"]:
                reaching[name] = json.dumps(statement["Resource"])
    app, seed = sorted(reaching)
    assert app.startswith("ApiServiceRole")
    assert seed.startswith("RecordsApiSeedServiceRole")
    for resources in reaching.values():
        assert all(prompt in resources for prompt in made)
        assert '"*"' not in resources


def test_the_seed_waits_for_the_prompts_versions(template):
    versions = set(template.find_resources("AWS::Bedrock::PromptVersion"))
    assert versions <= set(only(template, "Custom::Seed")["DependsOn"])


def test_an_earlier_installs_records_are_upgraded_after_everything_else(template):
    """Were a later step to fail, the build rolled back to would seed over them."""
    [(name, upgraded)] = template.find_resources("Custom::Upgrade").items()
    cleaning = ("Images", "LogGroups")
    others = {
        each
        for each in template.to_json()["Resources"]
        if each != name and not each.startswith(cleaning)
    }
    assert others <= set(upgraded["DependsOn"])


def test_the_script_that_adds_the_handlers_finds_this_pool(template):
    script = (REPO / "cognito" / "create_user_pool.py").read_text(encoding="utf-8")
    pool = only(template, "AWS::Cognito::UserPool")["Properties"]
    assert f'POOL = "{pool["UserPoolName"]}"' in script
    clients = template.find_resources("AWS::Cognito::UserPoolClient").values()
    names = {client["Properties"]["ClientName"] for client in clients}
    assert names == {"undercover-frontend", "undercover-agent"}
    assert 'CLIENT = "undercover-frontend"' in script
    assert 'AGENT_CLIENT = "undercover-agent"' in script


def test_the_handlers_accounts_are_the_last_step_of_the_first_deploy(template):
    accounts = only(template, "Custom::Accounts")
    others = {
        name
        for name in template.to_json()["Resources"]
        if not name.startswith(("Accounts", "Upgraded"))
    }
    assert others <= set(accounts["DependsOn"])


def test_a_deploy_adds_the_handlers_again_only_for_a_change_to_them(template):
    """CloudFormation calls the script again only when these properties change."""
    accounts = only(template, "Custom::Accounts")["Properties"]
    [pool] = template.find_resources("AWS::Cognito::UserPool")
    [secret] = template.find_resources("AWS::SecretsManager::Secret")
    assert accounts.pop("ServiceToken")
    assert accounts == {
        "UserPool": {"Ref": pool},
        "PasswordSecret": {"Ref": secret},
        "Handlers": digest("data/handlers.json"),
        "Script": digest("cognito/create_user_pool.py"),
    }


def digest(file):
    return hashlib.sha256((REPO / file).read_bytes()).hexdigest()


def test_the_accounts_are_added_by_the_apis_image(template):
    kind = "AWS::Lambda::Function"
    api = only(template, kind, FunctionName="undercover-api")["Properties"]
    found = only(template, kind, FunctionName="undercover-api-accounts")["Properties"]
    assert found["ImageConfig"] == {"Command": ["accounts.handler"]}
    assert found["Code"] == api["Code"]


def test_the_accounts_function_changes_nothing_but_the_pools_accounts(template):
    [statements] = [
        found["Properties"]["PolicyDocument"]["Statement"]
        for name, found in template.find_resources("AWS::IAM::Policy").items()
        if name.startswith("AccountsApiAccountsServiceRole")
    ]
    [pool] = template.find_resources("AWS::Cognito::UserPool")
    [secret] = template.find_resources("AWS::SecretsManager::Secret")
    allowed = {
        action: statement["Resource"]
        for statement in statements
        for action in statement["Action"]
    }
    arn = {"Fn::GetAtt": [pool, "Arn"]}
    assert allowed == {
        "cognito-idp:DescribeUserPool": arn,
        "cognito-idp:ListResourceServers": arn,
        "cognito-idp:ListUserPoolClients": arn,
        "cognito-idp:AdminCreateUser": arn,
        "cognito-idp:AdminSetUserPassword": arn,
        "secretsmanager:GetSecretValue": {"Ref": secret},
        "secretsmanager:DescribeSecret": {"Ref": secret},
    }


def test_the_handlers_password_is_generated_and_only_its_place_is_printed(template):
    """It's as long as the one the script generates."""
    [(name, secret)] = template.find_resources("AWS::SecretsManager::Secret").items()
    assert set(secret["Properties"]) & {"SecretString", "GenerateSecretString"} == {
        "GenerateSecretString"
    }
    assert secret["Properties"]["GenerateSecretString"]["PasswordLength"] == 24
    command = json.dumps(template.to_json()["Outputs"]["PasswordCommand"]["Value"])
    assert "aws secretsmanager get-secret-value" in command
    assert json.dumps({"Ref": name}) in command
    assert "{{resolve:" not in command


def test_only_the_agents_client_has_its_scope_and_a_secret(template):
    kind = "AWS::Cognito::UserPoolClient"
    agent = only(template, kind, ClientName="undercover-agent")["Properties"]
    assert agent["GenerateSecret"] is True
    assert agent["AllowedOAuthFlows"] == ["client_credentials"]
    assert agent["AllowedOAuthScopes"] == ["undercover/agent"]
    assert agent["ExplicitAuthFlows"] == ["ALLOW_REFRESH_TOKEN_AUTH"]
    frontend = only(template, kind, ClientName="undercover-frontend")["Properties"]
    assert frontend["GenerateSecret"] is False
    assert "AllowedOAuthScopes" not in frontend


def test_each_part_has_its_settings(template):
    kind = "AWS::Lambda::Function"
    api = environment(template, kind, "Environment", FunctionName="undercover-api")
    assert set(api) == {
        "COGNITO_USER_POOL_ID",
        "COGNITO_CLIENT_ID",
        "UNDERCOVER_AGENT_RUNTIME",
        "UNDERCOVER_COPILOT_RUNTIME",
        "UNDERCOVER_CLAIM_PROMPT",
        "UNDERCOVER_RECIPE_PROMPT",
    }
    both = {"UNDERCOVER_API", "UNDERCOVER_GATEWAY_URL", "UNDERCOVER_ON_RUNTIME"}
    kind = "AWS::BedrockAgentCore::Runtime"
    claims_agent = environment(
        template, kind, AgentRuntimeName="undercover_claims_agent"
    )
    assert set(claims_agent) == {
        *both,
        "UNDERCOVER_FINISH_API",
        "UNDERCOVER_CLAIMS_MEMORY_ID",
        "COGNITO_USER_POOL_ID",
        "UNDERCOVER_AGENT_CLIENT_ID",
    }
    copilot = environment(template, kind, AgentRuntimeName="undercover_copilot_agent")
    assert set(copilot) == {
        *both,
        "UNDERCOVER_COPILOT_MEMORY_ID",
        "UNDERCOVER_COPILOT_GUARDRAIL_ID",
        "UNDERCOVER_COPILOT_GUARDRAIL_VERSION",
    }


def test_the_guardrail_blocks_harmful_content_and_prompt_attacks_alone(template):
    made = only(template, "AWS::Bedrock::Guardrail")["Properties"]
    strengths = {
        each["Type"]: (each["InputStrength"], each["OutputStrength"])
        for each in made["ContentPolicyConfig"]["FiltersConfig"]
    }
    # Bedrock refuses a prompt attack filter on what the model says.
    attack_in, attack_out = strengths.pop("PROMPT_ATTACK")
    assert (attack_in != "NONE", attack_out) == (True, "NONE")
    assert set(strengths) == {"HATE", "INSULTS", "SEXUAL", "VIOLENCE", "MISCONDUCT"}
    assert "NONE" not in {each for both in strengths.values() for each in both}
    policies = {name for name in made if name.endswith("PolicyConfig")}
    assert policies == {"ContentPolicyConfig"}


def test_the_copilot_uses_the_guardrails_published_version(template):
    kind = "AWS::BedrockAgentCore::Runtime"
    copilot = environment(template, kind, AgentRuntimeName="undercover_copilot_agent")
    [made] = template.find_resources("AWS::Bedrock::Guardrail")
    [version] = template.find_resources("AWS::Bedrock::GuardrailVersion")
    used = copilot["UNDERCOVER_COPILOT_GUARDRAIL_ID"]
    assert used == {"Fn::GetAtt": [made, "GuardrailId"]}
    used = copilot["UNDERCOVER_COPILOT_GUARDRAIL_VERSION"]
    assert used == {"Fn::GetAtt": [version, "Version"]}


def test_only_the_copilot_may_apply_the_guardrail_and_no_other(template):
    [made] = template.find_resources("AWS::Bedrock::Guardrail")
    applying = {
        name: statement["Resource"]
        for name, found in template.find_resources("AWS::IAM::Policy").items()
        for statement in found["Properties"]["PolicyDocument"]["Statement"]
        if "bedrock:ApplyGuardrail" in statement["Action"]
    }
    [(role, resource)] = applying.items()
    assert role.startswith("AgentsCopilotAgent")
    assert resource == {"Fn::GetAtt": [made, "GuardrailArn"]}


def test_a_changed_guardrail_publishes_a_version_and_keeps_the_one_before(monkeypatch):
    """CloudFormation publishes a version again only when its properties change. A
    session that's going may still use the one before."""

    def version():
        stack = cdk.Stack()
        guardrail.Guardrail(stack, "Guardrail")
        return only(Template.from_stack(stack), "AWS::Bedrock::GuardrailVersion")

    before = version()
    assert version() == before
    assert before["UpdateReplacePolicy"] == "Retain"
    assert before.get("DeletionPolicy", "Delete") == "Delete"
    monkeypatch.setattr(guardrail, "STRENGTH", "HIGH")
    assert version()["Properties"] != before["Properties"]


def test_the_app_answers_the_api_and_the_frontend_the_rest(template):
    integrations = template.find_resources("AWS::ApiGatewayV2::Integration")
    routes = {}
    for found in template.find_resources("AWS::ApiGatewayV2::Route").values():
        [_, [_, target]] = found["Properties"]["Target"]["Fn::Join"]
        uri = integrations[target["Ref"]]["Properties"]["IntegrationUri"]
        function = uri["Fn::GetAtt"][0]
        routes[found["Properties"]["RouteKey"]] = function.rstrip("0123456789ABCDEF")
    assert routes == {
        "ANY /api/{path+}": "Api",
        "ANY /": "FrontendServer",
        "ANY /{path+}": "FrontendServer",
    }


def test_the_gateway_enforces_its_policies_once_its_tools_are_there(template):
    gateway = only(template, "AWS::BedrockAgentCore::Gateway")["Properties"]
    assert gateway["AuthorizerType"] == "CUSTOM_JWT"
    assert (
        len(gateway["AuthorizerConfiguration"]["CustomJWTAuthorizer"]["AllowedClients"])
        == 2
    )
    assert gateway["PolicyEngineConfiguration"]["Mode"] == "ENFORCE"
    # AWS refuses an empty configuration, and a SearchType would add a search tool.
    assert set(gateway["ProtocolConfiguration"]["Mcp"]) == {"Instructions"}
    targets = template.find_resources("AWS::BedrockAgentCore::GatewayTarget")
    assert {each["Properties"]["Name"] for each in targets.values()} == {
        "undercover-app",
        "undercover-context",
    }
    policies = template.find_resources("AWS::BedrockAgentCore::Policy").values()
    assert len(policies) == 3
    for policy in policies:
        assert set(targets) <= set(policy["DependsOn"])


def test_the_gateway_may_call_the_context_layer_before_its_target_is_there(template):
    """AWS asks the context layer for its tools as it makes or changes the target."""
    [policy] = [
        name
        for name, found in template.find_resources("AWS::IAM::Policy").items()
        if "lambda:InvokeFunctionUrl" in json.dumps(found)
    ]
    kind = "AWS::BedrockAgentCore::GatewayTarget"
    target = only(template, kind, Name="undercover-context")
    assert policy in target["DependsOn"]


def test_the_payment_limit_waits_for_the_permit_it_limits(template):
    kind = "AWS::BedrockAgentCore::Policy"
    permit = {"Properties": {"Name": "undercover_allow_app_tools"}}
    [permit_id] = template.find_resources(kind, permit)
    limit = only(template, kind, Name="undercover_payment_limit")
    assert permit_id in limit["DependsOn"]


def test_the_gateway_calls_the_app_as_the_agent(template):
    target = only(
        template, "AWS::BedrockAgentCore::GatewayTarget", Name="undercover-app"
    )
    [given] = target["Properties"]["CredentialProviderConfigurations"]
    provider = given["CredentialProvider"]["OauthCredentialProvider"]
    assert provider["GrantType"] == "CLIENT_CREDENTIALS"
    assert provider["Scopes"] == ["undercover/agent"]


def test_only_the_frontend_and_the_app_are_open(template):
    """The app is at the HTTP API, and where the agent finishes a run, which has a
    function URL since the HTTP API ends any request at 30 seconds."""
    kind = "AWS::Lambda::Function"
    named = {"Properties": {"FunctionName": "undercover-api-finish"}}
    [finish] = template.find_resources(kind, named)
    urls = {
        found["Properties"]["TargetFunctionArn"]["Fn::GetAtt"][0]: (name, found)
        for name, found in template.find_resources("AWS::Lambda::Url").items()
    }
    url, opened = urls.pop(finish)
    assert opened["Properties"]["AuthType"] == "NONE"
    [(_, context)] = urls.values()
    assert context["Properties"]["AuthType"] == "AWS_IAM"
    public = [
        found["Properties"]["FunctionName"]["Fn::GetAtt"][0]
        for found in template.find_resources("AWS::Lambda::Permission").values()
        if found["Properties"]["Principal"] == "*"
    ]
    assert set(public) == {finish}
    claims_agent = environment(
        template,
        "AWS::BedrockAgentCore::Runtime",
        AgentRuntimeName="undercover_claims_agent",
    )
    assert claims_agent["UNDERCOVER_FINISH_API"] == {"Fn::GetAtt": [url, "FunctionUrl"]}


def test_both_runtimes_know_they_are_on_runtime(template):
    """The agent lets a request without a handler's token through only there, since
    AWS has already checked the caller."""
    kind = "AWS::BedrockAgentCore::Runtime"
    for name in ["undercover_claims_agent", "undercover_copilot_agent"]:
        found = environment(template, kind, AgentRuntimeName=name)
        assert found["UNDERCOVER_ON_RUNTIME"] == "true"


def artifact(template, name):
    kind = "AWS::BedrockAgentCore::Runtime"
    found = only(template, kind, AgentRuntimeName=name)
    return found["Properties"]["AgentRuntimeArtifact"]


@pytest.fixture
def made(tmp_path, monkeypatch):
    """Packages are made here, without their dependencies."""
    monkeypatch.setattr(packages, "BUILD", tmp_path)
    monkeypatch.setattr(packages, "run", lambda *command: "")


@pytest.mark.parametrize("name", ["claims_agent", "copilot_agent"])
def test_each_agent_runs_from_its_own_image_which_the_deploy_builds(
    assembly, template, name
):
    built = images(assembly)
    assert len(built) == 5  # One for each part of the packages.
    [image] = [each for each in built if f"/{name.title()}Image" in each["displayName"]]
    assert image["source"]["platform"] == "linux/arm64"
    [pushed] = image["destinations"].values()
    container = artifact(template, f"undercover_{name}")["ContainerConfiguration"]
    assert pushed["imageTag"] in json.dumps(container["ContainerUri"])


def test_only_the_agents_roles_may_pull_the_images(template):
    pulling = [
        name
        for name, policy in template.find_resources("AWS::IAM::Policy").items()
        if "ecr:BatchGetImage" in json.dumps(policy)
    ]
    claims_agent, copilot = sorted(pulling)
    assert claims_agent.startswith("AgentsClaimsAgent")
    assert copilot.startswith("AgentsCopilotAgent")


@pytest.mark.usefixtures("made")
@pytest.mark.parametrize("agent", ["claims_agent", "copilot_agent"])
def test_an_images_folder_has_its_agent_and_nothing_else_of_ours(agent):
    folder = packages.agent_image(agent)
    assert (folder / "Dockerfile").is_file()
    assert (folder / "agents" / agent / "entrypoint.py").is_file()
    assert [each.name for each in (folder / "agents").iterdir()] == [agent]
    assert not (folder / "agents" / agent / "tests").exists()


@pytest.mark.usefixtures("made")
def test_the_apis_image_folder_has_its_code_and_the_records_it_seeds():
    folder = packages.app()
    for file in [
        "Dockerfile",
        "accounts.py",
        "seed.py",
        "api/main.py",
        "cognito/create_user_pool.py",
        "data/handlers.json",
    ]:
        assert (folder / file).is_file()
    assert {each.name for each in folder.iterdir() if each.is_dir()} == {
        "api",
        "cognito",
        "context",
        "data",
    }
    # The prompts' text is in Bedrock, so the app has no copy to fall back on.
    assert not [*folder.rglob("claim.md"), *folder.rglob("recipe.md")]
    assert not [*folder.rglob("tests"), *folder.rglob(".*")]
    assert [*folder.rglob("Dockerfile")] == [folder / "Dockerfile"]


@pytest.mark.usefixtures("made")
def test_the_apis_image_takes_in_everything_in_its_folder():
    folder = packages.app()
    copied = {
        word
        for line in (folder / "Dockerfile").read_text(encoding="utf-8").splitlines()
        if line.startswith("COPY ")
        for word in line.split()[1:-1]
    }
    made = {each.name for each in folder.iterdir()} - {"Dockerfile"}
    assert made <= copied


@pytest.mark.usefixtures("made")
def test_the_context_layers_image_folder_has_its_code_and_nothing_else_of_ours():
    folder = packages.python_image("context", "context", "context")
    assert {each.name for each in folder.iterdir()} == {"Dockerfile", "context"}
    for file in ["server.py", "glossary.yaml", "policy_wording.md"]:
        assert (folder / "context" / file).is_file()
    assert not [*folder.rglob("tests"), *folder.rglob(".*")]


def test_the_frontends_image_folder_has_what_builds_the_page_and_serves_it(made):
    folder = packages.frontend()
    lists = {"package.json", "package-lock.json", "tsconfig.json"}
    assert {each.name for each in folder.iterdir()} == {
        "Dockerfile",
        "frontend",
        "page.py",
        *lists,
    }
    assert {each.name for each in (folder / "frontend").iterdir()} == {
        "index.html",
        "server.py",
        "src",
        "vite.config.ts",
    }
    assert not [*folder.rglob("*.test.*"), *folder.rglob(".*")]


def test_the_frontends_image_builds_the_page_the_handler_expects():
    """page.py puts the install's sign-in in place of the names the page has."""
    lines = (REPO / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    handler = (packages.HANDLERS / "page.py").read_text(encoding="utf-8")
    for setting, name in [
        ("COGNITO_USER_POOL_ID", "__USER_POOL_ID__"),
        ("COGNITO_CLIENT_ID", "__CLIENT_ID__"),
    ]:
        assert f"{setting}={name}" in lines
        assert f'b"{name}"' in handler
    node = (REPO / ".nvmrc").read_text(encoding="utf-8").strip()
    assert f"/node:{node}-slim AS page" in lines
    assert 'CMD ["page.handler"]' in lines


@pytest.mark.parametrize("module", ["api.main", "context.server"])
def test_each_functions_image_answers_requests_unless_told_otherwise(module):
    code = REPO.joinpath(*module.split(".")).with_suffix(".py")
    lines = (code.parent / "Dockerfile").read_text(encoding="utf-8")
    assert f'CMD ["{module}.handler"]' in lines
    assert re.search(r"^(def )?handler\b", code.read_text("utf-8"), re.MULTILINE)


@pytest.mark.parametrize(
    "module", ["agents.claims_agent.main", "agents.copilot_agent.copilot"]
)
def test_each_image_is_ready_for_runtime(module):
    """Sessions share a snapshot, so its OpenSSL must reseed, and the AgentCore SDK
    listens beyond localhost only when told it's in a container."""
    started = REPO.joinpath(*module.split(".")).with_suffix(".py")
    assert started.is_file()
    lines = (started.parent / "Dockerfile").read_text(encoding="utf-8")
    assert "dnf swap -y openssl-libs openssl-snapsafe-libs" in lines
    assert "DOCKER_CONTAINER=1" in lines
    assert re.search(r"^USER (?!0|root)", lines, re.MULTILINE)
    assert f'"{module}"' in lines


def test_no_role_may_make_a_workload_identity(template):
    """The agents fetch no key from AgentCore Identity."""
    assert "CreateWorkloadIdentity" not in json.dumps(
        template.find_resources("AWS::IAM::Policy")
    )
    assert not template.find_resources(
        "AWS::BedrockAgentCore::ApiKeyCredentialProvider"
    )


def test_no_role_reaches_another_region(template):
    for policy in template.find_resources("AWS::IAM::Policy").values():
        assert ":*:*:" not in json.dumps(policy)


def test_no_secret_is_in_the_template(template):
    agent = only(template, "AWS::BedrockAgentCore::OAuth2CredentialProvider")[
        "Properties"
    ]
    custom = agent["Oauth2ProviderConfigInput"]["CustomOauth2ProviderConfig"]
    assert custom["ClientSecret"]["Fn::GetAtt"][1] == "ClientSecret"


def test_deleting_the_stack_leaves_nothing(template):
    kept = [
        name
        for name, resource in template.to_json()["Resources"].items()
        if resource.get("DeletionPolicy", "Delete") != "Delete"
    ]
    assert kept == []


def test_deleting_the_stack_deletes_the_user_pool(template):
    """Protected from deletion, it would stop the stack from being deleted."""
    pool = only(template, "AWS::Cognito::UserPool")
    assert pool.get("DeletionPolicy", "Delete") == "Delete"
    assert pool["Properties"].get("DeletionProtection", "INACTIVE") == "INACTIVE"


def test_every_function_has_a_log_group_that_goes_with_the_stack(template):
    groups = template.find_resources("AWS::Logs::LogGroup")
    for found in template.find_resources("AWS::Lambda::Function").values():
        name = found["Properties"]["LoggingConfig"]["LogGroup"]["Ref"]
        own = f"/aws/lambda/{found['Properties']['FunctionName']}"
        assert groups[name]["Properties"]["LogGroupName"] == own
        assert groups[name]["DeletionPolicy"] == "Delete"


def test_the_log_groups_left_are_deleted_once_nothing_can_make_them_again(template):
    """What depends on a resource is deleted before it."""
    [left] = template.find_resources("Custom::LogGroups")
    for name, found in template.to_json()["Resources"].items():
        if not name.startswith("LogGroups"):
            assert left in found["DependsOn"], name


def test_the_log_groups_deleted_are_the_functions_and_the_runtimes(template):
    prefixes = only(template, "Custom::LogGroups")["Properties"]["Prefixes"]
    functions, runtimes = prefixes
    for found in template.find_resources("AWS::Lambda::Function").values():
        name = found["Properties"]["FunctionName"]
        assert f"/aws/lambda/{name}".startswith(functions)
    for found in template.find_resources("AWS::BedrockAgentCore::Runtime").values():
        name = found["Properties"]["AgentRuntimeName"]
        assert f"/aws/bedrock-agentcore/runtimes/{name}-1-DEFAULT".startswith(runtimes)


def test_what_deletes_the_log_groups_may_delete_only_ours_and_make_none(template):
    """Its last words would make its own again, after the stack had deleted it."""
    prefixes = only(template, "Custom::LogGroups")["Properties"]["Prefixes"]
    function = only(
        template, "AWS::Lambda::Function", FunctionName="undercover-log-groups"
    )
    role_name = function["Properties"]["Role"]["Fn::GetAtt"][0]
    role = template.to_json()["Resources"][role_name]["Properties"]
    assert "ManagedPolicyArns" not in role
    policies = [each["PolicyDocument"] for each in role.get("Policies", [])] + [
        found["Properties"]["PolicyDocument"]
        for found in template.find_resources("AWS::IAM::Policy").values()
        if {"Ref": role_name} in found["Properties"]["Roles"]
    ]
    assert "logs:CreateLogGroup" not in json.dumps(policies)
    [deleting] = [
        statement
        for policy in policies
        for statement in policy["Statement"]
        if "logs:DeleteLogGroup" in statement["Action"]
    ]
    assert deleting["Action"] == "logs:DeleteLogGroup"
    ends = [arn["Fn::Join"][1][-1] for arn in deleting["Resource"]]
    assert ends == [f":log-group:{prefix}*" for prefix in prefixes]


@pytest.mark.parametrize("name", ["api", "claims_agent"])
def test_every_model_in_our_records_may_be_called(name):
    """A handler can choose any of them, for the judge and for the claim agent."""
    policy = (REPO / f"cdk/policies/{name}_policy.json").read_text(encoding="utf-8")
    allowed = {
        arn.split("/", 1)[1]
        for statement in json.loads(policy)["Statement"]
        if statement["Action"] == "bedrock:InvokeModelWithResponseStream"
        for arn in statement["Resource"]
    }
    models = json.loads((REPO / "data/models.json").read_text(encoding="utf-8"))
    assert {each["model"] for each in models} <= allowed


def pushed(assembly):
    """Where each image the deploy builds goes, by its tag."""
    return {
        each["imageTag"]: each["repositoryName"]
        for image in images(assembly)
        for each in image["destinations"].values()
    }


def test_every_image_the_deploy_pushes_is_deleted_with_the_stack(assembly, template):
    deleted = [
        found["Properties"]
        for found in template.find_resources("Custom::Image").values()
    ]
    assert len(deleted) == 5
    assert {each["Tag"]: each["Repository"]["Fn::Sub"] for each in deleted} == pushed(
        assembly
    )


def test_an_image_is_deleted_once_nothing_runs_it(template):
    """What depends on a resource is deleted before it."""
    deleting = {
        found["Properties"]["Tag"]: name
        for name, found in template.find_resources("Custom::Image").items()
    }
    running = [
        found
        for kind in ["AWS::Lambda::Function", "AWS::BedrockAgentCore::Runtime"]
        for found in template.find_resources(kind).values()
        if "container-assets" in json.dumps(found["Properties"])
    ]
    assert len(running) == 8  # The API's image runs four of the functions.
    for found in running:
        properties = json.dumps(found["Properties"])
        [own] = [name for tag, name in deleting.items() if tag in properties]
        assert own in found["DependsOn"]


def test_a_changed_image_is_another_resource(template):
    """CloudFormation then deletes the one it replaced, once the update has worked. The
    name has nothing else in it, or a new name for a part would delete its image."""
    deleting = template.find_resources("Custom::Image")
    assert len(deleting) == 5
    for name, found in deleting.items():
        assert name.startswith(f"Images{found['Properties']['Tag']}")


def test_what_deletes_the_images_may_do_nothing_else_to_the_repository(
    assembly, template
):
    [policy] = [
        found["Properties"]["PolicyDocument"]["Statement"]
        for name, found in template.find_resources("AWS::IAM::Policy").items()
        if name.startswith("Images")
    ]
    [deleting] = policy
    assert deleting["Action"] == "ecr:BatchDeleteImage"
    assert deleting["Effect"] == "Allow"
    [*_, kind, repository] = deleting["Resource"]["Fn::Join"][1]
    assert kind == ":repository/"
    assert {repository["Fn::Sub"]} == set(pushed(assembly).values())
