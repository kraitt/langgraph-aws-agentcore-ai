import boto3
import cfnresponse


def handler(event, context):
    """Answer even when it fails, or CloudFormation waits an hour for it."""
    image = event["ResourceProperties"]
    status, reason = cfnresponse.SUCCESS, None
    try:
        if event["RequestType"] == "Delete":
            delete(image["Repository"], image["Tag"])
    except Exception as error:
        print(repr(error))
        status, reason = cfnresponse.FAILED, repr(error)
    cfnresponse.send(event, context, status, {}, image["Tag"], reason=reason)


def delete(repository, tag):
    """Delete the image with a tag, unless it's gone already."""
    ecr = boto3.client("ecr")
    try:
        answer = ecr.batch_delete_image(
            repositoryName=repository, imageIds=[{"imageTag": tag}]
        )
    except ecr.exceptions.RepositoryNotFoundException:
        print(f"{repository} is gone, and {tag} with it")
        return
    for failure in answer["failures"]:
        if failure["failureCode"] != "ImageNotFound":
            raise RuntimeError(f"{failure['failureCode']}: {failure['failureReason']}")
    print(f"Deleted {tag}")
