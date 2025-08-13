import io
import unittest
from decimal import Decimal
from contextlib import redirect_stdout

from valtok.token import Token, print_token
from valtok.wallet import Wallet


class TestTokenInitAndBasics(unittest.TestCase):
    def test_init_valid_defaults(self):
        # supply is HUMAN by default
        t = Token("Test", 10_000, decimals=6)
        self.assertEqual(t.name, "Test")
        self.assertEqual(t.decimals, 6)
        self.assertEqual(t.supply, 10_000 * 10**6)  # raw
        self.assertEqual(t.vault, 10_000 * 10**6)   # raw

    def test_init_zero_supply_ok(self):
        t = Token("Zero", 0, decimals=6)
        self.assertEqual(t.supply, 0)
        self.assertEqual(t.vault, 0)
        self.assertEqual(t.format(0), "0.000000")

    def test_init_invalid_decimals_low(self):
        with self.assertRaises(ValueError):
            Token("Bad", 0, decimals=-1)

    def test_init_invalid_decimals_high(self):
        with self.assertRaises(ValueError):
            Token("Bad", 0, decimals=19)

    def test_init_supply_is_raw_flag(self):
        # When supply_is_human=False, supply is taken as RAW int
        t = Token("Raw", 123_456, decimals=6, supply_is_human=False)
        self.assertEqual(t.supply, 123_456)
        self.assertEqual(t.vault, 123_456)

        # Non-int disallowed when supply_is_human=False
        with self.assertRaises(TypeError):
            Token("RawBad", "1000", decimals=6, supply_is_human=False)
        with self.assertRaises(TypeError):
            Token("RawBad", 1.0, decimals=6, supply_is_human=False)

    def test_pretty_contains_expected_info(self):
        t = Token("Pretty", 10, decimals=6)  # HUMAN 10
        s = t.pretty()
        self.assertIn("Token: Pretty", s)
        self.assertIn("Decimals: 6", s)
        self.assertIn("Supply: 10.000000 (raw 10000000)", s)
        self.assertIn("Vault:  10.000000 (raw 10000000)", s)

    def test_print_token_writes_to_stdout(self):
        t = Token("Echo", 1, decimals=6)
        buf = io.StringIO()
        with redirect_stdout(buf):
            print_token(t)
        out = buf.getvalue()
        self.assertIn("Token: Echo", out)
        self.assertIn("1.000000", out)


class TestTokenFormatting(unittest.TestCase):
    def test_format_no_decimals(self):
        t = Token("Z", 0, decimals=0)
        self.assertEqual(t.format(0), "0")
        self.assertEqual(t.format(123), "123")

    def test_format_with_decimals_basic(self):
        t = Token("U", 0, decimals=6)
        self.assertEqual(t.format(10_000_000), "10.000000")
        self.assertEqual(t.format(42), "0.000042")
        self.assertEqual(t.format(1_234_567_890), "1234.567890")

    def test_format_with_many_decimals(self):
        t = Token("Big", 0, decimals=18)
        self.assertEqual(t.format(1), "0.000000000000000001")
        self.assertEqual(t.format(10**18), "1.000000000000000000")

    def test_format_rejects_negative(self):
        t = Token("N", 0, decimals=6)
        with self.assertRaises(ValueError):
            t.format(-1)


class TestToRawConversion(unittest.TestCase):
    def test_to_raw_int(self):
        t = Token("R", 0, decimals=6)
        self.assertEqual(t.to_raw(0), 0)
        self.assertEqual(t.to_raw(10), 10 * 10**6)

    def test_to_raw_str_and_decimal(self):
        t = Token("R", 0, decimals=6)
        self.assertEqual(t.to_raw("1.23"), 1_230_000)
        self.assertEqual(t.to_raw(Decimal("0.000001")), 1)

    def test_to_raw_float(self):
        t = Token("R", 0, decimals=6)
        self.assertEqual(t.to_raw(0.5), 500_000)
        self.assertEqual(t.to_raw(0.123456), 123_456)

    def test_to_raw_too_many_fractional_digits(self):
        t = Token("R", 0, decimals=6)
        with self.assertRaises(ValueError):
            t.to_raw("0.1234567")  # 7 fractional digits -> error

    def test_to_raw_rejects_negative(self):
        t = Token("R", 0, decimals=6)
        with self.assertRaises(ValueError):
            t.to_raw(-1)


class TestTokenSupplyOps(unittest.TestCase):
    def test_mint_increases_supply_and_vault_raw(self):
        t = Token("M", 0, decimals=6)
        t.mint(500_000)  # raw
        self.assertEqual(t.supply, 500_000)
        self.assertEqual(t.vault, 500_000)

    def test_mint_rejects_non_positive(self):
        t = Token("M", 0)
        for bad in (0, -1):
            with self.assertRaises(ValueError):
                t.mint(bad)

    def test_burn_reduces_supply_and_vault_raw(self):
        t = Token("B", 0, decimals=6)
        t.mint(200_000)  # raw
        t.burn(50_000)   # raw
        self.assertEqual(t.supply, 150_000)
        self.assertEqual(t.vault, 150_000)

    def test_burn_rejects_non_positive(self):
        t = Token("B", 0)
        with self.assertRaises(ValueError):
            t.burn(0)
        with self.assertRaises(ValueError):
            t.burn(-5)

    def test_burn_more_than_vault_rejected(self):
        t = Token("B", 1, decimals=0)  # raw 1
        with self.assertRaises(ValueError):
            t.burn(2)


class TestTokenTransfers(unittest.TestCase):
    def test_send_to_wallet_transfers_human(self):
        t = Token("T", 1_000, decimals=2)  # HUMAN 1,000 -> raw 100_000
        w = Wallet("w")
        t.send_to_wallet(w, 250)           # HUMAN 250 -> raw 25_000
        self.assertEqual(t.vault, 100_000 - 25_000)
        self.assertEqual(w.balance_of(t), 25_000)

    def test_send_raw_moves_raw_units(self):
        t = Token("R", 1_000, decimals=0)  # HUMAN 1_000 -> raw 1_000
        w = Wallet("w")
        t.send_raw(w, 123)
        self.assertEqual(t.vault, 1_000 - 123)
        self.assertEqual(w.balance_of(t), 123)

    def test_send_to_wallet_rejects_non_positive(self):
        t = Token("T", 100, decimals=0)
        w = Wallet("w")
        with self.assertRaises(ValueError):
            t.send_to_wallet(w, 0)
        with self.assertRaises(ValueError):
            t.send_to_wallet(w, -1)

    def test_send_to_wallet_rejects_exceeding_vault(self):
        t = Token("T", 1, decimals=6)  # HUMAN 1 -> raw 1_000_000
        w = Wallet("w")
        with self.assertRaises(ValueError):
            t.send_to_wallet(w, 2)     # HUMAN 2 -> raw 2_000_000 (exceeds)

    def test_send_raw_rejects_non_positive_or_excess(self):
        t = Token("T", 10, decimals=0)  # raw 10
        w = Wallet("w")
        with self.assertRaises(ValueError):
            t.send_raw(w, 0)
        with self.assertRaises(ValueError):
            t.send_raw(w, -5)
        with self.assertRaises(ValueError):
            t.send_raw(w, 11)


if __name__ == "__main__":
    unittest.main(verbosity=2)
