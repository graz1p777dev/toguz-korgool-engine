"""Offline orchestration checks. Never launches a process, trains, or calls an API."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1]/'training'/'continuous_max.py'
SPEC = importlib.util.spec_from_file_location('continuous_max', SCRIPT)
cm = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cm)


class MaxTrainingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.model = self.root/'source.json'; self.model.write_bytes(b'{"model": 1}')
        self.engine = self.root/'toguz.exe'; self.engine.write_bytes(b'offline-engine')
        self.cloud = self.root/'deepseek'

    def test_defaults_and_budget_validation(self):
        args = cm.parser().parse_args([])
        cm.validate_args(args)
        self.assertEqual((args.games, args.depth, args.workers), (5000, 8, 16))
        self.assertEqual((args.device, args.epochs, args.patience, args.batch_size, args.lr, args.threads),
                         ('cuda', 300, 30, 8192, .0002, 8))
        self.assertEqual((args.arena_pairs, args.arena_workers, args.arena_depth,
                          args.arena_nodes, args.arena_ms), (64, 16, 30, 400000, 0))
        for option, value in (('arena_nodes', -1), ('arena_pairs', 0), ('workers', 65),
                              ('threads', 0), ('lr', 0), ('rounds', -1)):
            invalid = cm.parser().parse_args([]); setattr(invalid, option, value)
            with self.subTest(option=option), self.assertRaises(ValueError): cm.validate_args(invalid)
        args.arena_nodes = 0
        with self.assertRaises(ValueError): cm.validate_args(args)
        args.arena_ms = 100; cm.validate_args(args)

    def test_enqueue_idempotent_and_independent_from_original(self):
        path = cm.enqueue_candidate(self.cloud, 2, self.model, self.engine)
        before = path.read_bytes()
        self.assertEqual(cm.enqueue_candidate(self.cloud, 2, self.model, self.engine), path)
        self.assertEqual(path.read_bytes(), before)
        job = json.loads(before)
        self.assertEqual((job['depth'], job['nodes'], job['time_ms'], job['blend'], job['max_plies']),
                         (30, 400000, 0, 1, 500))
        self.model.unlink(); self.engine.unlink()
        self.assertEqual(cm.digest(Path(job['model'])), job['model_sha256'])
        self.assertEqual(cm.digest(Path(job['engine'])), job['engine_sha256'])

    def test_partial_bundle_recovers_but_wrong_hash_fails(self):
        bundle = self.cloud/'queue'/'cycle-000002'; bundle.mkdir(parents=True)
        (bundle/'candidate.json').write_bytes(self.model.read_bytes())
        cm.enqueue_candidate(self.cloud, 2, self.model, self.engine)
        self.assertTrue((bundle/'job.json').exists())
        (bundle/'toguz.exe').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            cm.enqueue_candidate(self.cloud, 2, self.model, self.engine)

    def test_incomplete_committed_bundle_fails_without_repairing(self):
        path = cm.enqueue_candidate(self.cloud, 2, self.model, self.engine)
        (path.parent/'candidate.json').unlink()
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            cm.enqueue_candidate(self.cloud, 2, self.model, self.engine)
        self.assertFalse((path.parent/'candidate.json').exists())

    def test_changed_source_cannot_replace_committed_cycle(self):
        path = cm.enqueue_candidate(self.cloud, 2, self.model, self.engine)
        before = path.read_bytes(); self.model.write_bytes(b'new candidate')
        with self.assertRaisesRegex(ValueError, 'conflicts'):
            cm.enqueue_candidate(self.cloud, 2, self.model, self.engine)
        self.assertEqual(path.read_bytes(), before)

    def test_disabled_status_does_not_enqueue_or_start(self):
        self.cloud.mkdir(); cm.atomic_json(self.cloud/'status.json', {'disabled': True})
        self.assertIsNone(cm.enqueue_candidate(self.cloud, 2, self.model, self.engine))
        self.assertFalse((self.cloud/'queue').exists())
        with patch.object(cm.subprocess, 'Popen') as launch:
            with cm.CloudWorker(self.cloud, self.root/'key.dpapi') as cloud: cloud.start()
            launch.assert_not_called()

    def test_resume_completed_checks_enqueues_before_arena(self):
        run = self.root/'run'; cd = run/'cycle-000001'; cd.mkdir(parents=True)
        candidate = cd/'candidate.json'; candidate.write_bytes(self.model.read_bytes())
        candidate.with_suffix('.pt').write_bytes(b'candidate-checkpoint')
        self.model.with_suffix('.pt').write_bytes(b'initial-checkpoint')
        key = self.root/'key.dpapi'; key.write_bytes(b'offline-placeholder')
        args = cm.parser().parse_args(['--run-dir', str(run), '--engine', str(self.engine),
            '--initial-model', str(self.model), '--deepseek-key-file', str(key), '--rounds', '1'])
        state = {'config': {'offline': True}, 'completed': 0, 'incumbent': str(self.model),
                 'incumbent_sha256': cm.digest(self.model),
                 'incumbent_checkpoint_sha256': cm.digest(self.model.with_suffix('.pt')),
                 'active': {'cycle': 1, 'stage': 3, 'incumbent': str(self.model), 'started_utc': 'offline'}}
        cm.atomic_json(run/'state.json', state)
        commands = []
        def fake_command(cmd, log):
            commands.append([str(x) for x in cmd])
            self.assertEqual(Path(cmd[1]).name, 'neural_arena.py')
            self.assertTrue((run/'deepseek'/'queue'/'cycle-000001'/'job.json').exists())
            cm.atomic_json(cd/'arena.json', {'summary': {'paired_bootstrap_95_score_interval': [.4, .6],
                           'complete_pairs': 64, 'truncated': 0}})
        with patch.object(cm, 'build_config', return_value={'offline': True}), \
             patch.object(cm, 'CloudWorker'), patch.object(cm, 'run_command', side_effect=fake_command):
            cm.execute(args)
        self.assertEqual(len(commands), 1)
        saved = json.loads((run/'state.json').read_text())
        self.assertEqual(saved['completed'], 1)
        decision = json.loads((cd/'decision.json').read_text())
        self.assertFalse(decision['test_budget'])
        self.assertFalse(decision['promote'])

    def test_stop_file_is_preserved_and_no_phase_starts(self):
        run = self.root/'run'; run.mkdir(); (run/'STOP').write_text('')
        self.model.with_suffix('.pt').write_bytes(b'checkpoint')
        args = cm.parser().parse_args(['--run-dir', str(run), '--engine', str(self.engine),
                                      '--initial-model', str(self.model)])
        with patch.object(cm, 'build_config', return_value={}), patch.object(cm, 'run_command') as command:
            cm.execute(args)
            command.assert_not_called()
        self.assertTrue((run/'STOP').exists())

    def test_windows_awake_restores_request_without_display_flag(self):
        import ctypes
        with patch.object(cm.os, 'name', 'nt'), patch.object(ctypes, 'WinDLL', create=True) as dll:
            kernel = dll.return_value
            kernel.SetThreadExecutionState.return_value = 1
            with self.assertRaisesRegex(RuntimeError, 'offline exit'):
                with cm.WindowsAwake():
                    raise RuntimeError('offline exit')
            self.assertEqual([call.args[0] for call in kernel.SetThreadExecutionState.call_args_list],
                             [0x80000001, 0x80000000])
            self.assertTrue(all(not (call.args[0] & 2)
                                for call in kernel.SetThreadExecutionState.call_args_list))

    def test_atomic_replace_retries_transient_reader_locks(self):
        target = self.root/'committed.json'
        actual_replace = cm.os.replace
        failures = [PermissionError('reader holds target'), PermissionError('still held'),
                    PermissionError('last transient lock')]
        def flaky_replace(source, destination):
            if failures: raise failures.pop(0)
            return actual_replace(source, destination)
        with patch.object(cm.os, 'replace', side_effect=flaky_replace) as replace, \
             patch.object(cm.time, 'sleep') as sleep:
            cm.atomic_json(target, {'complete': True})
        self.assertEqual(json.loads(target.read_text()), {'complete': True})
        self.assertEqual(replace.call_count, 4)
        self.assertEqual(sleep.call_count, 3)

    def test_atomic_replace_exhaustion_preserves_old_commit_and_temp(self):
        target = self.root/'committed.json'; target.write_text('{"old": true}')
        with patch.object(cm.os, 'replace', side_effect=PermissionError('permanent lock')) as replace, \
             patch.object(cm.time, 'sleep') as sleep:
            with self.assertRaises(PermissionError): cm.atomic_json(target, {'new': True})
        self.assertEqual(replace.call_count, 24)
        self.assertEqual(sleep.call_count, 23)
        self.assertLess(sum(call.args[0] for call in sleep.call_args_list), 12)
        self.assertEqual(json.loads(target.read_text()), {'old': True})
        self.assertEqual(json.loads(target.with_name(target.name+'.tmp').read_text()), {'new': True})

    def test_atomic_replace_only_retries_access_or_sharing_errors(self):
        for code in (5, 32, 33):
            error = OSError('transient Windows lock'); error.winerror = code
            with self.subTest(winerror=code), \
                 patch.object(cm.os, 'replace', side_effect=[error, None]) as replace, \
                 patch.object(cm.time, 'sleep'):
                cm.replace_file('source', 'target')
                self.assertEqual(replace.call_count, 2)
        with patch.object(cm.os, 'replace', side_effect=FileNotFoundError('missing source')) as replace, \
             patch.object(cm.time, 'sleep') as sleep:
            with self.assertRaises(FileNotFoundError): cm.replace_file('source', 'target')
            self.assertEqual(replace.call_count, 1)
            sleep.assert_not_called()


if __name__ == '__main__':
    unittest.main()
