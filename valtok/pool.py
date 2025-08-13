from __future__ import annotations
import math
from typing import TYPE_CHECKING, Union
from decimal import Decimal

if TYPE_CHECKING:
    from .token import Token
    from .wallet import Wallet

# Human-facing amounts accepted by helpers (converted with token.to_raw)
HumanAmount = Union[int, float, str, Decimal]


class Pool:
    """
    Two-token Constant-Product AMM (CPMM) with fees, fee stats, and router-like add-liquidity.

    Public API:
      - add_liquidity(wallet, amount0=None, amount1=None, token_in=None, amount_in=None, zap_excess=True)
          (human amounts → auto-scaled with token.to_raw)
      - add_liquidity_raw(wallet, amount0_raw=0, amount1_raw=0, zap_excess=True)
          (raw integers)
      - swap(wallet, token_in, amount_in_human, min_amount_out_human=0)
          (human amounts, auto-scaled; **main swap entry**)
      - swap_raw(wallet, token_in, amount_in_raw, min_amount_out_raw=0)
          (raw integers)
      - remove_liquidity(wallet, shares)
      - fee_stats(), reset_fee_stats()

    Notes:
      - Initial LP mint uses Uniswap V2 style with MINIMUM_LIQUIDITY locked (ownerless).
      - Dual input: deposits matched portion at pool ratio (no price impact), optional zap of leftovers.
      - One-sided: fee-aware internal zap to create a matched pair before mint.
      - All balances/reserves are in RAW integer units internally.
    """

    FEE_DEN = 10_000            # basis points denominator
    MINIMUM_LIQUIDITY = 1_000   # Uniswap V2 practice: forever-locked LP on first mint

    def __init__(self, token0: "Token", token1: "Token", fee_bps: int = 30):
        if token0 is token1:
            raise ValueError("Pool requires two distinct tokens")
        if not (1 <= fee_bps <= 100):  # 0.01% .. 1.00%
            raise ValueError("fee_bps must be between 1 and 100")
        self.token0 = token0
        self.token1 = token1
        self.reserve0 = 0
        self.reserve1 = 0
        self.total_shares = 0
        self.shares_of: dict["Wallet", int] = {}
        self.fee_bps = fee_bps

        # fee statistics (cumulative, in raw token units)
        self.fee_collected0 = 0  # fees collected on token0-input swaps
        self.fee_collected1 = 0  # fees collected on token1-input swaps

    # ───────────────────────────────── LP helpers ─────────────────────────────────

    def lp_of(self, wallet: "Wallet") -> int:
        return self.shares_of.get(wallet, 0)

    def _mint_shares(self, wallet: "Wallet", shares: int):
        if shares <= 0:
            return
        self.total_shares += shares
        self.shares_of[wallet] = self.lp_of(wallet) + shares

    def _burn_shares(self, wallet: "Wallet", shares: int):
        cur = self.lp_of(wallet)
        if shares <= 0 or shares > cur:
            return
        self.shares_of[wallet] = cur - shares
        self.total_shares -= shares

    # ───────────────────────────────── Fee math ───────────────────────────────────

    def _dx_effective(self, dx: int) -> int:
        """Input after fee (dx * (1 - fee))."""
        return (dx * (self.FEE_DEN - self.fee_bps)) // self.FEE_DEN

    def _quote_swap_out(self, token_in: "Token", amount_in_raw: int) -> int:
        """Pure math quote (no state change) for amount_out with fee (raw units)."""
        if amount_in_raw <= 0 or self.reserve0 == 0 or self.reserve1 == 0:
            return 0
        dx_eff = self._dx_effective(amount_in_raw)
        if token_in is self.token0:
            return (dx_eff * self.reserve1) // (self.reserve0 + dx_eff)
        elif token_in is self.token1:
            return (dx_eff * self.reserve0) // (self.reserve1 + dx_eff)
        else:
            return 0

    # ─────────────────────────────── Quotes (no state change) ───────────────────────────────

    def quote_swap_raw(self, token_in: "Token", amount_in_raw: int) -> int:
        """
        Raw quote for token_in -> token_out using current reserves and fee.
        Returns amount_out_raw. Does not modify state.
        """
        return self._quote_swap_out(token_in, amount_in_raw)

    def quote_swap(self, token_in: "Token", amount_in_human: HumanAmount) -> int:
        """
        Human-friendly quote. Converts input to raw and returns amount_out_raw (of the other token).
        Does not modify state.
        """
        if token_in is self.token0:
            amount_in_raw = self.token0.to_raw(amount_in_human)
        elif token_in is self.token1:
            amount_in_raw = self.token1.to_raw(amount_in_human)
        else:
            raise ValueError("token_in must be token0 or token1")
        return self._quote_swap_out(token_in, amount_in_raw)


    # ───────────────────────────────── Swaps ──────────────────────────────────────
    # Human main entry + raw variant.

    def swap(
            self,
            wallet: "Wallet",
            token_in: "Token",
            amount_in_human: HumanAmount,
            min_amount_out_human: HumanAmount = 0,
    ) -> int:
        """
        Human-friendly swap: token_in -> token_out.
        - amount_in_human and min_amount_out_human are in human units.
        - Returns amount_out_raw (raw units of the *other* token).
        """
        if token_in is self.token0:
            amount_in_raw = self.token0.to_raw(amount_in_human)
            min_out_raw = self.token1.to_raw(min_amount_out_human)
        elif token_in is self.token1:
            amount_in_raw = self.token1.to_raw(amount_in_human)
            min_out_raw = self.token0.to_raw(min_amount_out_human)
        else:
            raise ValueError("token_in must be token0 or token1")

        return self.swap_raw(wallet, token_in, amount_in_raw, min_out_raw)

    def swap_raw(self, wallet: "Wallet", token_in: "Token", amount_in_raw: int, min_amount_out_raw: int = 0):
        """
        Raw swap: token_in -> token_out with fee. Returns amount_out_raw.
        Prints and returns 0 on tiny/invalid swaps.
        """
        if amount_in_raw <= 0:
            raise ValueError("Swap amount must be > 0")
        if self.reserve0 == 0 or self.reserve1 == 0:
            print("[Pool] swap: pool empty; no-op.")
            return 0

        dx_eff = self._dx_effective(amount_in_raw)
        fee_amt = amount_in_raw - dx_eff
        if dx_eff <= 0:
            print("[Pool] swap: amount too small after fee; no-op.")
            return 0

        if token_in is self.token0:
            if wallet.balance_of(self.token0) < amount_in_raw:
                raise ValueError("Not enough balance for swap")
            out = (dx_eff * self.reserve1) // (self.reserve0 + dx_eff)
            if out <= 0 or out < min_amount_out_raw or out > self.reserve1:
                print("[Pool] swap: output too small; no-op.")
                return 0
            wallet.balance[self.token0] = wallet.balance_of(self.token0) - amount_in_raw
            self.reserve0 += amount_in_raw
            self.reserve1 -= out
            wallet._receive(self.token1, out)
            self.fee_collected0 += fee_amt
            return out

        elif token_in is self.token1:
            if wallet.balance_of(self.token1) < amount_in_raw:
                raise ValueError("Not enough balance for swap")
            out = (dx_eff * self.reserve0) // (self.reserve1 + dx_eff)
            if out <= 0 or out < min_amount_out_raw or out > self.reserve0:
                print("[Pool] swap: output too small; no-op.")
                return 0
            wallet.balance[self.token1] = wallet.balance_of(self.token1) - amount_in_raw
            self.reserve1 += amount_in_raw
            self.reserve0 -= out
            wallet._receive(self.token0, out)
            self.fee_collected1 += fee_amt
            return out

        else:
            raise ValueError("token_in must be token0 or token1")

    # ─────────────────────────────── Add liquidity ────────────────────────────────

    def add_liquidity(
            self,
            wallet: "Wallet",
            amount0: HumanAmount | None = None,
            amount1: HumanAmount | None = None,
            token_in: "Token" | None = None,
            amount_in: HumanAmount | None = None,
            zap_excess: bool = True,
    ):
        """
        Human-facing add:
          - If both amount0 and amount1 are provided -> dual add (zap leftovers if enabled).
          - If exactly one is provided -> single-sided add via fee-aware zap.
          - Else if (token_in, amount_in) is provided -> single-sided add for that token.
        Returns (used0_raw, used1_raw, minted_shares).
        """
        if (amount0 is not None or amount1 is not None) and (token_in is not None or amount_in is not None):
            raise ValueError("Specify either (amount0/amount1) OR (token_in/amount_in), not both.")

        # dual or single via amounts
        if amount0 is not None or amount1 is not None:
            a0 = self.token0.to_raw(amount0 or 0)
            a1 = self.token1.to_raw(amount1 or 0)
            return self.add_liquidity_raw(wallet, a0, a1, zap_excess=zap_excess)

        # single via (token_in, amount_in)
        if token_in is not None and amount_in is not None:
            raw = token_in.to_raw(amount_in)
            if token_in is self.token0:
                return self.add_liquidity_raw(wallet, amount0_raw=raw, amount1_raw=0, zap_excess=zap_excess)
            elif token_in is self.token1:
                return self.add_liquidity_raw(wallet, amount0_raw=0, amount1_raw=raw, zap_excess=zap_excess)
            else:
                raise ValueError("token_in must be token0 or token1")

        raise ValueError("Provide (amount0/amount1) or (token_in, amount_in).")

    def add_liquidity_raw(
            self,
            wallet: "Wallet",
            amount0_raw: int = 0,
            amount1_raw: int = 0,
            zap_excess: bool = True,
    ):
        """
        Raw add:
          - If pool empty: requires both tokens.
          - If pool live:
              * both >0 → deposit matched portion; optionally zap leftovers
              * one >0  → zap the single side
        Returns (used0_raw_total, used1_raw_total, minted_shares_total).
        """
        a0 = amount0_raw or 0
        a1 = amount1_raw or 0
        if a0 < 0 or a1 < 0:
            raise ValueError("Amounts must be >= 0")
        if a0 == 0 and a1 == 0:
            raise ValueError("At least one amount must be > 0")

        # ensure funds are available
        if wallet.balance_of(self.token0) < a0 or wallet.balance_of(self.token1) < a1:
            raise ValueError("Wallet does not have enough balance to add liquidity")

        # Bootstrap (requires both tokens)
        if self.total_shares == 0:
            if a0 == 0 or a1 == 0:
                print("[Pool] add_liquidity: initial add requires BOTH tokens; no-op.")
                return 0, 0, 0
            minted_total = math.isqrt(a0 * a1)
            if minted_total <= self.MINIMUM_LIQUIDITY:
                print("[Pool] add_liquidity: amounts too small for initial LP after MINIMUM_LIQUIDITY; no-op.")
                return 0, 0, 0
            minted_to_wallet = minted_total - self.MINIMUM_LIQUIDITY

            # apply: debit wallet, update reserves
            wallet.balance[self.token0] = wallet.balance_of(self.token0) - a0
            wallet.balance[self.token1] = wallet.balance_of(self.token1) - a1
            self.reserve0 += a0
            self.reserve1 += a1

            # mint LP (ownerless minimum + to wallet)
            self.total_shares += minted_total
            self.shares_of[wallet] = self.lp_of(wallet) + minted_to_wallet

            return a0, a1, minted_to_wallet

        # Live pool
        used0_total = 0
        used1_total = 0
        minted_total = 0

        # Case A: both provided → deposit matched portion first
        if a0 > 0 and a1 > 0:
            u0, u1, m = self._deposit_matched(wallet, a0, a1)
            used0_total += u0
            used1_total += u1
            minted_total += m

            # Optionally zap leftover sides
            if zap_excess:
                left0 = a0 - u0
                left1 = a1 - u1
                if left0 > 0:
                    u0b, u1b, mb = self._zap_in_and_deposit(wallet, self.token0, left0)
                    used0_total += u0b; used1_total += u1b; minted_total += mb
                if left1 > 0:
                    u0b, u1b, mb = self._zap_in_and_deposit(wallet, self.token1, left1)
                    used0_total += u0b; used1_total += u1b; minted_total += mb

            return used0_total, used1_total, minted_total

        # Case B: one-sided → zap that side
        if a0 > 0:
            return self._zap_in_and_deposit(wallet, self.token0, a0)
        else:  # a1 > 0
            return self._zap_in_and_deposit(wallet, self.token1, a1)

    # ─────────────────────────────── matched deposit ──────────────────────────────

    def _deposit_matched(self, wallet: "Wallet", a0: int, a1: int):
        """
        Deposit the matched portion at current pool ratio (no swap, no fee).
        Returns (used0, used1, minted).
        """
        if a0 <= 0 or a1 <= 0:
            print("[Pool] deposit_matched: amounts must be > 0; no-op.")
            return 0, 0, 0

        needed1 = (a0 * self.reserve1) // self.reserve0
        if needed1 <= a1:
            used0, used1 = a0, needed1
        else:
            used1 = a1
            used0 = (a1 * self.reserve0) // self.reserve1

        if used0 == 0 or used1 == 0:
            print("[Pool] deposit_matched: amounts too small after ratio match; no-op.")
            return 0, 0, 0

        minted0 = (used0 * self.total_shares) // self.reserve0
        minted1 = (used1 * self.total_shares) // self.reserve1
        minted = min(minted0, minted1)
        if minted == 0:
            print("[Pool] deposit_matched: contribution too small to mint LP; no-op.")
            return 0, 0, 0

        if wallet.balance_of(self.token0) < used0 or wallet.balance_of(self.token1) < used1:
            raise ValueError("Wallet balance changed; not enough to deposit matched portion")

        wallet.balance[self.token0] = wallet.balance_of(self.token0) - used0
        wallet.balance[self.token1] = wallet.balance_of(self.token1) - used1
        self.reserve0 += used0
        self.reserve1 += used1
        self._mint_shares(wallet, minted)
        return used0, used1, minted

    # ─────────────────────────────── one-sided zap ────────────────────────────────

    def _preview_minted_after_swap_and_add(self, token_in: "Token", dx_swap: int, dx_total: int):
        """
        Preview minted LP if we swap dx_swap of dx_total, then deposit the matched pair.
        Uses fee-aware swap quote and post-swap reserves. No state changes.
        """
        if dx_swap <= 0 or dx_swap >= dx_total:
            return (0, 0, 0)
        r0, r1, ts = self.reserve0, self.reserve1, self.total_shares
        if ts == 0 or r0 == 0 or r1 == 0:
            return (0, 0, 0)

        if token_in is self.token0:
            dy = self._quote_swap_out(self.token0, dx_swap)
            if dy <= 0 or dy >= r1:
                return (0, 0, 0)
            r0p = r0 + dx_swap
            r1p = r1 - dy
            used0 = dx_total - dx_swap
            used1 = dy
            minted0 = (used0 * ts) // r0p
            minted1 = (used1 * ts) // r1p
            return (used0, used1, min(minted0, minted1))
        elif token_in is self.token1:
            dx = self._quote_swap_out(self.token1, dx_swap)  # output in token0
            if dx <= 0 or dx >= r0:
                return (0, 0, 0)
            r1p = r1 + dx_swap
            r0p = r0 - dx
            used1 = dx_total - dx_swap
            used0 = dx
            minted0 = (used0 * ts) // r0p
            minted1 = (used1 * ts) // r1p
            return (used0, used1, min(minted0, minted1))
        else:
            return (0, 0, 0)

    def _optimal_swap_split(self, token_in: "Token", amount_in: int) -> int:
        """Heuristic: start from no-fee closed form, then hill-climb with fee-aware preview."""
        if amount_in <= 2 or self.total_shares == 0 or self.reserve0 == 0 or self.reserve1 == 0:
            return 0
        R = self.reserve0 if token_in is self.token0 else self.reserve1
        s = int(math.isqrt(R * (R + amount_in)) - R)  # closed-form seed
        s = max(1, min(amount_in - 1, s if s > 0 else amount_in // 2))

        _, _, best = self._preview_minted_after_swap_and_add(token_in, s, amount_in)
        if best == 0:
            for cand in (amount_in // 2, amount_in // 3, (2 * amount_in) // 3):
                if 1 <= cand <= amount_in - 1:
                    _, _, m = self._preview_minted_after_swap_and_add(token_in, cand, amount_in)
                    if m > best:
                        best, s = m, cand
            if best == 0:
                return 0

        step = max(1, amount_in // 8)
        while step > 0:
            improved = False
            for d in (+step, -step):
                cand = s + d
                if 1 <= cand <= amount_in - 1:
                    _, _, m = self._preview_minted_after_swap_and_add(token_in, cand, amount_in)
                    if m > best:
                        best, s = m, cand
                        improved = True
            if not improved:
                step //= 2
        return s

    def _zap_in_and_deposit(self, wallet: "Wallet", token_in: "Token", amount_in_raw: int):
        """
        One-sided add via fee-aware internal swap ("zap"), then matched deposit.
        Returns (used0, used1, minted). Amount is raw units of token_in.
        """
        if amount_in_raw <= 0:
            print("[Pool] zap_in: amount must be > 0; no-op.")
            return 0, 0, 0
        if self.total_shares == 0 or self.reserve0 == 0 or self.reserve1 == 0:
            print("[Pool] zap_in: pool empty; provide BOTH tokens initially. no-op.")
            return 0, 0, 0
        if token_in not in (self.token0, self.token1):
            raise ValueError("token_in must be token0 or token1")
        if wallet.balance_of(token_in) < amount_in_raw:
            raise ValueError("Not enough balance to zap")

        s = self._optimal_swap_split(token_in, amount_in_raw)
        if s <= 0 or s >= amount_in_raw:
            print("[Pool] zap_in: amount too small to split; no-op.")
            return 0, 0, 0

        out = self.swap_raw(wallet, token_in, s)  # fee applied & counted
        if out <= 0:
            print("[Pool] zap_in: swap yielded 0; no-op.")
            return 0, 0, 0

        if token_in is self.token0:
            used0 = amount_in_raw - s
            used1 = out
        else:
            used1 = amount_in_raw - s
            used0 = out

        return self._deposit_matched(wallet, used0, used1)

    # ─────────────────────────────── Remove liquidity ─────────────────────────────

    def remove_liquidity(self, wallet: "Wallet", shares: int):
        if shares <= 0:
            raise ValueError("Shares must be > 0")
        if shares > self.lp_of(wallet):
            raise ValueError("Not enough LP shares to withdraw")
        if self.total_shares == 0:
            print("[Pool] remove_liquidity: pool empty; no-op.")
            return 0, 0

        amount0 = (shares * self.reserve0) // self.total_shares
        amount1 = (shares * self.reserve1) // self.total_shares
        if amount0 == 0 and amount1 == 0:
            print("[Pool] remove_liquidity: shares too small to redeem; no-op.")
            return 0, 0

        self._burn_shares(wallet, shares)
        self.reserve0 -= amount0
        self.reserve1 -= amount1
        wallet._receive(self.token0, amount0)
        wallet._receive(self.token1, amount1)
        return amount0, amount1

    # ─────────────────────────────── Fee stats API ────────────────────────────────

    def fee_stats(self) -> tuple[int, int]:
        return self.fee_collected0, self.fee_collected1

    def reset_fee_stats(self):
        self.fee_collected0 = 0
        self.fee_collected1 = 0


# ─────────────────────────────── Printing helper ────────────────────────────────

def print_pool(pool: Pool, full: bool = False):
    """
    Decimals-aware pool printout using each token's format().

    - compact (full=False): reserves, LP supply, fees, and *frozen tokens* (locked by MINIMUM_LIQUIDITY).
    - full=True: additionally lists each wallet's LP shares and percent of pool.
    """
    t0, t1 = pool.token0, pool.token1
    f0, f1 = pool.fee_stats()

    # frozen tokens proportional to permanently locked MINIMUM_LIQUIDITY shares
    if pool.total_shares > 0 and pool.total_shares >= pool.MINIMUM_LIQUIDITY:
        frozen0 = (pool.reserve0 * pool.MINIMUM_LIQUIDITY) // pool.total_shares
        frozen1 = (pool.reserve1 * pool.MINIMUM_LIQUIDITY) // pool.total_shares
    else:
        frozen0 = 0
        frozen1 = 0

    print(f"Pool [{t0.name}/{t1.name}]  (fee: {pool.fee_bps/100:.2f}%)")
    print(f"  Reserves: {t0.format(pool.reserve0)} {t0.name} | {t1.format(pool.reserve1)} {t1.name}")
    print(f"  Total LP shares: {pool.total_shares}")
    print(f"  Frozen (locked): {t0.format(frozen0)} {t0.name} | {t1.format(frozen1)} {t1.name}")
    print(f"  Fees collected: {t0.format(f0)} {t0.name} | {t1.format(f1)} {t1.name}")

    if full:
        print("  LP holders:")
        if not pool.shares_of:
            print("    (none)")
        else:
            # sort by wallet name, then id fallback
            items = sorted(
                pool.shares_of.items(),
                key=lambda kv: ((kv[0].name or ""), id(kv[0]))
            )
            for wallet, shares in items:
                pct = (shares * 10000 // pool.total_shares) if pool.total_shares else 0  # basis points
                pct_str = f"{pct/100:.2f}%"
                label = wallet.name or f"wallet@{hex(id(wallet))}"
                print(f"    - {label}: {shares} shares ({pct_str})")
    print()

def print_swap_quote(pool: Pool, token_in: "Token", amount_in_human: HumanAmount):
    """
    Decimals-aware console quote, e.g.:
      Quote: 250.500000 TokenB -> 11.461978 TokenA
    """
    out_raw = pool.quote_swap(token_in, amount_in_human)
    if token_in is pool.token0:
        token_out = pool.token1
    elif token_in is pool.token1:
        token_out = pool.token0
    else:
        raise ValueError("token_in must be token0 or token1")

    # Show input and output using each token's decimals
    in_raw = token_in.to_raw(amount_in_human)
    print(
        f"Quote: {token_in.format(in_raw)} {token_in.name} "
        f"-> {token_out.format(out_raw)} {token_out.name}"
    )
