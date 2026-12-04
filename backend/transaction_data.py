from typing import Optional

from pydantic import BaseModel

from backend.money import PositiveMoney


class SendMoneyData(BaseModel):

    # Ignored for identity: the sender is ALWAYS the logged-in user (from the
    # token). Kept optional so the old frontend payload is still accepted.
    sender_email: Optional[str] = None

    receiver_email: str

    # gt=0: a negative amount used to reverse the transfer and pull money
    # out of the receiver's account.
    amount: PositiveMoney

    category: str

    note: str
