from html import escape
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Channel = Literal["email"]
Category = Literal["question", "bug", "billing", "feature"]
Urgency = Literal["low", "medium", "high", "critical"]


class Ticket(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    channel: Channel
    sender: str
    subject: str
    body: str = Field(min_length=1)

    def as_prompt(self) -> str:
        # Escaped so a body containing "</ticket>" can't close the delimiter early.
        return (
            f"<ticket>\n<from>{escape(self.sender, quote=False)}</from>\n<subject>{escape(self.subject, quote=False)}</subject>\n"
            f"<body>\n{escape(self.body, quote=False)}\n</body>\n</ticket>"
        )


class Classification(BaseModel):
    category: Category = Field(
        description="question: how to do something, or a problem the customer can fix "
        "themselves with the docs (documented errors, password resets, limits, known issues "
        "with a workaround). bug: Fluxdesk behaving wrongly in a way the customer cannot fix. "
        "billing: charges, refunds, invoices, plans. feature: a request for something Fluxdesk "
        "does not do yet."
    )
    urgency: Urgency = Field(
        description="Judge impact on the customer's work, not their tone. low: cosmetic, "
        "a question with no deadline, or a workaround exists. medium: hinders work or has a "
        "deadline, but work continues. high: blocks one customer's work, or money taken in "
        "error. critical: a whole workspace or many customers down, or data lost."
    )

    @property
    def must_escalate(self) -> bool:
        return self.category == "billing" or self.urgency in ("high", "critical")
