"""The report the agent must return at the end of an investigation.

This class is used twice: its schema goes to Claude with every request, and Claude's final
answer comes back as a Report object. The descriptions are instructions that Claude reads.
"""

from typing import Literal

from pydantic import BaseModel, Field


class Report(BaseModel):
    # Claude fills the fields in this order, so it lists the facts before it draws a conclusion.
    evidence: list[str] = Field(
        description="The facts that support your conclusion, one per item. Name the tool each came from.")
    root_cause: str = Field(
        description="What went wrong and why, in one or two sentences.")

    # Fixed choices, so the evals can grade these two automatically.
    category: Literal["crash", "out_of_memory", "disk_full", "slow_database", "bad_config", "unknown"] = Field(
        description="The kind of failure. Use unknown if none of the others fits, or if the evidence "
                    "does not settle it.")
    faulty_service: Literal["postgres", "inventory-svc", "orders-api", "unknown"] = Field(
        description="The service where the fault is, which may not be the one showing the errors.")

    proposed_fix: str = Field(
        description="What a human should do to fix it. You cannot do it yourself.")
