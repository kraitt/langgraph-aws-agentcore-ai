import cfnresponse


def handler(event, context):
    text = event["ResourceProperties"]["Text"].lower()
    cfnresponse.send(event, context, cfnresponse.SUCCESS, {"Text": text}, text)
