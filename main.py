from valtok.pool import Pool, print_pool, print_swap_quote
from valtok.token import Token
from valtok.wallet import Wallet, print_wallet

def main():
    A = Token("TokenA", 100_000, decimals=6)
    B = Token("TokenB",  20_000, decimals=6)

    w1 = Wallet("w1")
    w2 = Wallet("w2")

    A.send_to_wallet(w1, 60_000)
    B.send_to_wallet(w1, 10_000)
    A.send_to_wallet(w2, 15_000)
    B.send_to_wallet(w2, 10_000)

    pool = Pool(A, B, fee_bps=30)

    # Bootstrap pool (must add both)
    pool.add_liquidity(w1, amount0=60_000, amount1=10_000)
    print_pool(pool)

    # ------- QUOTES (no state change) -------
    print_swap_quote(pool, token_in=B, amount_in_human="250.5")
    out_raw_estimate = pool.quote_swap(B, "250.5")  # same as above but returns raw
    print(f"(raw out estimate): {out_raw_estimate}\n")

    # Now actually swap (human)
    pool.swap(w2, token_in=B, amount_in_human="250.5", min_amount_out_human="0")
    print_wallet(w2)
    print_pool(pool)

if __name__ == "__main__":
    main()
