import json
from hashlib import sha256

from aws_cdk import CfnDeletionPolicy
from aws_cdk import aws_bedrock as bedrock
from aws_cdk import aws_iam as iam
from constructs import Construct

HARMFUL = ["HATE", "INSULTS", "SEXUAL", "VIOLENCE", "MISCONDUCT"]
# Handlers write about thefts, injuries and fraud, and give the Copilot orders, which
# HIGH would block more often by mistake.
STRENGTH = "MEDIUM"
BLOCKED_MESSAGE = (
    "I can't help with that message, since our safety check blocked it. If it was about"
    " your work, try putting it another way."
)
BLOCKED_ANSWER = (
    "I can't show that answer, since our safety check blocked it. Try asking another"
    " way."
)


class Guardrail(Construct):
    """The guardrail on the Copilot's model calls: it blocks harmful content and prompt
    attacks, and allows everything else."""

    def __init__(self, scope: Construct, name: str) -> None:
        super().__init__(scope, name)
        # Bedrock checks for prompt attacks only in what the model is sent.
        strengths = [(kind, STRENGTH, STRENGTH) for kind in HARMFUL]
        strengths.append(("PROMPT_ATTACK", STRENGTH, "NONE"))
        self.made = bedrock.CfnGuardrail(
            self,
            "Copilot",
            name="undercover-copilot",
            description="Blocks harmful content and prompt attacks in the Copilot",
            blocked_input_messaging=BLOCKED_MESSAGE,
            blocked_outputs_messaging=BLOCKED_ANSWER,
            content_policy_config=bedrock.CfnGuardrail.ContentPolicyConfigProperty(
                filters_config=[
                    bedrock.CfnGuardrail.ContentFilterConfigProperty(
                        type=kind, input_strength=sent, output_strength=said
                    )
                    for kind, sent, said in strengths
                ]
            ),
        )
        # CloudFormation publishes a version again only when its properties change, so
        # its description has the settings' hash. The version that one replaces is
        # kept, since a session that's going may still use it. Deleting the guardrail
        # deletes every version.
        settings = json.dumps([strengths, BLOCKED_MESSAGE, BLOCKED_ANSWER])
        self.version = bedrock.CfnGuardrailVersion(
            self,
            "CopilotVersion",
            guardrail_identifier=self.made.attr_guardrail_id,
            description=f"sha256 {sha256(settings.encode()).hexdigest()}",
        )
        self.version.cfn_options.update_replace_policy = CfnDeletionPolicy.RETAIN

    def settings(self) -> dict[str, str]:
        """What tells the Copilot which guardrail to use."""
        return {
            "UNDERCOVER_COPILOT_GUARDRAIL_ID": self.made.attr_guardrail_id,
            "UNDERCOVER_COPILOT_GUARDRAIL_VERSION": self.version.attr_version,
        }

    def allow(self, role: iam.IRole) -> None:
        """Let a role use this guardrail, and no other, on its model calls."""
        role.add_to_principal_policy(
            iam.PolicyStatement(
                actions=["bedrock:ApplyGuardrail"],
                resources=[self.made.attr_guardrail_arn],
            )
        )
