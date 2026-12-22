"""The UnderCover Copilot on AgentCore Runtime: what its Docker image starts.

The Copilot is the AgentCore app in entrypoint.py, which npm run dev serves on the
laptop. The deployment builds the image from the Dockerfile beside this file.
"""

from agents.copilot_agent.entrypoint import app

if __name__ == "__main__":
    app.run()
