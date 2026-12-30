import unittest
from unittest.mock import patch
from replay import Replay

class ReplayTests(unittest.TestCase):
    @patch('replay._load', return_value=(list(range(30)), [dict(symbol=str(i), close=[100+i+j for j in range(30)]) for i in range(20)]))
    def test_blind_replay(self, _mock):
        replay = Replay(count=10, days=10, lookback=3, seed='synthetic')
        start = replay.snapshot()
        self.assertTrue(all(stock['price'] == 100 for stock in start['stocks']))
        with self.assertRaises(RuntimeError):
            replay.reveal()
        final = replay.advance(10)
        self.assertTrue(final['finished'])
        self.assertEqual(len(replay.reveal()['stocks']), 10)
        self.assertEqual(final['stocks'][0]['history'][:4], start['stocks'][0]['history'])

if __name__ == '__main__':
    unittest.main()
