"""AIOS Applications — applications that run within the AIOS operating system.

Applications use the AI CEO for orchestration, JARVIS for UI,
and the Event Bus for inter-component communication. The CEO
continues running independently after launching any application.

Built-in applications:
- CodeRunner: Execute and analyze code in any language
- ResearchAssistant: Deep web research with source tracking
- CodeReviewBot: Autonomous git monitoring and code review
"""

from aios.apps.base import AIOSApp, AppConfig, AppResult, AppState

__all__ = [
    "AIOSApp",
    "AppConfig",
    "AppResult",
    "AppState",
]
