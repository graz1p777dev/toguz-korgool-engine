"""Offline mocked-transport tests. Running this module never uses credentials/network."""
from __future__ import annotations
import dataclasses
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'training'))
import deepseek_matches as ds


def response(value):
    return {'choices': [{'message': {'content': json.dumps(value)}}],
            'usage': {'prompt_tokens': 120, 'completion_tokens': 8, 'total_tokens': 128,
                      'prompt_cache_hit_tokens': 100, 'prompt_cache_miss_tokens': 20}}


class FakeTransport:
    def __init__(self, invalid=False, error=None):
        self.calls = []
        self.invalid = invalid
        self.error = error

    def __call__(self, payload):
        self.calls.append(payload)
        if self.error:
            raise self.error
        question = json.loads(payload['messages'][1]['content'])
        if 'legal_moves' in question:
            return response({'move': 99 if self.invalid else question['legal_moves'][0], 'eval': -.25})
        return response({'winner': 'draw', 'reason': 'Short model opinion; oracle remains authoritative.'})


class FakeEngine:
    def __init__(self, *args):
        pass
    def request(self, payload):
        return {'global_move': ds.ref.legal(ds.state_from(payload['state']))[0]}
    def close(self):
        pass


class OneMoveOracle:
    """Force precise completed outcomes for persistence/streak tests, not rule tests."""
    def __init__(self, global_outcomes):
        self.outcomes = iter(global_outcomes)
    def initial(self):
        return ds.ref.initial()
    def terminal(self, state):
        return state.scores[0] - 90 if state.scores[0] >= 89 else None
    def legal(self, state):
        return ds.ref.legal(state)
    def move(self, state, move):
        return ds.ref.State(state.pits, (90 + next(self.outcomes), 0), state.tuzes, 1 - state.side)
    def validate(self, state):
        pass


class DeepSeekTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'deepseek'
    def tearDown(self):
        self.tmp.cleanup()
    def job(self, cycle=1, **options):
        value = {'cycle': cycle, 'engine': '/fake/engine', 'model': '/fake/model.json', **options}
        folder = self.root / 'queue' / f'cycle-{cycle:06d}'
        ds.atomic_json(folder / 'job.json', value)
        return value
    def worker(self, transport=None, oracle=None):
        return ds.Worker(self.root, transport or FakeTransport(), FakeEngine, oracle or ds.ref)

    def test_five_terminal_losses_across_batches_stop_immediately(self):
        # DeepSeek sides 0,1,0,1,0 => opposite player wins each terminal game.
        self.job(1)
        transport = FakeTransport()
        worker = self.worker(transport, OneMoveOracle([-1, 1, -1, 1, -1, 1]))
        worker.process_queue()
        self.assertEqual(worker.status['consecutive_losses'], 3)
        self.assertFalse(worker.status.get('disabled'))
        self.job(2)
        worker.process_queue()
        self.assertTrue(worker.status['disabled'])
        self.assertEqual(worker.status['disabled_reason'], 'five_consecutive_terminal_losses')
        self.assertEqual(worker.status['terminal_games'], 5)
        self.assertEqual(len(transport.calls), 7)  # Four reviews, three DeepSeek moves; none after loss5.
        self.assertFalse((self.root / 'games/game-000006.json').exists())
        last = ds.read_json(self.root / 'games/game-000005.json')
        self.assertEqual(last['review_status'], 'skipped_cloud_disabled')
        calls = len(transport.calls)
        self.worker(transport).process_queue()
        self.assertEqual(len(transport.calls), calls)

    def test_draw_and_win_reset_streak(self):
        self.job(1)
        worker = self.worker(oracle=OneMoveOracle([-1, 1, 0, 1, 1, -1]))
        worker.process_queue()
        self.assertEqual(worker.status['consecutive_losses'], 0)
        self.job(2)
        worker.process_queue()
        self.assertFalse(worker.status.get('disabled'))
        # game4 DS1 loses, game5 DS0 wins, game6 DS1 wins.
        self.assertEqual(worker.status['consecutive_losses'], 0)

    def test_completed_batches_are_idempotent_and_report_authoritative_result(self):
        self.job()
        transport = FakeTransport()
        worker = self.worker(transport, OneMoveOracle([1, -1, 0]))
        worker.process_queue()
        calls = len(transport.calls)
        report = ds.read_json(self.root / 'queue/cycle-000001/report.json')
        self.assertEqual(len(report['games']), 3)
        self.assertEqual(report['games'][0]['result']['winner'], 'player0')
        self.assertEqual(report['games'][0]['review']['winner'], 'draw')
        self.worker(transport).process_queue()
        self.assertEqual(len(transport.calls), calls)
        self.assertEqual(worker.status['usage']['total_tokens'], calls * 128)
        summary = (self.root / 'SUMMARY_RU.md').read_text(encoding='utf8')
        self.assertIn('с точки зрения DeepSeek', summary)
        self.assertIn('| 1 | 1 | 0 |', summary)

    def test_resume_received_move_without_replaying_paid_request(self):
        transport = FakeTransport()
        worker = self.worker(transport, OneMoveOracle([1]))
        job = self.job()
        game = {'id': 1, 'cycle': 1, 'deepseek_side': 0, 'model': ds.MODEL,
                'status': 'playing', 'state': dataclasses.asdict(ds.ref.initial()),
                'moves': [], 'usage': {'requests': 1, 'total_tokens': 128}, 'correction': False,
                'review_complete': False, 'last_call': {'kind': 'move', 'ply': 0,
                'status': 'received', 'answer': {'move': 0, 'eval': .1}}}
        ds.atomic_json(self.root / 'games/game-000001.json', game)
        result = worker.play(job, 1)
        self.assertEqual(result['status'], 'terminal')
        self.assertEqual(len(result['moves']), 1)
        self.assertEqual(len(transport.calls), 1)  # Only the final review.
        self.assertEqual(transport.calls[0]['max_tokens'], 160)

    def test_unknown_inflight_request_aborts_without_rebilling_or_loss(self):
        worker = self.worker()
        job = self.job()
        game = {'id': 1, 'cycle': 1, 'deepseek_side': 0, 'status': 'playing',
            'state': dataclasses.asdict(ds.ref.initial()), 'moves': [], 'usage': {'requests': 1},
            'correction': False, 'review_complete': False,
            'last_call': {'kind': 'move', 'ply': 0, 'status': 'pending'}}
        ds.atomic_json(self.root / 'games/game-000001.json', game)
        result = worker.play(job, 1)
        self.assertEqual(result['error'], 'interrupted_request_uncertain')
        self.assertEqual(result['status'], 'aborted')
        self.assertEqual(len(worker.transport.calls), 0)
        self.assertEqual(worker.status['consecutive_losses'], 0)

    def test_illegal_moves_get_exactly_one_correction_and_never_forfeit(self):
        worker = self.worker(FakeTransport(invalid=True))
        game = worker.play(self.job(), 1)
        self.assertEqual(game['status'], 'aborted')
        self.assertEqual(game['error'], 'invalid_move_twice')
        self.assertIsNone(game['result'])
        self.assertEqual(len(worker.transport.calls), 2)
        self.assertEqual(worker.status['consecutive_losses'], 0)
        self.assertIn('correction', json.loads(worker.transport.calls[1]['messages'][1]['content']))

    def test_truncation_and_errors_are_not_terminal_losses(self):
        worker = self.worker()
        result = worker.play(self.job(max_plies=0), 1)
        self.assertEqual(result['status'], 'truncated')
        self.assertEqual(len(worker.transport.calls), 0)
        worker.transport = FakeTransport(error=ds.CloudError('network_uncertain'))
        result = worker.play(self.job(2), 3)
        self.assertEqual(result['status'], 'aborted')
        self.assertEqual(worker.status['terminal_games'], 0)
        self.assertFalse(worker.status.get('disabled'))
        worker.transport = FakeTransport(error=ds.CloudError('cloud_access_402', disable=True))
        result = worker.play(self.job(3), 5)
        self.assertEqual(result['status'], 'aborted')
        self.assertTrue(worker.status['disabled'])
        self.assertEqual(worker.status['consecutive_losses'], 0)

    def test_payload_is_bounded_numeric_text_and_rules_match_oracle(self):
        # Execute independent oracle fixtures including tuzes, capture and repetition.
        self.assertEqual(len(ds.ref.unit_fixtures()), 12)
        self.assertTrue(ds.ref.cycle_example()['state_and_turn_repeat'])
        state = ds.ref.initial()
        game = {'deepseek_side': 0, 'moves': [{'move': 1}] * 10000}
        payload = ds.payload_for(game, state, 'move')
        self.assertLess(len(json.dumps(payload)), 2400)
        self.assertEqual(len(payload['messages']), 2)
        self.assertTrue(all(isinstance(m['content'], str) for m in payload['messages']))
        self.assertEqual(payload['model'], 'deepseek-flash')
        self.assertEqual(payload['max_tokens'], 64)
        self.assertEqual(payload['thinking'], {'type': 'disabled'})
        self.assertEqual(payload['response_format'], {'type': 'json_object'})
        self.assertNotIn('tools', payload)
        self.assertEqual(json.loads(payload['messages'][1]['content'])['legal_moves'], list(range(9)))
        for text in ('0..17', 'modulo 18', 'leave one', 'with 1', 'even', 'count is 3',
                     'index is not 8', 'same local index', 'immediately scores', '>=82',
                     '81-81', 'sweep', 'NOT a draw'):
            self.assertIn(text, ds.RULES)

    def test_bad_response_is_sanitized_and_token_usage_preserved(self):
        bad = response({'move': True, 'eval': float('nan'), 'secret': 'never persisted'})
        value, usage = ds.parse_response(bad, 'move')
        self.assertEqual(value, {'move': None, 'eval': None})
        self.assertEqual(usage['total_tokens'], 128)
        self.assertNotIn('secret', value)
        escaped = ds.markdown_text('[click](https://evil.invalid)\n| <script> ![image](bad)')
        self.assertNotIn('https://', escaped)
        self.assertNotIn('\n', escaped)
        self.assertNotIn('<script>', escaped)
        self.assertIn('\\|', escaped)

    def test_snapshot_hash_rejects_tampering_before_network_and_job_is_immutable(self):
        model = Path(self.tmp.name) / 'candidate.json'
        engine = Path(self.tmp.name) / 'engine.exe'
        model.write_bytes(b'model')
        engine.write_bytes(b'engine')
        job = self.job(model=str(model), engine=str(engine),
            model_sha256=hashlib.sha256(b'model').hexdigest(),
            engine_sha256=hashlib.sha256(b'engine').hexdigest(), max_plies=0)
        worker = self.worker()
        worker.process_queue()
        path = self.root / 'queue/cycle-000001/job.json'
        self.assertEqual(ds.read_json(path), job)
        self.assertEqual(ds.read_json(path.parent / 'progress.json')['game_ids'], [1, 2, 3])
        job = self.job(2, model=str(model), engine=str(engine),
            model_sha256=hashlib.sha256(b'oldmodel').hexdigest(),
            engine_sha256=hashlib.sha256(b'engine').hexdigest())
        worker.process_queue()
        report = ds.read_json(self.root / 'queue/cycle-000002/report.json')
        self.assertEqual(report['error'], 'candidate_snapshot_verification_failed')
        self.assertEqual(len(worker.transport.calls), 0)

    def test_repetition_is_only_truncated_never_drawn(self):
        class CycleOracle:
            initial = staticmethod(lambda: ds.ref.fixture({8: 1, 17: 1}, (80, 80)))
            terminal = staticmethod(ds.ref.terminal)
            legal = staticmethod(ds.ref.legal)
            move = staticmethod(ds.ref.move)
            validate = staticmethod(ds.ref.validate)
        class CycleEngine(FakeEngine):
            def request(self, payload):
                return {'global_move': max(ds.ref.legal(ds.state_from(payload['state'])))}
        worker = ds.Worker(self.root, FakeTransport(), CycleEngine, CycleOracle)
        game = worker.play(self.job(max_plies=18), 1)
        self.assertEqual(game['status'], 'truncated')
        self.assertEqual(len(game['moves']), 18)
        self.assertEqual(ds.state_from(game['state']), CycleOracle.initial())
        self.assertEqual(worker.status['terminal_games'], 0)

    def test_transport_endpoint_redirect_auth_failure_and_retry_bounds_offline(self):
        class Opener:
            def __init__(self, status):
                self.status = status
                self.calls = []
            def open(self, request, timeout):
                self.calls.append((request.full_url, timeout))
                raise ds.urllib.error.HTTPError(request.full_url, self.status, 'redacted', {}, None)
        transport = ds.Transport('offline-test-only', timeout=999, retries=99)
        self.assertEqual(transport.timeout, 90)
        self.assertEqual(transport.retries, 2)
        self.assertIsNone(ds.NoRedirect().redirect_request(None, None, 307, '', {}, 'https://elsewhere.invalid'))
        for code in (307, 401, 402, 403):
            transport.opener = Opener(code)
            with self.assertRaises(ds.CloudError) as caught:
                transport({'text': 'offline'})
            self.assertEqual(caught.exception.disable, code in (401, 402, 403))
            self.assertEqual(transport.opener.calls, [(ds.ENDPOINT, 90)])
        transport.opener = Opener(429)
        with patch.object(ds.time, 'sleep'):
            with self.assertRaises(ds.CloudError):
                transport({'text': 'offline'})
        self.assertEqual(len(transport.opener.calls), 3)

    def test_stop_and_duplicate_lock(self):
        worker = self.worker()
        self.job()
        (self.root.parent / 'STOP').touch()
        worker.process_queue()
        self.assertEqual(worker.status['games'], 0)
        with ds.worker_lock(self.root):
            with self.assertRaises(RuntimeError):
                with ds.worker_lock(self.root):
                    pass

    def test_atomic_replace_retries_transient_read_locks(self):
        path = Path(self.tmp.name) / 'checkpoint.json'
        ds.atomic_json(path, {'old': True})
        original = ds.os.replace
        attempts = []
        def transient(source, target):
            attempts.append(target)
            if len(attempts) <= 3:
                raise PermissionError('injected reader lock')
            return original(source, target)
        with patch.object(ds.os, 'replace', side_effect=transient), patch.object(ds.time, 'sleep') as sleep:
            ds.atomic_json(path, {'new': True})
        self.assertEqual(ds.read_json(path), {'new': True})
        self.assertEqual(len(attempts), 4)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [.05, .1, .2])

    def test_atomic_replace_exhaustion_preserves_previous_and_complete_temp(self):
        path = Path(self.tmp.name) / 'checkpoint.json'
        ds.atomic_json(path, {'old': True})
        with patch.object(ds.os, 'replace', side_effect=PermissionError('injected lock')) as replace:
            with patch.object(ds.time, 'sleep') as sleep:
                with self.assertRaises(PermissionError):
                    ds.atomic_json(path, {'new': True})
        self.assertEqual(replace.call_count, 23)
        self.assertLessEqual(sum(call.args[0] for call in sleep.call_args_list), 10)
        self.assertEqual(ds.read_json(path), {'old': True})
        self.assertEqual(ds.read_json(path.with_name(path.name + '.tmp')), {'new': True})

    def test_read_locked_summary_is_best_effort_and_never_aborts_or_rebills(self):
        worker = self.worker(oracle=OneMoveOracle([1]))
        original = ds.os.replace
        def locked_summary(source, target):
            if Path(target).name == 'SUMMARY_RU.md':
                raise PermissionError('injected summary reader')
            return original(source, target)
        with patch.object(ds.os, 'replace', side_effect=locked_summary), patch.object(ds.time, 'sleep'):
            game = worker.play(self.job(), 1)
        self.assertEqual(game['status'], 'terminal')
        self.assertEqual(game['review_status'], 'received')
        calls = len(worker.transport.calls)
        worker.play(self.job(), 1)
        self.assertEqual(len(worker.transport.calls), calls)

    def test_status_write_exhaustion_stops_and_resumes_cached_move_without_rebilling(self):
        worker = self.worker(oracle=OneMoveOracle([1]))
        job = self.job()
        original = ds.os.replace
        def status_locked_after_response(source, target):
            if Path(target).name == 'status.json' and worker.transport.calls:
                raise PermissionError('injected status reader')
            return original(source, target)
        with patch.object(ds.os, 'replace', side_effect=status_locked_after_response), patch.object(ds.time, 'sleep'):
            with self.assertRaises(PermissionError):
                worker.play(job, 1)
        self.assertEqual(len(worker.transport.calls), 1)
        saved = ds.read_json(self.root / 'games/game-000001.json')
        self.assertEqual(saved['status'], 'playing')
        self.assertEqual(saved['last_call']['status'], 'received')
        restarted = self.worker(worker.transport, OneMoveOracle([1]))
        game = restarted.play(job, 1)
        self.assertEqual(game['status'], 'terminal')
        self.assertEqual(len(worker.transport.calls), 2)  # Cached move, only review added.
        self.assertEqual(game['usage']['requests'], 2)

    def test_cached_received_review_repairs_legacy_local_review_error_without_api(self):
        worker = self.worker()
        answer = {'winner': 'player1', 'reason': 'Победа player1, 85:25.'}
        game = {'id': 1, 'cycle': 1, 'deepseek_side': 0, 'status': 'terminal',
            'state': dataclasses.asdict(ds.ref.fixture({0: 52}, (25, 85))), 'moves': [],
            'usage': {'requests': 15, 'total_tokens': 7276}, 'correction': False,
            'review_complete': True, 'review_status': 'local_review_error', 'deepseek_outcome': -1,
            'result': {'winner': 'player1', 'scores': [25, 85], 'reason': '82_stones'},
            'last_call': {'kind': 'review', 'ply': 0, 'status': 'received', 'answer': answer}}
        ds.atomic_json(self.root / 'games/game-000001.json', game)
        restored = worker.play(self.job(), 1)
        self.assertEqual(restored['review'], answer)
        self.assertEqual(restored['review_status'], 'received')
        self.assertNotIn('last_call', restored)
        self.assertEqual(restored['usage']['requests'], 15)
        self.assertEqual(len(worker.transport.calls), 0)
        worker.play(self.job(), 1)
        self.assertEqual(len(worker.transport.calls), 0)


if __name__ == '__main__':
    unittest.main()
