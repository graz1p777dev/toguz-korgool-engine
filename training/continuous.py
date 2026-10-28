"""Local, restartable self-play / warm-start / paired-arena cycles. No cloud API."""
from __future__ import annotations
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
MODEL_SUFFIXES = ('.json', '.pt', '.training.json', '.parity.json')


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def atomic_json(path, value):
    tmp = path.with_name(path.name + '.tmp')
    with tmp.open('w', encoding='utf8') as f:
        json.dump(value, f, indent=2); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


def copy_model(source, target):
    for suffix in MODEL_SUFFIXES:
        src = source.with_suffix(suffix)
        if src.is_file():
            dst = target.with_suffix(suffix)
            tmp = dst.with_name(dst.name + '.tmp')
            shutil.copyfile(src, tmp); os.replace(tmp, dst)
    return {suffix: digest(target.with_suffix(suffix)) for suffix in MODEL_SUFFIXES
            if target.with_suffix(suffix).is_file()}


@contextlib.contextmanager
def run_lock(folder):
    # Kernel locks release on crashes; the harmless lock file is retained.
    lock = folder/'run.lock'
    f = lock.open('r+b' if lock.exists() else 'w+b')
    if lock.stat().st_size == 0: f.write(b'0'); f.flush()
    f.seek(0)
    try:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close(); raise RuntimeError('This run directory is already in use')
    try:
        yield
    finally:
        f.close()


class WindowsJob:
    """KILL_ON_JOB_CLOSE includes the arena's engine grandchildren on Ctrl+C."""
    def __init__(self):
        self.handle = None
        if os.name != 'nt': return
        import ctypes
        from ctypes import wintypes as w
        class Basic(ctypes.Structure):
            _fields_ = [('per_process', ctypes.c_int64), ('per_job', ctypes.c_int64),
                        ('flags', w.DWORD), ('min', ctypes.c_size_t), ('max', ctypes.c_size_t),
                        ('active', w.DWORD), ('affinity', ctypes.c_size_t),
                        ('priority', w.DWORD), ('scheduling', w.DWORD)]
        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ('read_ops', 'write_ops', 'other_ops', 'read', 'write', 'other')]
        class Extended(ctypes.Structure):
            _fields_ = [('basic', Basic), ('io', IO), ('process_memory', ctypes.c_size_t),
                        ('job_memory', ctypes.c_size_t), ('peak_process', ctypes.c_size_t),
                        ('peak_job', ctypes.c_size_t)]
        k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]; k.CreateJobObjectW.restype = w.HANDLE
        k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
        k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        k.CloseHandle.argtypes = [w.HANDLE]
        self.k = k; self.handle = k.CreateJobObjectW(None, None)
        info = Extended(); info.basic.flags = 0x2000
        if not self.handle or not k.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            self.close(); raise ctypes.WinError(ctypes.get_last_error())

    def assign(self, process):
        if self.handle and not self.k.AssignProcessToJobObject(self.handle, int(process._handle)):
            process.kill(); process.wait()
            raise RuntimeError('Cannot attach subprocess to cleanup job; refusing orphan-prone execution')

    def close(self):
        if self.handle:
            self.k.CloseHandle(self.handle); self.handle = None


def run_command(cmd, log):
    print('RUN ' + subprocess.list2cmdline([str(x) for x in cmd]), flush=True)
    job = WindowsJob(); process = None
    try:
        with log.open('w', encoding='utf8') as out:
            process = subprocess.Popen([str(x) for x in cmd], cwd=ROOT, stdout=out,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0,
                start_new_session=os.name != 'nt')
            job.assign(process)
            code = process.wait()
        if code:
            raise RuntimeError(f'Command failed ({code}); inspect {log}')
    finally:
        if os.name == 'nt': job.close()
        elif process:
            import signal
            try: os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError: pass
        if process and process.poll() is None:
            process.wait(timeout=15)


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run-dir', type=Path, default=ROOT/'training'/'continuous'/'local')
    p.add_argument('--initial-model', type=Path, default=ROOT/'models'/'value-v1.json')
    p.add_argument('--engine', type=Path, default=ROOT/'bin'/'toguz.exe')
    p.add_argument('--rounds', type=int, default=1, help='Additional cycles this invocation; 0 runs until stopped')
    p.add_argument('--games', type=int, default=5000)
    p.add_argument('--depth', type=int, default=8)
    p.add_argument('--workers', type=int, default=16)
    p.add_argument('--epochs', type=int, default=300)
    p.add_argument('--patience', type=int, default=30)
    p.add_argument('--batch-size', type=int, default=8192)
    p.add_argument('--lr', type=float, default=.0002)
    p.add_argument('--device', choices=['cuda', 'cpu'], default='cuda')
    p.add_argument('--threads', type=int, default=8)
    p.add_argument('--seed', type=int, default=20261101)
    p.add_argument('--arena-pairs', type=int, default=64)
    p.add_argument('--arena-ms', type=int, default=100)
    p.add_argument('--arena-workers', type=int, default=4)
    p.add_argument('--arena-depth', type=int, default=30)
    p.add_argument('--arena-nodes', type=int, default=0, help='0 = equal time only; positive for inexpensive tests')
    p.add_argument('--keep-archives', type=int, default=0, help='0 keeps all every-third-cycle archives (default); N explicitly keeps last N')
    return p


def execute(args):
    folder = args.run_dir.resolve(); folder.mkdir(parents=True, exist_ok=True)
    with run_lock(folder):
        config = {k: str(v.resolve()) if isinstance(v, Path) else v for k, v in vars(args).items()
                  if k not in ('rounds', 'keep_archives')}
        config['engine_sha256'] = digest(args.engine)
        config['train_script_sha256'] = digest(ROOT/'training'/'train.py')
        config['continuous_script_sha256'] = digest(Path(__file__))
        config['arena_script_sha256'] = digest(ROOT/'tests'/'neural_arena.py')
        state_path = folder/'state.json'
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding='utf8'))
            if state['config'] != config:
                raise ValueError('Run settings/code changed. Use a new --run-dir to preserve provenance.')
            if (digest(Path(state['incumbent'])) != state['incumbent_sha256'] or
                digest(Path(state['incumbent']).with_suffix('.pt')) != state['incumbent_checkpoint_sha256']):
                raise ValueError('Incumbent weights/checkpoint were modified outside this run')
        else:
            if not args.initial_model.with_suffix('.pt').is_file():
                raise ValueError('Initial model requires matching .json and .pt checkpoint')
            initial = folder/'initial.json'; hashes = copy_model(args.initial_model.resolve(), initial)
            state = {'config': config, 'completed': 0, 'incumbent': str(initial),
                     'incumbent_sha256': hashes['.json'], 'incumbent_checkpoint_sha256':hashes['.pt'], 'active': None}
            atomic_json(state_path, state)
        target = state['completed'] + args.rounds if args.rounds else None
        while target is None or state['completed'] < target:
            if (folder/'STOP').exists():
                print('STOP found. Remove it before continuing.', flush=True); break
            cycle = state['completed'] + 1
            cd = folder/f'cycle-{cycle:06d}'; cd.mkdir(exist_ok=True)
            candidate = cd/'candidate.json'; data = cd/f'positions-{cycle:06d}.jsonl'
            if state['active'] is None:
                state['active'] = {'cycle': cycle, 'stage': 0, 'incumbent': state['incumbent'],
                                   'started_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
                atomic_json(state_path, state)
            active = state['active']; incumbent = Path(active['incumbent'])
            def phase(number, action):
                if active['stage'] < number:
                    if (folder/'STOP').exists(): raise InterruptedError('STOP found at phase boundary')
                    started = time.perf_counter()
                    action()
                    active.setdefault('phase_seconds', {})[str(number)] = time.perf_counter()-started
                    active['stage'] = number; atomic_json(state_path, state)
            seed = (args.seed + 104729 * cycle) % 2000000000
            phase(1, lambda: run_command([args.engine, 'dataset', '--games', args.games,
                '--workers', args.workers, '--depth', args.depth, '--seed', seed,
                '--sample-every', 1, '--model', incumbent, '--blend', 1, '--output', data], cd/'generate.log'))
            replay = [folder/f'cycle-{n:06d}'/f'positions-{n:06d}.jsonl' for n in range(max(1, cycle-2), cycle+1)]
            phase(2, lambda: run_command([sys.executable, ROOT/'training'/'train.py', '--data', *replay,
                '--out', candidate, '--warm-start', incumbent.with_suffix('.pt'), '--epochs', args.epochs,
                '--patience', args.patience, '--batch-size', args.batch_size, '--lr', args.lr,
                '--device', args.device, '--threads', args.threads, '--seed', args.seed], cd/'train.log'))
            phase(3, lambda: run_command([sys.executable, ROOT/'tests'/'neural_checks.py', args.engine,
                '--model', candidate], cd/'checks.log'))
            # Fresh arena seeds are disjoint from data-generation seeds. Both players use blend=1.
            arena_seed = seed + 2100000000
            phase(4, lambda: run_command([sys.executable, ROOT/'tests'/'neural_arena.py', '--engine', args.engine,
                '--model', candidate, '--blend', 1, '--baseline-model', incumbent, '--baseline-blend', 1,
                '--pairs', args.arena_pairs, '--workers', args.arena_workers, '--seed', arena_seed,
                '--time-ms', args.arena_ms, '--nodes', args.arena_nodes, '--depth', args.arena_depth,
                '--out', cd/'arena.json'], cd/'arena.log'))
            def decide():
                arena = json.loads((cd/'arena.json').read_text(encoding='utf8'))
                summary = arena['summary']; ci = summary['paired_bootstrap_95_score_interval']
                n = summary['complete_pairs']
                promote = bool(args.arena_pairs >= 32 and summary['truncated']==0 and
                               n==args.arena_pairs and ci and ci[0]>.5)
                active['decision'] = {'promote': promote, 'summary': summary, 'candidate_sha256': digest(candidate),
                    'incumbent_sha256': digest(incumbent), 'generation_seed': seed, 'arena_seed': arena_seed,
                    'reason': 'Paired bootstrap 95% lower bound > 0.5, at least 32 pairs, all games complete' if promote
                              else 'Insufficient evidence; retain incumbent',
                    'test_budget': bool(args.arena_nodes or args.arena_pairs < 32)}
                atomic_json(cd/'decision.json', active['decision'])
            phase(5, decide)
            def archive():
                if cycle % 3 == 0:
                    archive_dir = folder/'archives'/f'cycle-{cycle:06d}'
                    archive_dir.mkdir(parents=True, exist_ok=True)
                    selected = candidate if active['decision']['promote'] else incumbent
                    atomic_json(archive_dir/'manifest.json', {'cycle': cycle, 'decision': active['decision'],
                        'candidate': copy_model(candidate, archive_dir/'candidate.json'),
                        'incumbent': copy_model(selected, archive_dir/'incumbent.json')})
            phase(6, archive)
            # Single atomic pointer commit makes promotion idempotent after a crash.
            if active['decision']['promote']:
                state['incumbent'] = str(candidate)
                state['incumbent_sha256'] = digest(candidate)
                state['incumbent_checkpoint_sha256'] = digest(candidate.with_suffix('.pt'))
            atomic_json(cd/'cycle.json', {'cycle':cycle,'started_utc':active['started_utc'],
                'finished_utc':time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                'phase_seconds':active.get('phase_seconds', {}),'decision':active['decision']})
            state['completed'] = cycle; state['active'] = None
            atomic_json(state_path, state)
            # Only exact file names inside this run are eligible for removal. No recursive deletes.
            for old_dir in folder.glob('cycle-*'):
                try: old = int(old_dir.name.removeprefix('cycle-'))
                except ValueError: continue
                if old_dir.name != f'cycle-{old:06d}' or old >= cycle: continue
                paths = []
                if old <= cycle-2: paths.append(old_dir/f'positions-{old:06d}.jsonl')
                if str(old_dir/'candidate.json') != state['incumbent']:
                    paths += [(old_dir/'candidate.json').with_suffix(s) for s in MODEL_SUFFIXES]
                if old <= cycle-36:
                    paths += [old_dir/name for name in ('generate.log', 'train.log', 'checks.log', 'arena.log', 'arena.json', 'decision.json', 'cycle.json')]
                for path in paths:
                    if path.parent.resolve() != old_dir.resolve() or folder not in path.resolve().parents:
                        raise RuntimeError('Unsafe cleanup path')
                    path.unlink(missing_ok=True)
                if not any(old_dir.iterdir()): old_dir.rmdir()
            if args.keep_archives:
                for ad in (folder/'archives').glob('cycle-*'):
                    try: old = int(ad.name.removeprefix('cycle-'))
                    except ValueError: continue
                    if ad.name != f'cycle-{old:06d}' or old > cycle - 3 * args.keep_archives: continue
                    if folder not in ad.resolve().parents: raise RuntimeError('Unsafe archive cleanup path')
                    for name in ('candidate', 'incumbent'):
                        for suffix in MODEL_SUFFIXES:
                            (ad/(name+suffix)).unlink(missing_ok=True)
                    (ad/'manifest.json').unlink(missing_ok=True)
                    if not any(ad.iterdir()): ad.rmdir()
            print(json.dumps({'cycle': cycle, 'promoted': active['decision']['promote'],
                              'incumbent': state['incumbent']}, ensure_ascii=False), flush=True)
        print('Selected local incumbent: ' + state['incumbent'], flush=True)


def main():
    p = parser(); args = p.parse_args()
    if args.rounds < 0 or not 1 <= args.games <= 100000 or not 1 <= args.workers <= 64 or min(
        args.depth, args.epochs, args.batch_size, args.threads, args.arena_pairs,
        args.arena_workers, args.arena_depth) < 1 or min(args.patience, args.arena_ms,
        args.arena_nodes, args.keep_archives) < 0 or args.lr <= 0 or not (args.arena_ms or args.arena_nodes):
        p.error('Invalid counts/budgets; arena needs positive time or node budget')
    try:
        execute(args)
    except (KeyboardInterrupt, InterruptedError):
        print('\nStopped safely; rerun the same command to continue the unfinished phase.', flush=True)
        return 130
    return 0


if __name__ == '__main__':
    sys.exit(main())
