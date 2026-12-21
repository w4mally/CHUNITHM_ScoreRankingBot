import unittest
from ranking_core import index_user, rank_players, resolve_song


class CoreTests(unittest.TestCase):
    def test_index_filters_unplayed_and_uses_standard(self):
        user = index_user({
            'username': 'test',
            'player': {'name': 'player'},
            'records': {
                'updated_at': '2026-01-01',
                'best': [{'id': 'aaa', 'difficulty': 'MASTER', 'is_played': True, 'score': 1010000}],
                'standard': [
                    {'id': 'aaa', 'difficulty': 'MASTER', 'is_played': True, 'score': 1009000},
                    {'id': 'bbb', 'difficulty': 'EXPERT', 'is_played': False, 'score': 0},
                ],
            },
        })
        self.assertEqual(user['charts'][('aaa', 'MASTER')]['score'], 1009000)
        self.assertNotIn(('bbb', 'EXPERT'), user['charts'])

    def test_tied_ranks(self):
        entries = [{'score': 100, 'discord_id': 2}, {'score': 200, 'discord_id': 1}, {'score': 100, 'discord_id': 3}]
        self.assertEqual([x['rank'] for x in rank_players(entries)], [1, 2, 2])

    def test_resolve_song_ambiguous(self):
        songs = [{'id': 'abcd', 'title': 'ABC', 'reading': 'abc'}, {'id': 'defg', 'title': 'ABCD', 'reading': 'abcd'}]
        self.assertEqual(resolve_song('abcd', songs)[0]['id'], 'abcd')
        self.assertEqual(len(resolve_song('ab', songs)[1]), 2)


if __name__ == '__main__':
    unittest.main()
