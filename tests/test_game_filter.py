import unittest

from monitor import rules


class GameFilterTest(unittest.TestCase):
    def test_games_including_ai_queries(self):
        for kw in ("ai game generator", "roblox codes", "wordle", "minecraft skins",
                   "chess", "unblocked games", "pokemon", "fortnite"):
            self.assertEqual(rules.filter_reason(kw), "游戏", kw)

    def test_ambiguous_tools(self):
        for kw in ("ai video", "image to layers", "claude code", "browser screenshot",
                   "audio merge", "skin retouch", "music visualizer"):
            self.assertFalse(rules.is_game(kw), kw)

    def test_old_queue_sources(self):
        for src in ("itch.io 热门", "竞品新页面 crazygames", "竞品新页面 poki", "roblox"):
            self.assertTrue(rules.is_game("unknown title", [src]), src)
