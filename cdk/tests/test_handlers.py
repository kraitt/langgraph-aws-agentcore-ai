import base64
import importlib
import sys
from types import ModuleType, SimpleNamespace

import pytest

SCRIPT = b'configure("__USER_POOL_ID__", "__CLIENT_ID__")'
PICTURE = bytes(range(256))


@pytest.fixture
def page(monkeypatch):
    """The page's handler around a stand-in for frontend/server.py."""
    files = {"/app.js": SCRIPT, "/logo.png": PICTURE}

    def serve(event, _context):
        body = base64.b64encode(files[event["rawPath"]]).decode()
        return {"statusCode": 200, "body": body, "isBase64Encoded": True}

    frontend = ModuleType("frontend")
    frontend.server = SimpleNamespace(handler=serve)
    monkeypatch.setitem(sys.modules, "frontend", frontend)
    monkeypatch.setenv("USER_POOL_ID", "eu-west-2_AbC")
    monkeypatch.setenv("CLIENT_ID", "client")
    monkeypatch.delitem(sys.modules, "page", raising=False)
    return importlib.import_module("page")


def test_the_page_has_this_installs_sign_in(page):
    reply = page.handler({"rawPath": "/app.js"}, None)
    assert base64.b64decode(reply["body"]) == b'configure("eu-west-2_AbC", "client")'
    assert reply["statusCode"] == 200
    assert reply["isBase64Encoded"] is True


def test_other_files_are_served_as_they_are(page):
    reply = page.handler({"rawPath": "/logo.png"}, None)
    assert base64.b64decode(reply["body"]) == PICTURE


def test_a_text_is_put_in_lower_case(monkeypatch):
    sent = []
    cfnresponse = ModuleType("cfnresponse")
    cfnresponse.SUCCESS = "SUCCESS"
    cfnresponse.send = lambda *given: sent.append(given[2:])
    monkeypatch.setitem(sys.modules, "cfnresponse", cfnresponse)
    lowercase = importlib.import_module("lowercase")
    lowercase.handler({"ResourceProperties": {"Text": "AbCdE"}}, None)
    assert sent == [("SUCCESS", {"Text": "abcde"}, "abcde")]


@pytest.fixture
def records(monkeypatch):
    """The seed's handler around stand-ins for api/db.py and api/store.py,
    with no records yet."""
    found = SimpleNamespace(version=0, seeds=0, upgrades=0)

    def seed():
        found.seeds += 1
        found.version = 19
        return 26

    api = ModuleType("api")
    api.db = SimpleNamespace(VERSION=19, version=lambda: found.version, seed=seed)
    api.store = SimpleNamespace(where=lambda: "DynamoDB in eu-west-2")

    def upgrade():
        found.upgrades += 1
        found.version = 19

    api.upgrade = SimpleNamespace(FROM=18, run=upgrade)
    monkeypatch.setitem(sys.modules, "api", api)
    monkeypatch.delitem(sys.modules, "seed", raising=False)
    found.handler = importlib.import_module("seed").handler
    return found


def seeding(kind, resource="Custom::Seed"):
    return {"RequestType": kind, "ResourceType": resource}


def test_records_with_the_prompts_in_them_are_upgraded_last_and_never_seeded(records):
    records.version = 18
    records.handler(seeding("Update"), None)
    assert (records.seeds, records.upgrades) == (0, 0)
    records.handler(seeding("Create", "Custom::Upgrade"), None)
    assert (records.seeds, records.upgrades) == (0, 1)
    records.handler(seeding("Update", "Custom::Upgrade"), None)
    assert (records.seeds, records.upgrades) == (0, 1)


def test_a_new_install_is_seeded(records, capsys):
    assert records.handler(seeding("Create"), None) == {}
    assert records.seeds == 1
    assert capsys.readouterr().out == "Seeded 26 claims into DynamoDB in eu-west-2\n"


def test_records_from_an_earlier_build_are_seeded_again(records):
    records.version = 17
    records.handler(seeding("Update"), None)
    assert records.seeds == 1


def test_records_from_this_build_are_kept(records):
    records.version = 19
    records.handler(seeding("Update"), None)
    assert records.seeds == 0


def test_deleting_the_stack_seeds_nothing(records):
    records.handler(seeding("Delete"), None)
    assert records.seeds == 0


POOL = "eu-west-2_AbC"
KEPT_AT = "arn:of-the-password"


@pytest.fixture
def accounts(monkeypatch):
    """The accounts' handler around stand-ins for boto3 and the script, and what the
    script was run with."""
    runs = []
    secrets = SimpleNamespace(
        get_secret_value=lambda SecretId: {"SecretString": f"-secret of {SecretId}"}
    )
    boto3 = ModuleType("boto3")
    boto3.client = {"secretsmanager": secrets}.__getitem__
    cognito = ModuleType("cognito")
    cognito.create_user_pool = SimpleNamespace(main=runs.append)
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    monkeypatch.setitem(sys.modules, "cognito", cognito)
    monkeypatch.delitem(sys.modules, "accounts", raising=False)
    handler = importlib.import_module("accounts").handler
    return SimpleNamespace(handler=handler, runs=runs)


def accounts_event(kind):
    properties = {"UserPool": POOL, "PasswordSecret": KEPT_AT}
    return {"RequestType": kind, "ResourceProperties": properties}


@pytest.mark.parametrize("kind", ["Create", "Update"])
def test_a_deploy_adds_the_handlers_to_its_own_pool(accounts, kind):
    """The password is joined to its option, so that one which starts with a dash isn't
    taken for an option."""
    assert accounts.handler(accounts_event(kind), None) == {}
    assert accounts.runs == [["--pool", POOL, f"--password=-secret of {KEPT_AT}"]]


def test_deleting_the_stack_adds_no_handlers(accounts):
    assert accounts.handler(accounts_event("Delete"), None) == {}
    assert accounts.runs == []


OWN_LOGS = "/aws/lambda/undercover-log-groups"
PREFIXES = ["/aws/lambda/undercover-", "/aws/bedrock-agentcore/runtimes/undercover_"]
LEFT = [
    "/aws/bedrock-agentcore/runtimes/undercover_claims_agent-1-DEFAULT",
    "/aws/bedrock-agentcore/runtimes/undercover_copilot_agent-2-DEFAULT",
    "/aws/lambda/undercover-seeder",
]
OTHERS = ["/aws/bedrock-agentcore/runtimes/another-3-DEFAULT", "/aws/lambda/another"]


@pytest.fixture
def log_groups(monkeypatch):
    """The log groups' handler around stand-ins for CloudWatch, with a page for each
    group, and for cfnresponse."""
    found = SimpleNamespace(names={*LEFT, *OTHERS, OWN_LOGS}, sent=[], refused=False)

    def pages(logGroupNamePrefix):
        for name in sorted(found.names):
            if name.startswith(logGroupNamePrefix):
                yield {"logGroups": [{"logGroupName": name}]}

    def delete(logGroupName):
        if found.refused:
            raise PermissionError("not allowed")
        found.names.remove(logGroupName)

    def send(_event, _context, status, _data, physical_id, reason=None):
        found.sent.append((status, physical_id, reason))

    logs = SimpleNamespace(
        get_paginator={"describe_log_groups": SimpleNamespace(paginate=pages)}.get,
        delete_log_group=delete,
    )
    boto3 = ModuleType("boto3")
    boto3.client = {"logs": logs}.__getitem__
    cfnresponse = ModuleType("cfnresponse")
    cfnresponse.SUCCESS, cfnresponse.FAILED = "SUCCESS", "FAILED"
    cfnresponse.send = send
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    monkeypatch.setitem(sys.modules, "cfnresponse", cfnresponse)
    monkeypatch.delitem(sys.modules, "log_groups", raising=False)
    handler = importlib.import_module("log_groups").handler

    def call(kind):
        event = {"RequestType": kind, "ResourceProperties": {"Prefixes": PREFIXES}}
        handler(event, SimpleNamespace(log_group_name=OWN_LOGS))

    found.call = call
    return found


def test_deleting_the_stack_deletes_the_log_groups_left_and_no_others(log_groups):
    """Its own is the stack's to delete, once it has stopped writing to it."""
    log_groups.call("Delete")
    assert log_groups.names == {*OTHERS, OWN_LOGS}
    [(status, _, _)] = log_groups.sent
    assert status == "SUCCESS"


def test_a_deploy_deletes_no_log_groups(log_groups):
    """And answers with one name, since CloudFormation deletes what changes its name."""
    log_groups.call("Create")
    log_groups.call("Update")
    assert log_groups.names == {*LEFT, *OTHERS, OWN_LOGS}
    [made, updated] = log_groups.sent
    assert made == updated
    assert made[0] == "SUCCESS"
    assert made[1]


def test_cloudformation_hears_that_a_log_group_was_not_deleted(log_groups):
    """It would wait an hour for an answer that never came."""
    log_groups.refused = True
    log_groups.call("Delete")
    [(status, _, reason)] = log_groups.sent
    assert status == "FAILED"
    assert "not allowed" in reason


REPOSITORY = "cdk-hnb659fds-container-assets-123456789012-eu-west-2"
TAG = "5f0c"


@pytest.fixture
def images(monkeypatch):
    """The images' handler around stand-ins for cfnresponse and for ECR, which says in
    its answer which images it didn't delete, and raises nothing for them."""
    found = SimpleNamespace(
        repositories={REPOSITORY: {TAG, "another"}}, sent=[], refusal=None
    )

    class RepositoryNotFoundException(Exception):
        pass

    def delete(repositoryName, imageIds):
        if repositoryName not in found.repositories:
            raise RepositoryNotFoundException(repositoryName)
        tags = found.repositories[repositoryName]
        [image] = imageIds
        failure = found.refusal or (
            None if image["imageTag"] in tags else "ImageNotFound"
        )
        if failure:
            why = {"failureCode": failure, "failureReason": f"It's {failure}"}
            return {"imageIds": [], "failures": [{"imageId": image, **why}]}
        tags.remove(image["imageTag"])
        return {"imageIds": [image], "failures": []}

    def send(_event, _context, status, _data, physical_id, reason=None):
        found.sent.append((status, physical_id, reason))

    ecr = SimpleNamespace(
        batch_delete_image=delete,
        exceptions=SimpleNamespace(
            RepositoryNotFoundException=RepositoryNotFoundException
        ),
    )
    boto3 = ModuleType("boto3")
    boto3.client = {"ecr": ecr}.__getitem__
    cfnresponse = ModuleType("cfnresponse")
    cfnresponse.SUCCESS, cfnresponse.FAILED = "SUCCESS", "FAILED"
    cfnresponse.send = send
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    monkeypatch.setitem(sys.modules, "cfnresponse", cfnresponse)
    monkeypatch.delitem(sys.modules, "images", raising=False)
    handler = importlib.import_module("images").handler

    def call(kind):
        properties = {"Repository": REPOSITORY, "Tag": TAG}
        handler({"RequestType": kind, "ResourceProperties": properties}, None)

    found.call = call
    return found


def test_deleting_an_image_leaves_the_others_in_the_repository(images):
    """Every CDK app in the region has its images there."""
    images.call("Delete")
    assert images.repositories == {REPOSITORY: {"another"}}
    assert images.sent == [("SUCCESS", TAG, None)]


def test_a_deploy_deletes_no_image_it_has_just_pushed(images):
    images.call("Create")
    images.call("Update")
    assert images.repositories == {REPOSITORY: {TAG, "another"}}
    assert images.sent == [("SUCCESS", TAG, None)] * 2


@pytest.mark.parametrize("left", [{REPOSITORY: {"another"}}, {}])
def test_an_image_gone_already_does_not_stop_the_stack_from_being_deleted(images, left):
    """Whether it went alone or with the whole repository."""
    images.repositories = left
    images.call("Delete")
    assert images.sent == [("SUCCESS", TAG, None)]


def test_cloudformation_hears_that_an_image_was_not_deleted(images):
    images.refusal = "ImageReferencedByManifestList"
    images.call("Delete")
    [(status, tag, reason)] = images.sent
    assert (status, tag) == ("FAILED", TAG)
    assert "ImageReferencedByManifestList" in reason
