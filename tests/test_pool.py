import io
import math
import unittest
from contextlib import redirect_stdout
from decimal import Decimal

from valtok.token import Token
from valtok.wallet import Wallet
from valtok.pool import Pool, print_pool


class PoolTestCase(unittest.TestCase):
    # ---------- helpers ----------
    def make_basic_pool(self, decimals=0):
        """Create tokens, wallets and an empty pool with default fee 0.30% (30 bps)."""
        A = Token("A", 0, decimals=decimals)
        B = Token("B", 0, decimals=decimals)
        w1 = Wallet("w1")
        w2 = Wallet("w2")
        pool = Pool(A, B, fee_bps=30)
        return A, B, w1, w2, pool

    def fund_and_bootstrap(self, A_amount, B_amount, decimals=0):
        """Bootstrap pool with exact raw amounts, returns objects and minted."""
        A, B, w1, w2, pool = self.make_basic_pool(decimals=decimals)
        # mint raw to token vaults and fund w1
        A.mint(A_amount)
        B.mint(B_amount)
        A.send_raw(w1, A_amount)
        B.send_raw(w1, B_amount)
        used0, used1, minted = pool.add_liquidity_raw(w1, A_amount, B_amount)
        self.assertEqual((used0, used1), (A_amount, B_amount))
        return A, B, w1, w2, pool, minted


# =========================== BOOTSTRAP / INITIAL LP ============================

class TestBootstrap(PoolTestCase):
    def test_initial_add_requires_both_tokens(self):
        A, B, w1, w2, pool = self.make_basic_pool(decimals=0)
        A.mint(1000)
        A.send_raw(w1, 1000)

        # single-sided initial add => no-op
        used0, used1, minted = pool.add_liquidity_raw(w1, amount0_raw=1000, amount1_raw=0)
        self.assertEqual((used0, used1, minted), (0, 0, 0))
        self.assertEqual((pool.reserve0, pool.reserve1, pool.total_shares), (0, 0, 0))
        self.assertEqual(w1.balance_of(A), 1000)

    def test_initial_add_mints_with_minimum_liquidity(self):
        A, B, w1, w2, pool = self.make_basic_pool(decimals=0)
        A.mint(60_000)
        B.mint(10_000)
        A.send_raw(w1, 60_000)
        B.send_raw(w1, 10_000)

        used0, used1, minted_to_wallet = pool.add_liquidity_raw(w1, 60_000, 10_000)
        minted_total = math.isqrt(60_000 * 10_000)
        self.assertEqual(used0, 60_000)
        self.assertEqual(used1, 10_000)
        self.assertEqual(pool.total_shares, minted_total)
        self.assertEqual(pool.lp_of(w1), minted_total - pool.MINIMUM_LIQUIDITY)

        # Frozen tokens proportional to MINIMUM_LIQUIDITY shares
        frozen0 = (pool.reserve0 * pool.MINIMUM_LIQUIDITY) // pool.total_shares
        frozen1 = (pool.reserve1 * pool.MINIMUM_LIQUIDITY) // pool.total_shares
        self.assertGreater(frozen0, 0)
        self.assertGreater(frozen1, 0)

    def test_initial_add_too_small_vs_minimum_liquidity(self):
        A, B, w1, w2, pool = self.make_basic_pool(decimals=0)
        # tiny amounts -> sqrt(a0*a1) <= MINIMUM_LIQUIDITY => no-op
        A.mint(10)
        B.mint(10)
        A.send_raw(w1, 10)
        B.send_raw(w1, 10)
        used0, used1, minted = pool.add_liquidity_raw(w1, 10, 10)
        self.assertEqual((used0, used1, minted), (0, 0, 0))
        self.assertEqual(pool.total_shares, 0)
        self.assertEqual((pool.reserve0, pool.reserve1), (0, 0))


# ================================ SWAPS / QUOTES ===============================

class TestSwapsQuotes(PoolTestCase):
    def test_quote_then_swap_raw_match_and_fees_increment(self):
        # bootstrap with decimals=0
        A, B, w1, w2, pool, minted = self.fund_and_bootstrap(60_000, 10_000, decimals=0)

        # fund w2 with B for swap
        B.mint(1_000)
        B.send_raw(w2, 1_000)

        dx = 250
        quote_out = pool.quote_swap_raw(B, dx)
        self.assertGreater(quote_out, 0)

        # fees before
        f0_before, f1_before = pool.fee_stats()

        # execute swap
        out_exec = pool.swap_raw(w2, token_in=B, amount_in_raw=dx, min_amount_out_raw=0)
        self.assertEqual(out_exec, quote_out)  # quote equals execution when called back-to-back
        self.assertEqual(w2.balance_of(B), 1_000 - dx)
        self.assertEqual(w2.balance_of(A), out_exec)

        # fee accounted on B-input side
        f0_after, f1_after = pool.fee_stats()
        self.assertEqual(f0_after, f0_before)
        self.assertGreater(f1_after, f1_before)  # B-input fees

    def test_human_swap_and_quote(self):
        # decimals=6 to exercise human scaling
        A, B, w1, w2, pool = self.make_basic_pool(decimals=6)
        A.mint(60_000 * 10**6)
        B.mint(10_000 * 10**6)
        A.send_raw(w1, 60_000 * 10**6)
        B.send_raw(w1, 10_000 * 10**6)
        pool.add_liquidity_raw(w1, 60_000 * 10**6, 10_000 * 10**6)

        B.mint(1_000_000 * 10**6)
        B.send_to_wallet(w2, 1_000_000)  # human 1,000,000 B

        # quote and execute the same human swap
        quote_out_raw = pool.quote_swap(B, Decimal("250.5"))
        out_exec = pool.swap(w2, token_in=B, amount_in_human=Decimal("250.5"), min_amount_out_human=0)
        self.assertEqual(out_exec, quote_out_raw)

    def test_swap_errors(self):
        A, B, w1, w2, pool = self.make_basic_pool(decimals=0)

        # zero amount raises
        with self.assertRaises(ValueError):
            pool.swap_raw(w2, token_in=B, amount_in_raw=0)

        # empty pool returns 0 (no-op)
        B.mint(100); B.send_raw(w2, 100)
        out = pool.swap_raw(w2, token_in=B, amount_in_raw=10, min_amount_out_raw=0)
        self.assertEqual(out, 0)

        # now properly bootstrap so pool is live
        A, B, w1, w2, pool, _ = self.fund_and_bootstrap(60_000, 10_000, decimals=0)

        # tiny amount eaten by fees -> returns 0, not a balance error
        out_tiny = pool.swap_raw(w2, token_in=B, amount_in_raw=1, min_amount_out_raw=0)
        self.assertEqual(out_tiny, 0)

        # insufficient wallet balance should raise (use amount that survives fees)
        with self.assertRaises(ValueError):
            pool.swap_raw(w2, token_in=B, amount_in_raw=10)  # w2 has 0 B


# ============================ ADD LIQUIDITY (LIVE) =============================

class TestAddLiquidityLive(PoolTestCase):
    def test_dual_add_no_zap_consumes_matched_only(self):
        A, B, w1, w2, pool, minted0 = self.fund_and_bootstrap(6_000, 1_000, decimals=0)
        # fund w2 off-ratio to ensure leftovers
        A.mint(1_000); B.mint(1_000)
        A.send_raw(w2, 900)
        B.send_raw(w2, 300)

        # ratio r1/r0 = 1000/6000 = 1/6 => for 900 A, need 150 B
        used0, used1, minted = pool.add_liquidity_raw(w2, 900, 300, zap_excess=False)
        self.assertEqual((used0, used1), (900, 150))
        self.assertGreater(minted, 0)
        # leftovers remain in wallet
        self.assertEqual(w2.balance_of(A), 0)       # 900 used
        self.assertEqual(w2.balance_of(B), 300-150) # 150 left
        # no swap during matched deposit -> fees unchanged
        f0, f1 = pool.fee_stats()
        self.assertEqual((f0, f1), (0, 0))

    def test_dual_add_with_zap_increases_minted_and_collects_fees(self):
        A, B, w1, w2, pool, minted0 = self.fund_and_bootstrap(6_000, 1_000, decimals=0)
        # give w2 off-ratio funds with leftovers on both sides
        A.mint(2_000); B.mint(1_000)
        A.send_raw(w2, 1_800)
        B.send_raw(w2, 800)

        # First, no zap to see baseline
        used0_nz, used1_nz, minted_nz = pool.add_liquidity_raw(w2, 1_800, 800, zap_excess=False)
        self.assertGreater(minted_nz, 0)
        # capture state for comparison
        f0_nz, f1_nz = pool.fee_stats()
        # fund more for zap test (fresh wallet funds)
        A.mint(2_000); B.mint(2_000)
        A.send_raw(w2, 1_800)
        B.send_raw(w2, 800)

        # Now with zap True
        used0_z, used1_z, minted_z = pool.add_liquidity_raw(w2, 1_800, 800, zap_excess=True)
        self.assertGreater(minted_z, minted_nz)  # more capital utilized
        f0_z, f1_z = pool.fee_stats()
        # Expect some fee collected on at least one side due to zap swaps
        self.assertTrue((f0_z > f0_nz) or (f1_z > f1_nz))

    def test_single_sided_add_zap_collects_fees(self):
        A, B, w1, w2, pool, minted0 = self.fund_and_bootstrap(6_000, 1_000, decimals=0)
        # w2 gets only A
        A.mint(2_000); A.send_raw(w2, 1_000)
        f0_before, f1_before = pool.fee_stats()
        used0, used1, minted = pool.add_liquidity_raw(w2, amount0_raw=1_000, amount1_raw=0, zap_excess=True)
        self.assertGreater(minted, 0)
        self.assertLessEqual(used0, 1_000)
        self.assertGreater(used1, 0)
        # Fees should have increased on A-input (token0) side because zap performs a swap in A
        f0_after, f1_after = pool.fee_stats()
        self.assertGreater(f0_after, f0_before)

    def test_add_liquidity_errors(self):
        A, B, w1, w2, pool = self.make_basic_pool(decimals=0)
        with self.assertRaises(ValueError):
            pool.add_liquidity_raw(w1, 0, 0)
        with self.assertRaises(ValueError):
            pool.add_liquidity(w1)  # no args at all

        # fund and then try amounts exceeding wallet
        A.mint(100); B.mint(100)
        A.send_raw(w1, 50); B.send_raw(w1, 50)
        with self.assertRaises(ValueError):
            pool.add_liquidity_raw(w1, 60, 50)
        with self.assertRaises(ValueError):
            pool.add_liquidity_raw(w1, 50, 60)


# ============================== REMOVE LIQUIDITY ===============================

class TestRemoveLiquidity(PoolTestCase):
    def test_remove_errors_and_small_shares_math(self):
        A, B, w1, w2, pool, minted = self.fund_and_bootstrap(60_000, 10_000, decimals=0)

        # errors
        with self.assertRaises(ValueError):
            pool.remove_liquidity(w1, 0)
        with self.assertRaises(ValueError):
            pool.remove_liquidity(w2, 1)  # w2 has no LP

        # removing 1 share may yield tiny non-zero on one side
        ts_before = pool.total_shares
        r0_before, r1_before = pool.reserve0, pool.reserve1
        out0, out1 = pool.remove_liquidity(w1, 1)

        exp0 = (1 * r0_before) // ts_before
        exp1 = (1 * r1_before) // ts_before
        self.assertEqual((out0, out1), (exp0, exp1))
        self.assertEqual(pool.reserve0, r0_before - exp0)
        self.assertEqual(pool.reserve1, r1_before - exp1)

    def test_remove_half_exact(self):
        A, B, w1, w2, pool, minted = self.fund_and_bootstrap(60_000, 10_000, decimals=0)
        half = pool.lp_of(w1) // 2
        ts_before = pool.total_shares
        r0_before, r1_before = pool.reserve0, pool.reserve1
        out0, out1 = pool.remove_liquidity(w1, half)

        # expected proportional amounts use total_shares BEFORE burn
        exp0 = (half * r0_before) // ts_before
        exp1 = (half * r1_before) // ts_before
        self.assertEqual((out0, out1), (exp0, exp1))
        self.assertEqual(pool.reserve0, r0_before - exp0)
        self.assertEqual(pool.reserve1, r1_before - exp1)
        self.assertEqual(w1.balance_of(A), exp0)  # w1 had 0 after bootstrap
        self.assertEqual(w1.balance_of(B), exp1)


# ================================ PRINT HELPERS ================================

class TestPrintHelpers(PoolTestCase):
    def test_print_pool_compact_and_full(self):
        A, B, w1, w2, pool, minted = self.fund_and_bootstrap(60_000, 10_000, decimals=6)

        buf = io.StringIO()
        with redirect_stdout(buf):
            print_pool(pool, full=False)
        out = buf.getvalue()
        self.assertIn("Pool [A/B]", out)
        self.assertIn("Reserves:", out)
        self.assertIn("Frozen (locked):", out)
        self.assertIn("Fees collected:", out)

        buf = io.StringIO()
        with redirect_stdout(buf):
            print_pool(pool, full=True)
        out_full = buf.getvalue()
        self.assertIn("LP holders:", out_full)
        self.assertIn("w1", out_full)
        self.assertIn("shares", out_full)


# ================================ INVARIANTS ===================================

class TestInvariants(PoolTestCase):
    def test_swap_keeps_k_non_decreasing(self):
        A, B, w1, w2, pool, _ = self.fund_and_bootstrap(60_000, 10_000, decimals=0)
        # fund w2 with B
        B.mint(5_000); B.send_raw(w2, 5_000)

        def k():
            return pool.reserve0 * pool.reserve1

        k0 = k()
        out1 = pool.swap_raw(w2, token_in=B, amount_in_raw=100, min_amount_out_raw=0)
        self.assertGreater(out1, 0)
        k1 = k()
        self.assertGreaterEqual(k1, k0)  # with fees, usually strictly greater

        out2 = pool.swap_raw(w2, token_in=B, amount_in_raw=1_000, min_amount_out_raw=0)
        self.assertGreater(out2, 0)
        k2 = k()
        self.assertGreaterEqual(k2, k1)


# =============================== SLIPPAGE GUARD ================================

class TestSwapSlippage(PoolTestCase):
    def test_min_amount_out_blocks_poor_execution(self):
        A, B, w1, w2, pool, _ = self.fund_and_bootstrap(60_000, 10_000, decimals=0)
        B.mint(1_000); B.send_raw(w2, 1_000)

        quote = pool.quote_swap_raw(B, 500)
        # demand 1 more than quote -> should no-op (0) and keep balances
        balA = w2.balance_of(A); balB = w2.balance_of(B)
        out = pool.swap_raw(w2, token_in=B, amount_in_raw=500, min_amount_out_raw=quote + 1)
        self.assertEqual(out, 0)
        self.assertEqual((w2.balance_of(A), w2.balance_of(B)), (balA, balB))

        # allow exactly quote -> should pass
        out_ok = pool.swap_raw(w2, token_in=B, amount_in_raw=500, min_amount_out_raw=quote)
        self.assertEqual(out_ok, quote)


# ============================= PRICE BEHAVIOR ==================================

class TestPriceBehavior(PoolTestCase):
    def test_matched_deposit_preserves_price(self):
        A, B, w1, w2, pool, _ = self.fund_and_bootstrap(60_000, 10_000, decimals=0)
        # r = r0/r1
        r0_before, r1_before = pool.reserve0, pool.reserve1

        # matched deposit: for 6_000 A, need 1_000 B exactly
        A.mint(6_000); B.mint(1_000)
        A.send_raw(w2, 6_000); B.send_raw(w2, 1_000)
        used0, used1, _ = pool.add_liquidity_raw(w2, 6_000, 1_000, zap_excess=False)
        self.assertEqual((used0, used1), (6_000, 1_000))
        r0_after, r1_after = pool.reserve0, pool.reserve1

        # same ratio if proportional: r0_before/r1_before == r0_after/r1_after
        self.assertEqual(r0_before * r1_after, r1_before * r0_after)

# ============================ FULL WITHDRAWAL ==================================

class TestFullWithdrawal(PoolTestCase):
    def test_single_lp_full_withdrawal_leaves_locked_fraction(self):
        A, B, w1, w2, pool, _ = self.fund_and_bootstrap(60_000, 10_000, decimals=0)
        shares = pool.lp_of(w1)
        ts_before = pool.total_shares
        r0_before, r1_before = pool.reserve0, pool.reserve1
        L = pool.MINIMUM_LIQUIDITY

        out0, out1 = pool.remove_liquidity(w1, shares)

        # Remaining reserves equal CEIL(r * L / ts) because returned amounts are FLOORED.
        rem0 = (r0_before * L + ts_before - 1) // ts_before
        rem1 = (r1_before * L + ts_before - 1) // ts_before

        self.assertEqual((pool.reserve0, pool.reserve1), (rem0, rem1))
        # Wallet received the complement
        self.assertEqual(w1.balance_of(A), r0_before - rem0)
        self.assertEqual(w1.balance_of(B), r1_before - rem1)


# ================================ QUOTE PURITY =================================

class TestQuotesArePure(PoolTestCase):
    def test_quote_does_not_change_state(self):
        A, B, w1, w2, pool, _ = self.fund_and_bootstrap(60_000, 10_000, decimals=0)
        r0, r1, ts = pool.reserve0, pool.reserve1, pool.total_shares
        _ = pool.quote_swap_raw(B, 777)
        self.assertEqual((pool.reserve0, pool.reserve1, pool.total_shares), (r0, r1, ts))


if __name__ == "__main__":
    unittest.main(verbosity=2)
