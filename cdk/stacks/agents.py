from pathlib import Path

from aws_cdk import Duration
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_ecr_assets as images
from constructs import Construct

from stacks.functions import allow
from stacks.guardrail import Guardrail
from stacks.install import Install

strategies = agentcore.MemoryStrategy


class Agents(Construct):
    def __init__(
        self,
        scope: Construct,
        name: str,
        install: Install,
        gateway_url: str,
    ) -> None:
        super().__init__(scope, name)
        sign_in = install.sign_in
        self.claims_memory = self.make_memory(
            "undercover_claims_memory",
            strategies.using_semantic(
                strategy_name="customer_facts",
                namespaces=["/customers/{actorId}/facts/"],
            ),
            strategies.using_summarization(
                strategy_name="claim_summaries",
                namespaces=["/customers/{actorId}/claims/{sessionId}/"],
            ),
        )
        self.copilot_memory = self.make_memory(
            "undercover_copilot_memory",
            strategies.using_user_preference(
                strategy_name="handler_preferences",
                namespaces=["/handlers/{actorId}/preferences/"],
            ),
            strategies.using_semantic(
                strategy_name="handler_facts",
                namespaces=["/handlers/{actorId}/facts/"],
            ),
        )
        both = {
            "UNDERCOVER_API": install.address,
            "UNDERCOVER_GATEWAY_URL": gateway_url,
            "UNDERCOVER_ON_RUNTIME": "true",
        }
        self.claims_agent = self.make_runtime(
            "claims_agent",
            install.packages.claims_agent,
            "cdk/policies/claims_agent_policy.json",
            both
            | {
                "UNDERCOVER_FINISH_API": install.finish_address,
                "UNDERCOVER_CLAIMS_MEMORY_ID": self.claims_memory.memory_id,
                "COGNITO_USER_POOL_ID": sign_in.pool_id,
                "UNDERCOVER_AGENT_CLIENT_ID": sign_in.agent_client_id,
            },
        )
        guardrail = Guardrail(self, "Guardrail")
        self.copilot_agent = self.make_runtime(
            "copilot_agent",
            install.packages.copilot,
            "cdk/policies/copilot_agent_policy.json",
            both
            | {"UNDERCOVER_COPILOT_MEMORY_ID": self.copilot_memory.memory_id}
            | guardrail.settings(),
        )
        guardrail.allow(self.copilot_agent.role)

    def make_memory(
        self, name: str, *kept: agentcore.ManagedMemoryStrategy
    ) -> agentcore.Memory:
        return agentcore.Memory(
            self,
            name,
            memory_name=name,
            expiration_duration=Duration.days(7),
            memory_strategies=list(kept),
        )

    def make_runtime(
        self,
        name: str,
        folder: Path,
        policy: str,
        environment: dict[str, str],
    ) -> agentcore.Runtime:
        """A runtime as agentcore/agentcore.json has it, on platform version V2. Its
        image is built from the folder."""
        # Made here, since from_asset would make it too late for Images to find it.
        image = images.DockerImageAsset(
            self,
            f"{name.title()}Image",
            directory=str(folder),
            platform=images.Platform.LINUX_ARM64,
        )
        runtime = agentcore.Runtime(
            self,
            name.title(),
            runtime_name=f"undercover_{name}",
            agent_runtime_artifact=agentcore.AgentRuntimeArtifact.from_ecr_repository(
                image.repository, image.image_tag
            ),
            platform_version=agentcore.PlatformVersion.V2,
            lifecycle_configuration=agentcore.LifecycleConfiguration(
                idle_runtime_session_timeout=Duration.seconds(60)
            ),
            environment_variables=environment,
        )
        allow(runtime.role, policy)
        return runtime
