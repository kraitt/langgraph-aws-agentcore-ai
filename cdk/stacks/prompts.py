from hashlib import sha256

from aws_cdk import CfnDeletionPolicy
from aws_cdk import aws_bedrock as bedrock
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from constructs import Construct

from stacks.packages import INFRASTRUCTURE

FILES = INFRASTRUCTURE / "prompts"
PROMPTS = {
    "claim": "The claim agent's instructions",
    "recipe": "The improver's recipe",
}
# These two are api/prompts.py's too.
VARIANT = "text"
SHIPPED = "Shipped with UnderCover"


class Prompts(Construct):
    """The claim agent's instructions and the improver's recipe in Amazon Bedrock Prompt
    Management, each from its file, with a version the app can use. From then on the
    app publishes versions of its own."""

    def __init__(self, scope: Construct, name: str) -> None:
        super().__init__(scope, name)
        self.made = {
            prompt: self.prompt(prompt, description)
            for prompt, description in PROMPTS.items()
        }

    def prompt(self, prompt: str, description: str) -> bedrock.CfnPrompt:
        text = (FILES / f"{prompt}.md").read_text(encoding="utf-8")
        made = bedrock.CfnPrompt(
            self,
            prompt.title(),
            name=f"undercover-{prompt}",
            description=description,
            default_variant=VARIANT,
            variants=[
                bedrock.CfnPrompt.PromptVariantProperty(
                    name=VARIANT,
                    template_type="TEXT",
                    template_configuration=bedrock.CfnPrompt.PromptTemplateConfigurationProperty(
                        text=bedrock.CfnPrompt.TextPromptTemplateConfigurationProperty(
                            text=text
                        )
                    ),
                )
            ],
        )
        # CloudFormation publishes a version again only when its properties change, so
        # its description has the text's hash. The version that one replaces is kept,
        # since our records may name it. Deleting the prompt deletes every version.
        version = bedrock.CfnPromptVersion(
            self,
            f"{prompt.title()}Version",
            prompt_arn=made.attr_arn,
            description=f"{SHIPPED}, sha256 {sha256(text.encode()).hexdigest()}",
        )
        version.cfn_options.update_replace_policy = CfnDeletionPolicy.RETAIN
        return made

    def give(self, function: lambda_.Function) -> None:
        """Tell a function which prompts are ours, and let it read and change them."""
        arns = [made.attr_arn for made in self.made.values()]
        for prompt, made in self.made.items():
            setting = f"UNDERCOVER_{prompt.upper()}_PROMPT"
            function.add_environment(setting, made.attr_arn)
        function.add_to_role_policy(
            iam.PolicyStatement(
                actions=[
                    "bedrock:GetPrompt",
                    "bedrock:ListPrompts",
                    "bedrock:UpdatePrompt",
                    "bedrock:CreatePromptVersion",
                    # AWS checks this against the prompt too, even for one version.
                    "bedrock:DeletePrompt",
                ],
                resources=[*arns, *(f"{arn}:*" for arn in arns)],
            )
        )
