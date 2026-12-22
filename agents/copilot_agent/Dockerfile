# The Copilot on AgentCore Runtime. `cdk deploy` builds this for ARM64 from the
# folder cdk/stacks/packages.py makes, not from the root of the repo.
FROM public.ecr.aws/amazonlinux/amazonlinux:2023

# Every session starts from one snapshot of the process. This OpenSSL reseeds after it;
# the usual one could give two sessions the same random values.
RUN dnf swap -y openssl-libs openssl-snapsafe-libs \
    && dnf install -y python3.12 python3.12-pip \
    && dnf clean all

WORKDIR /app

# The packages change less often than the code, so they have a layer of their own.
COPY requirements.txt .
RUN python3.12 -m pip install --no-cache-dir --only-binary :all: -r requirements.txt

COPY agents/copilot_agent agents/copilot_agent

# DOCKER_CONTAINER has the AgentCore SDK listen on 0.0.0.0, not only on localhost.
ENV DOCKER_CONTAINER=1 PYTHONUNBUFFERED=1
USER 1000:1000
EXPOSE 8080

# opentelemetry-instrument traces the agent and sends the traces to CloudWatch.
CMD ["opentelemetry-instrument", "python3.12", "-m", "agents.copilot_agent.copilot"]
