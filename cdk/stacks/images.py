from aws_cdk import CustomResource, Duration
from aws_cdk import aws_lambda as lambda_
from aws_cdk.aws_ecr_assets import DockerImageAsset
from constructs import Construct

from stacks.functions import log_group
from stacks.packages import HANDLERS

NAME = "undercover-images"


class Images(Construct):
    """Deletes the images the deploy pushed. They aren't in the stack but in the CDK's
    own repository, which has other apps' images too, so it deletes ours by their tags
    and never looks for any."""

    def __init__(self, scope: Construct, name: str) -> None:
        super().__init__(scope, name)
        self.function = lambda_.Function(
            self,
            "Function",
            function_name=NAME,
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=lambda_.Code.from_inline((HANDLERS / "images.py").read_text()),
            timeout=Duration.minutes(1),
            log_group=log_group(self, "Logs", NAME),
        )

    def delete_after_use(self) -> None:
        """Delete each image once every part made so far that runs it is gone.
        CloudFormation deletes what depends on a resource before the resource."""
        for part in self.node.scope.node.children:
            for each in part.node.find_all():
                if isinstance(each, DockerImageAsset):
                    part.node.add_dependency(self.pushed(each))

    def pushed(self, image: DockerImageAsset) -> Construct:
        """The resource whose deletion deletes an image. Its name is the image's tag, so
        a changed image has a new one, and CloudFormation deletes the old one, and its
        image, once the update has worked."""
        tag = image.image_tag
        if made := self.node.try_find_child(tag):
            return made
        image.repository.grant(self.function, "ecr:BatchDeleteImage")
        return CustomResource(
            self,
            tag,
            service_token=self.function.function_arn,
            resource_type="Custom::Image",
            properties={"Repository": image.repository.repository_name, "Tag": tag},
        )
