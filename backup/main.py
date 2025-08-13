import math

class Token:
    def __init__(self, name: str, supply: int):
        if supply < 0:
            raise ValueError("Initial supply must be >= 0")
        self.name = name
        self.supply = supply
        self.vault = supply

    def mint(self, amount: int):
        if amount <= 0:
            raise ValueError("Mint amount must be > 0")
        self.supply += amount
        self.vault += amount

    def burn(self, amount: int):
        if amount <= 0:
            raise ValueError("Burn amount must be > 0")
        if amount > self.vault:
            raise ValueError("Not enough in vault to burn")
        self.supply -= amount
        self.vault -= amount

    def send_to_wallet(self, wallet: "Wallet", amount: int):
        if amount <= 0:
            raise ValueError("Send amount must be > 0")
        if amount > self.vault:
            raise ValueError("Not enough in token vault")
        self.vault -= amount
        wallet._receive(self, amount)

class Wallet:
    def __init__(self):
        self.balance: dict[Token, int] = {}

    def balance_of(self, token: Token) -> int:
        return self.balance.get(token, 0)

    def _receive(self, token: Token, amount: int):
        self.balance[token] = self.balance_of(token) + amount

    def return_to_vault(self, token: Token, amount: int):
        if amount <= 0:
            raise ValueError("Return amount must be > 0")
        if amount > self.balance_of(token):
            raise ValueError("Not enough balance in wallet")
        self.balance[token] = self.balance_of(token) - amount
        token.vault += amount

    def transfer(self, to_wallet: "Wallet", token: Token, amount: int):
        if amount <= 0:
            raise ValueError("Transfer amount must be > 0")
        if amount > self.balance_of(token):
            raise ValueError("Not enough balance to transfer")
        self.balance[token] = self.balance_of(token) - amount
        to_wallet.balance[token] = to_wallet.balance_of(token) + amount

class Pool:
    """
    Simple constant-product style liquidity pool (no swaps implemented yet).
    - Holds reserves of token0 and token1
    - Mints LP shares on add_liquidity; burns them on remove_liquidity
    """
    def __init__(self, token0: Token, token1: Token):
        if token0 is token1:
            raise ValueError("Pool requires two distinct tokens")
        self.token0 = token0
        self.token1 = token1
        self.reserve0 = 0
        self.reserve1 = 0
        self.total_shares = 0  # total LP supply
        self.shares_of: dict[Wallet, int] = {}  # LP balance per wallet

    def lp_of(self, wallet: Wallet) -> int:
        return self.shares_of.get(wallet, 0)

    def _mint_shares(self, wallet: Wallet, shares: int):
        if shares <= 0:
            raise ValueError("Shares to mint must be > 0")
        self.total_shares += shares
        self.shares_of[wallet] = self.lp_of(wallet) + shares

    def _burn_shares(self, wallet: Wallet, shares: int):
        if shares <= 0:
            raise ValueError("Shares to burn must be > 0")
        if shares > self.lp_of(wallet):
            raise ValueError("Not enough LP shares")
        self.shares_of[wallet] = self.lp_of(wallet) - shares
        self.total_shares -= shares

    def add_liquidity(self, wallet: Wallet, amount0: int, amount1: int):
        """
        Wallet contributes token0 and token1.
        If contribution rounds down to zero LP shares, do nothing and return (0,0,0).
        Returns (used0, used1, minted_shares).
        """
        if amount0 <= 0 or amount1 <= 0:
            raise ValueError("Both token amounts must be > 0")
        if wallet.balance_of(self.token0) < amount0 or wallet.balance_of(self.token1) < amount1:
            raise ValueError("Wallet does not have enough balance to add liquidity")

        # Precompute used amounts and minted shares WITHOUT touching balances.
        if self.total_shares == 0:
            used0, used1 = amount0, amount1
            minted = math.isqrt(used0 * used1)
            if minted == 0:
                print("[Pool] add_liquidity: amounts too small for initial LP mint; no-op.")
                return 0, 0, 0
        else:
            # Keep ratio reserve1/reserve0
            needed1 = (amount0 * self.reserve1) // self.reserve0
            if needed1 <= amount1:
                used0, used1 = amount0, needed1
            else:
                used1 = amount1
                used0 = (amount1 * self.reserve0) // self.reserve1

            if used0 == 0 or used1 == 0:
                print("[Pool] add_liquidity: amounts too small after ratio match; no-op.")
                return 0, 0, 0

            shares0 = (used0 * self.total_shares) // self.reserve0
            shares1 = (used1 * self.total_shares) // self.reserve1
            minted = min(shares0, shares1)
            if minted == 0:
                print("[Pool] add_liquidity: contribution too small to mint LP; no-op.")
                return 0, 0, 0

        # Apply state changes now that we know it's meaningful.
        wallet.balance[self.token0] = wallet.balance_of(self.token0) - used0
        wallet.balance[self.token1] = wallet.balance_of(self.token1) - used1
        self.reserve0 += used0
        self.reserve1 += used1
        self._mint_shares(wallet, minted)

        return used0, used1, minted


    def remove_liquidity(self, wallet: Wallet, shares: int):
        """
        Burns 'shares' from wallet and returns proportional amounts.
        If the result would be (0,0), do nothing and return (0,0).
        """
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

        # Apply state changes
        self._burn_shares(wallet, shares)
        self.reserve0 -= amount0
        self.reserve1 -= amount1
        wallet._receive(self.token0, amount0)
        wallet._receive(self.token1, amount1)

        return amount0, amount1

def print_token(token: Token):
    print(f"Token: {token.name}")
    print(f"  Supply: {token.supply}")
    print(f"  Vault:  {token.vault}")
    print()

def print_wallet(name: str, wallet: Wallet):
    print(f"Wallet {name} balances:")
    if not wallet.balance:
        print("  (empty)")
        print()
    else:
        for token, amt in wallet.balance.items():
            print(f"  {token.name}: {amt}")
    print()

def print_pool(pool: Pool):
    print(f"Pool [{pool.token0.name}/{pool.token1.name}]")
    print(f"  Reserves: {pool.reserve0} {pool.token0.name} | {pool.reserve1} {pool.token1.name}")
    print(f"  Total LP shares: {pool.total_shares}")
    print()

def print_lp(name: str, pool: Pool, wallet: Wallet):
    print(f"LP of {name} in pool: {pool.lp_of(wallet)}")
    print()


def main():
    t0 = Token("TokenA", 1_000_000)
    t1 = Token("TokenB", 1_000_000)

    w1 = Wallet()
    w2 = Wallet()

    # Fund wallets from vaults
    t0.send_to_wallet(w1, 100_000)
    t1.send_to_wallet(w1, 100_000)
    t0.send_to_wallet(w2, 200_000)
    t1.send_to_wallet(w2, 200_000)

    pool = Pool(t0, t1)

    print("Step 1: === Initial ===")
    print_token(t0); print_token(t1)
    print_wallet("w1", w1); print_wallet("w2", w2)
    print_pool(pool); print_lp("w1", pool, w1); print()

    print("Step 2: === w1 adds liquidity ===")
    pool.add_liquidity(w1, 60000, 10000)
    print_wallet("w1", w1); print_pool(pool); print_lp("w1", pool, w1); print()
    pool.add_liquidity(w1, 20, 1)
    print_wallet("w1", w1); print_pool(pool); print_lp("w1", pool, w1); print()

"""
    print("=== Initial ===")
    print_token(t0); print_token(t1)
    print_wallet("w1", w1); print_wallet("w2", w2)
    print_pool(pool); print_lp("w1", pool, w1); print()

    print("=== w1 adds liquidity (3000, 6000) ===")
    used0, used1, minted = pool.add_liquidity(w1, 3000, 6000)
    print(f"Used: {used0} {t0.name}, {used1} {t1.name}; Minted LP: {minted}")
    print_wallet("w1", w1); print_pool(pool); print_lp("w1", pool, w1); print()

    print("=== w2 adds liquidity (2000, 4000) ===")
    used0, used1, minted = pool.add_liquidity(w2, 2000, 4000)
    print(f"Used: {used0} {t0.name}, {used1} {t1.name}; Minted LP: {minted}")
    print_wallet("w2", w2); print_pool(pool); print_lp("w2", pool, w2); print()

    print("=== w1 removes half of their LP ===")
    half = pool.lp_of(w1) // 2
    a0, a1 = pool.remove_liquidity(w1, half)
    print(f"Returned: {a0} {t0.name}, {a1} {t1.name}")
    print_wallet("w1", w1); print_pool(pool); print_lp("w1", pool, w1); print()
    """
if __name__ == "__main__":
    main()
