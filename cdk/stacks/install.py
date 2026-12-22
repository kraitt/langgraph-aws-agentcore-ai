from dataclasses import dataclass

from stacks.packages import Packages
from stacks.sign_in import SignIn


@dataclass(frozen=True)
class Install:
    packages: Packages
    sign_in: SignIn
    address: str  # Where the frontend and the app are.
    finish_address: str  # Where the agent finishes a run.
