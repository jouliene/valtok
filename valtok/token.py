from __future__ import annotations
from typing import TYPE_CHECKING, Union
from decimal import Decimal, InvalidOperation

if TYPE_CHECKING:
    from wallet import Wallet


HumanAmount = Union[int, float, str, Decimal]


class Token:
    """
    Fungible token stored in smallest integer units (raw).
    Public API is human-friendly:
      - Constructor `supply` is in human units (default).
      - send_to_wallet(amount) accepts human units.
      - send_raw(wallet, raw_amount) moves raw units.
    """
    def __init__(self, name: str, supply: HumanAmount, decimals: int = 0, *, supply_is_human: bool = True):
        if not (0 <= decimals <= 18):
            raise ValueError("decimals must be between 0 and 18")
        self.name = name
        self.decimals = decimals
        self._factor = 10 ** decimals  # scale factor to raw

        # Scale supply
        if supply_is_human:
            raw_supply = self.to_raw(supply)
        else:
            if isinstance(supply, (float, str, Decimal)):
                raise TypeError("When supply_is_human=False, supply must be an int raw value")
            raw_supply = int(supply)

        if raw_supply < 0:
            raise ValueError("Initial supply must be >= 0")

        self.supply = raw_supply   # raw/base units (int)
        self.vault = raw_supply    # raw/base units (int)

    # ------------------ conversions ------------------

    def to_raw(self, amount: HumanAmount) -> int:
        """
        Convert a human amount to raw integer units using this token's decimals.
        Accepts int | float | str | Decimal.
        - Rejects negative values.
        - Rejects more fractional precision than `decimals`.
        """
        # Fast path for ints (e.g., 10 -> 10 * 10^d)
        if isinstance(amount, int):
            if amount < 0:
                raise ValueError("Amount must be >= 0")
            return amount * self._factor

        # Robust path for floats/str/Decimal
        try:
            q = Decimal(str(amount))  # avoid float binary quirks
        except (InvalidOperation, ValueError):
            raise ValueError(f"Invalid human amount: {amount!r}") from None

        if q < 0:
            raise ValueError("Amount must be >= 0")

        scaled = q * Decimal(self._factor)

        # Ensure we didn't exceed fractional precision (must be an integer after scaling)
        if scaled != scaled.to_integral_value():
            raise ValueError(f"Too many fractional digits for token with {self.decimals} decimals")

        return int(scaled)

    # ------------------ monetary ops (RAW) ------------------

    def mint(self, raw_amount: int):
        if raw_amount <= 0:
            raise ValueError("Mint amount must be > 0")
        self.supply += raw_amount
        self.vault += raw_amount

    def burn(self, raw_amount: int):
        if raw_amount <= 0:
            raise ValueError("Burn amount must be > 0")
        if raw_amount > self.vault:
            raise ValueError("Not enough in vault to burn")
        self.supply -= raw_amount
        self.vault -= raw_amount

    # ------------------ transfers ------------------

    # Human-friendly: accept human units and scale to raw
    def send_to_wallet(self, wallet: "Wallet", amount: HumanAmount):
        raw = self.to_raw(amount)
        self.send_raw(wallet, raw)

    # Raw: move raw units directly
    def send_raw(self, wallet: "Wallet", raw_amount: int):
        if raw_amount <= 0:
            raise ValueError("Send amount must be > 0")
        if raw_amount > self.vault:
            raise ValueError("Not enough in token vault")
        self.vault -= raw_amount
        wallet._receive(self, raw_amount)

    # ------------------ formatting / printing ------------------

    def format(self, raw_amount: int) -> str:
        """
        Format a non-negative raw amount using this token's decimals.
        Example: decimals=6, raw=10_000_000 -> "10.000000"
        """
        if raw_amount < 0:
            raise ValueError("Amount must be >= 0")
        d = self.decimals
        if d == 0:
            return str(raw_amount)
        s = str(raw_amount).rjust(d + 1, "0")
        int_part = s[:-d] if len(s) > d else "0"
        frac_part = s[-d:]
        return f"{int_part}.{frac_part}"

    def pretty(self) -> str:
        return (
            f"Token: {self.name}\n"
            f"  Decimals: {self.decimals}\n"
            f"  Supply: {self.format(self.supply)} (raw {self.supply})\n"
            f"  Vault:  {self.format(self.vault)} (raw {self.vault})"
        )


def print_token(token: Token):
    print(token.pretty())
    print()
