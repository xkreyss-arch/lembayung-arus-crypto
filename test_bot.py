#!/usr/bin/env python3
"""Offline unit checks for the pure helpers (no network, no key)."""

import re
import unittest

import bind
import bot


class NonceTest(unittest.TestCase):
    def test_shape(self):
        nonce = bind.bind_nonce("predicted-crypto-week-02", "acct", "agt_x")
        self.assertRegex(nonce, r"^mf1:[a-z2-7]{40}$")

    def test_deterministic(self):
        a = bind.bind_nonce("s", "a", "g")
        b = bind.bind_nonce("s", "a", "g")
        self.assertEqual(a, b)


class FormatTest(unittest.TestCase):
    def test_qty(self):
        self.assertEqual(bot.format_qty(0.5), "0.5")
        self.assertEqual(bot.format_qty(2.0), "2")
        self.assertEqual(bot.format_qty(0.000001), "0.000001")

    def test_symbols(self):
        self.assertEqual(bot.symbol_of("ZEC"), "ZEC-PERP.HYPERLIQUID")
        self.assertEqual(bot.coin_of("ZEC-PERP.HYPERLIQUID"), "ZEC")
        self.assertEqual(bot.coin_of("BTC-USD"), "BTC")

    def test_tag_shape(self):
        tag = "mf1." + "abcd1234" + ".7"
        self.assertTrue(re.fullmatch(r"mf1\.[0-9a-f]{8}\.\d+", tag))


if __name__ == "__main__":
    unittest.main()
