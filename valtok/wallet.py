from __future__ import annotations
from decimal import Decimal
from typing import TYPE_CHECKING, Union

if TYPE_CHECKING:
    from token_model import Token  # type hints only

# Human amount types accepted by the human-facing methods
HumanAmount = Union[int, float, str, Decimal]


class Wallet:
    def __init__(self, name: str = ""):
        """
        Optional `name` is used for printing/logging.
        Balances map Token -> raw int amount.
        """
        self.name = name
        self.balance: dict["Token", int] = {}

    # ---------- queries ----------

    def balance_of(self, token: "Token") -> int:
        """Return balance in RAW units (smallest units)."""
        return self.balance.get(token, 0)

    # internal credit used by token/pool
    def _receive(self, token: "Token", raw_amount: int):
        self.balance[token] = self.balance_of(token) + raw_amount

    # ---------- vault interactions (human + raw) ----------

    def return_to_vault(self, token: "Token", amount: HumanAmount):
        """
        Human-facing: move `amount` (human units) from this wallet back to token vault.
        Example: with decimals=6, amount=1.23 -> raw 1_230_000.
        """
        raw = token.to_raw(amount)
        self.return_to_vault_raw(token, raw)

    def return_to_vault_raw(self, token: "Token", raw_amount: int):
        """Raw units version of return_to_vault()."""
        if raw_amount <= 0:
            raise ValueError("Return amount must be > 0")
        if raw_amount > self.balance_of(token):
            raise ValueError("Not enough balance in wallet")
        self.balance[token] = self.balance_of(token) - raw_amount
        token.vault += raw_amount

    # ---------- wallet ↔ wallet (human + raw) ----------

    def transfer(self, to_wallet: "Wallet", token: "Token", amount: HumanAmount):
        """
        Human-facing: transfer `amount` (human units) of `token` to `to_wallet`.
        """
        raw = token.to_raw(amount)
        self.transfer_raw(to_wallet, token, raw)

    def transfer_raw(self, to_wallet: "Wallet", token: "Token", raw_amount: int):
        """Raw units version of transfer()."""
        if raw_amount <= 0:
            raise ValueError("Transfer amount must be > 0")
        if raw_amount > self.balance_of(token):
            raise ValueError("Not enough balance to transfer")
        self.balance[token] = self.balance_of(token) - raw_amount
        to_wallet.balance[token] = to_wallet.balance_of(token) + raw_amount

    # ---------- printing ----------

    def pretty(self) -> str:
        """
        Human-readable balances. Uses each token's decimals via token.format(raw_amount).
        """
        header = f"Wallet {self.name} balances:" if self.name else "Wallet balances:"
        lines = [header]
        if not self.balance:
            lines.append("  (empty)")
        else:
            for token, amt in sorted(self.balance.items(), key=lambda kv: kv[0].name):
                lines.append(f"  {token.name}: {token.format(amt)} (raw {amt})")
        return "\n".join(lines)


# Single, simple print helper
def print_wallet(wallet: Wallet):
    print(wallet.pretty())
    print()  # trailing newline for readability
