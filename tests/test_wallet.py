import io
import unittest
from decimal import Decimal
from contextlib import redirect_stdout

from valtok.token import Token
from valtok.wallet import Wallet, print_wallet


class TestWalletBasics(unittest.TestCase):
    def test_balance_of_defaults_zero(self):
        t = Token("A", 1000, decimals=2)  # HUMAN 1000 -> raw 100_000
        w = Wallet("w0")
        self.assertEqual(w.balance_of(t), 0)

    def test_receive_via_token_send_human(self):
        t = Token("A", 1_000, decimals=2)  # raw supply 100_000
        w = Wallet("w1")
        t.send_to_wallet(w, 250.5)         # HUMAN 250.5 -> raw 25_050
        self.assertEqual(w.balance_of(t), 25_050)
        self.assertEqual(t.vault, 100_000 - 25_050)


class TestWalletReturnToVault(unittest.TestCase):
    def test_return_to_vault_success_human(self):
        t = Token("USDT", 10, decimals=6)  # raw 10_000_000
        w = Wallet("w")
        t.send_to_wallet(w, 1.5)           # raw 1_500_000
        # vault now 8_500_000
        w.return_to_vault(t, "0.50")       # raw 500_000
        self.assertEqual(w.balance_of(t), 1_000_000)
        self.assertEqual(t.vault, 9_000_000)

    def test_return_to_vault_zero_or_negative_human(self):
        t = Token("A", 10, decimals=2)  # raw 1_000
        w = Wallet("w")
        t.send_to_wallet(w, 1)          # raw 100
        with self.assertRaises(ValueError):  # 0 -> raw 0 -> rejected in _raw
            w.return_to_vault(t, 0)
        with self.assertRaises(ValueError):  # negative rejected by to_raw
            w.return_to_vault(t, -1)

    def test_return_to_vault_insufficient_balance_human(self):
        t = Token("A", 10, decimals=0)  # raw 10
        w = Wallet("w")
        t.send_to_wallet(w, 1)          # raw 1
        with self.assertRaises(ValueError):
            w.return_to_vault(t, 2)     # raw 2 > balance 1

    def test_return_to_vault_raw_success(self):
        t = Token("B", 0, decimals=6)
        w = Wallet("w")
        t.mint(200_000)                      # raw 0.2
        t.send_raw(w, 123_456)               # raw
        w.return_to_vault_raw(t, 23_456)     # raw
        self.assertEqual(w.balance_of(t), 100_000)
        self.assertEqual(t.vault, 200_000 - 123_456 + 23_456)


class TestWalletTransfers(unittest.TestCase):
    def test_transfer_success_human(self):
        t = Token("USDC", 0, decimals=6)
        w1 = Wallet("w1"); w2 = Wallet("w2")
        t.mint(3_000_000)             # fund vault
        t.send_raw(w1, 3_000_000)     # w1 gets raw 3.0
        w1.transfer(w2, t, Decimal("1.25"))  # raw 1_250_000
        self.assertEqual(w1.balance_of(t), 1_750_000)
        self.assertEqual(w2.balance_of(t), 1_250_000)
        # vault unchanged by wallet→wallet
        self.assertEqual(t.vault, 0)

    def test_transfer_non_positive_human(self):
        t = Token("T", 0, decimals=6)
        w1 = Wallet("w1"); w2 = Wallet("w2")
        t.mint(1_000_000); t.send_raw(w1, 1_000_000)
        with self.assertRaises(ValueError):  # 0 -> raw 0 -> rejected in _raw
            w1.transfer(w2, t, 0)
        with self.assertRaises(ValueError):  # negative -> rejected by to_raw
            w1.transfer(w2, t, -1)

    def test_transfer_insufficient_balance_human(self):
        t = Token("T", 0, decimals=0)
        w1 = Wallet("w1"); w2 = Wallet("w2")
        t.mint(1); t.send_raw(w1, 1)
        with self.assertRaises(ValueError):
            w1.transfer(w2, t, 2)  # raw 2 > balance 1

    def test_transfer_raw_success_and_errors(self):
        t = Token("R", 0, decimals=0)
        w1 = Wallet("w1"); w2 = Wallet("w2")
        t.mint(100); t.send_raw(w1, 50)
        w1.transfer_raw(w2, t, 20)
        self.assertEqual(w1.balance_of(t), 30)
        self.assertEqual(w2.balance_of(t), 20)
        with self.assertRaises(ValueError):
            w1.transfer_raw(w2, t, 0)
        with self.assertRaises(ValueError):
            w1.transfer_raw(w2, t, -5)
        with self.assertRaises(ValueError):
            w1.transfer_raw(w2, t, 31)  # exceeds

    def test_transfer_multiple_tokens_isolated(self):
        a = Token("A", 0, decimals=2)
        b = Token("B", 0, decimals=6)
        w1 = Wallet("w1"); w2 = Wallet("w2")
        a.mint(10_000); b.mint(50_000_000)  # fund vaults
        a.send_to_wallet(w1, 100)           # raw 10_000
        b.send_to_wallet(w1, 0.05)          # raw 50_000
        w1.transfer(w2, a, 40)              # raw 4_000
        self.assertEqual(w1.balance_of(a), 6_000)
        self.assertEqual(w1.balance_of(b), 50_000)
        self.assertEqual(w2.balance_of(a), 4_000)
        self.assertEqual(w2.balance_of(b), 0)


class TestWalletPrinting(unittest.TestCase):
    def test_pretty_empty(self):
        w = Wallet("w0")
        s = w.pretty()
        self.assertIn("Wallet w0 balances:", s)
        self.assertIn("(empty)", s)

    def test_print_wallet_uses_token_decimals(self):
        t = Token("A", 10_000_000, decimals=6)  # HUMAN 10_000_000 -> raw 10_000_000 * 10^6
        w = Wallet("w1")
        t.send_to_wallet(w, 1.23)               # raw 1_230_000
        buf = io.StringIO()
        with redirect_stdout(buf):
            print_wallet(w)
        out = buf.getvalue()
        self.assertIn("Wallet w1 balances:", out)
        self.assertIn("A: 1.230000 (raw 1230000)", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
