"""Public API for the Programas (application launcher) feature package."""

from src.features.programas.launcher import ProgramLauncherService, launch_program

__all__ = ["ProgramLauncherService", "launch_program"]
