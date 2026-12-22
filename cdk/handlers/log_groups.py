import boto3
import cfnresponse

NAME = "undercover-log-groups"  # A new name would have CloudFormation delete the old.


def handler(event, context):
    """Answer even when it fails, or CloudFormation waits an hour for it."""
    status, reason = cfnresponse.SUCCESS, None
    try:
        if event["RequestType"] == "Delete":
            for prefix in event["ResourceProperties"]["Prefixes"]:
                delete(prefix, context.log_group_name)
    except Exception as error:
        print(repr(error))
        status, reason = cfnresponse.FAILED, repr(error)
    cfnresponse.send(event, context, status, {}, NAME, reason=reason)


def delete(prefix, own):
    """Delete every log group with a prefix but this function's own."""
    logs = boto3.client("logs")
    pages = logs.get_paginator("describe_log_groups").paginate(
        logGroupNamePrefix=prefix
    )
    names = [group["logGroupName"] for page in pages for group in page["logGroups"]]
    for name in names:
        if name != own:
            logs.delete_log_group(logGroupName=name)
            print(f"Deleted {name}")
