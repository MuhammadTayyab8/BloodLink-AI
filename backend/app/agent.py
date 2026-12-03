"""Entry point for Google's dev UI:  uv run adk web .
It lets you chat with the Intake Agent directly in the browser."""
from app.agents import intake_agent as root_agent

__all__ = ["root_agent"]
