"""Restartable, text-only DeepSeek arena. No credentials appear in reports.

Queue contract: ROOT/queue/cycle-NNNNNN/job.json contains cycle, engine, model
(absolute paths), optionally depth/nodes/time_ms/blend/max_plies. One locked
worker processes three games per candidate while local training runs separately.
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import hashlib
import json
import math
import os
from pathlib import Path
import re
import ssl
import sys
import time
import urllib.error
import urllib.request

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'tests'))
from neural_arena import Engine, ref

MODEL = 'deepseek-flash'  # Official alias: DeepSeek V4.1 Flash 1017.
ENDPOINT = 'https://api.deepseek.com/chat/completions'
RULES = """Play Toguz Korgool. All positions/moves are numeric text, no tools.
Ring pits 0..17, sow increasing indices modulo 18. Player0 owns 0..8;
player1 owns 9..17. Start 9 stones/pit, scores 0, no tuzes; player0 starts.
Choose a nonempty owned non-tuz pit. With >1 stones leave one in source and
sow the remainder from next pit; with 1 empty source and sow into next pit.
Every stone landing in any existing tuz immediately scores for its owner.
If last stone lands in an ordinary enemy pit and its new count is even,
capture that entire pit. If its count is 3, create a tuz and capture the 3
automatically only if mover has no tuz, local pit index is not 8 (ninth pit),
and enemy's tuz does not have that same local index. At most one tuz/player.
tuzes[player] is local index 0..7 of their tuz on ENEMY row, or -1 absent.
Scores >=82 win immediately. If side to move has no legal moves, sweep
each row's remaining stones to its owning player's score; larger score wins,
81-81 draws. Repetition is NOT a draw; a ply limit is only truncation.
Return only requested JSON. eval is finite -1..1 from YOUR (DeepSeek) view,
-1 losing, 0 equal, +1 winning. Never invent a move outside legal_moves."""


def replace_atomic(source, target, attempts=23):
    """Windows readers may briefly deny replacement; at most 9.75s backoff.

    Do not unlink the destination: exhausting the bound preserves the previous
    checkpoint and the complete temporary file, then stops essential work.
    """
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt + 1 == attempts:
                raise
            time.sleep(min(.05 * 2 ** min(attempt, 4), .5))


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    with tmp.open('w', encoding='utf8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    replace_atomic(tmp, path)


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf8'))


def markdown_text(value):
    """Keep model comments plain text: no links, HTML, table or line injection."""
    value = re.sub(r'(?:https?://|www\.)\S+', 'ссылка удалена', str(value), flags=re.I)
    value = ' '.join(value.split())[:160]
    value = value.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    return re.sub(r'([\\`*_{}\[\]()#+!|])', r'\\\1', value)


def write_summary(root, status, games):
    usage = status['usage']
    lines = ['# Матчи с DeepSeek V4.1 Flash', '',
        'Облако: ' + ('отключено' if status.get('disabled') else 'включено') +
        '; серия терминальных поражений DeepSeek: ' + str(status['consecutive_losses']) + '.',
        'Причина отключения: ' + markdown_text(status.get('disabled_reason', 'нет')) + '.',
        f"Запросов: {usage['requests']}; токенов: {usage['total_tokens']} "
        f"(вход {usage['prompt_tokens']}, выход {usage['completion_tokens']}, "
        f"попадания кеша {usage['prompt_cache_hit_tokens']}).", '']
    if games:
        last = games[-1]
        lines += [f"Последняя партия: {last['id']}, цикл {last['cycle']}, "
                  f"полуходов {len(last['moves'])}, статус {markdown_text(last['status'])}.", '']
    lines += ['Ниже только достоверные завершённые партии. Оценка −1…+1 дана с точки зрения DeepSeek; '
              'комментарий модели не меняет результат независимой проверки.', '',
              '| Партия | Цикл | Сторона DeepSeek | Итоговый счёт 0:1 | Результат DeepSeek | Последняя оценка | Короткий комментарий |',
              '|---|---|---|---|---|---|---|']
    for game in games:
        if game['status'] != 'terminal':
            continue
        ev = next((m['eval'] for m in reversed(game['moves']) if 'eval' in m), None)
        comment = game.get('review', {}).get('reason') or game.get('review_status', 'ожидается')
        scores = game['result']['scores']
        result = {-1: 'поражение', 0: 'ничья', 1: 'победа'}[game['deepseek_outcome']]
        lines.append(f"| {game['id']} | {game['cycle']} | {game['deepseek_side']} | "
                     f"{scores[0]}:{scores[1]} | {result} | {ev if ev is not None else '—'} | {markdown_text(comment)} |")
    target = Path(root) / 'SUMMARY_RU.md'
    tmp = target.with_name(target.name + '.tmp')
    with tmp.open('w', encoding='utf8') as f:
        f.write('\n'.join(lines) + '\n'); f.flush(); os.fsync(f.fileno())
    replace_atomic(tmp, target, attempts=4)


def verify_snapshot(job):
    for name in ('model', 'engine'):
        expected = job.get(name + '_sha256')
        if expected is None:
            continue
        digest = hashlib.sha256()
        with Path(job[name]).open('rb') as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b''):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise ValueError('Candidate snapshot digest mismatch')


@contextlib.contextmanager
def worker_lock(root):
    path = Path(root) / 'worker.lock'
    f = path.open('a+b')
    f.seek(0, 2)
    if f.tell() == 0:
        f.write(b'0'); f.flush()
    f.seek(0)
    try:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        raise RuntimeError('DeepSeek worker already running') from None
    try:
        yield
    finally:
        f.close()


def load_key(key_file=None):
    value = os.environ.get('DEEPSEEK_API_KEY', '').strip()
    if value:
        return value
    if not key_file or os.name != 'nt':
        raise RuntimeError('DeepSeek credential unavailable')
    import ctypes
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_ubyte))]
    encrypted = Path(key_file).read_bytes()
    buf = (ctypes.c_ubyte * len(encrypted)).from_buffer_copy(encrypted)
    source = Blob(len(encrypted), buf)
    target = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    crypt.CryptUnprotectData.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    crypt.CryptUnprotectData.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not crypt.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(target)):
        raise RuntimeError('DeepSeek credential could not be decrypted')
    try:
        return ctypes.string_at(target.pbData, target.cbData).decode('utf8').strip()
    finally:
        ctypes.memset(target.pbData, 0, target.cbData)
        kernel.LocalFree(target.pbData)


class CloudError(Exception):
    def __init__(self, code, disable=False):
        self.code = code
        self.disable = disable
        super().__init__(code)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Transport:
    """Fixed official HTTPS endpoint; verified TLS, redirects refused, bounded I/O."""
    def __init__(self, key, timeout=45, retries=2):
        self.key = key
        self.timeout = min(max(timeout, 1), 90)
        self.retries = min(max(retries, 0), 2)
        self.opener = urllib.request.build_opener(
            NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def __call__(self, payload):
        body = json.dumps(payload, separators=(',', ':'), allow_nan=False).encode('utf8')
        for attempt in range(self.retries + 1):
            request = urllib.request.Request(ENDPOINT, data=body, headers={
                'Authorization': 'Bearer ' + self.key, 'Content-Type': 'application/json'})
            try:
                with self.opener.open(request, timeout=self.timeout) as response:
                    raw = response.read(65537)
                if len(raw) > 65536:
                    raise CloudError('oversized_response')
                result = json.loads(raw)
                if not isinstance(result, dict):
                    raise CloudError('malformed_response')
                return result
            except urllib.error.HTTPError as exc:
                code = exc.code
                exc.close()  # Never read/print arbitrary error bodies or headers.
                if code in (401, 402, 403):
                    raise CloudError('cloud_access_' + str(code), disable=True) from None
                if code not in (429, 500, 502, 503, 504) or attempt == self.retries:
                    raise CloudError('http_' + str(code)) from None
                time.sleep(min(2 ** attempt, 4))
            except (urllib.error.URLError, TimeoutError, OSError):
                # A timed-out request might have been billed. Do not replay it.
                raise CloudError('network_uncertain') from None
            except (ValueError, TypeError):
                raise CloudError('malformed_response') from None
        raise CloudError('retry_exhausted')


def state_from(value):
    return ref.State(tuple(value['pits']), tuple(value['scores']), tuple(value['tuzes']), value['side'])


def payload_for(game, state, kind, correction=False):
    position = dataclasses.asdict(state)
    if kind == 'move':
        question = {'you': game['deepseek_side'], **position, 'legal_moves': list(ref.legal(state)),
                    'reply': {'move': 'global integer index', 'eval': 'number -1..1'}}
        if correction:
            question['correction'] = 'Previous move invalid. Choose exactly one legal_moves index.'
        tokens = 64
    else:
        question = {'you': game['deepseek_side'], **position,
            'authoritative_result': game['result'],
            'reply': {'winner': 'player0/player1/draw',
                      'reason': 'По-русски, краткая оценка партии и результата, <=160 символов'}}
        tokens = 160
    return {'model': MODEL, 'thinking': {'type': 'disabled'}, 'response_format': {'type': 'json_object'},
            'max_tokens': tokens, 'messages': [{'role': 'system', 'content': RULES},
             {'role': 'user', 'content': json.dumps(question, separators=(',', ':'))}]}


def parse_response(response, kind):
    usage = {}
    received_usage = response.get('usage')
    if not isinstance(received_usage, dict):
        received_usage = {}
    for key in ('prompt_tokens', 'completion_tokens', 'total_tokens', 'prompt_cache_hit_tokens', 'prompt_cache_miss_tokens'):
        value = received_usage.get(key, 0)
        usage[key] = value if type(value) is int and value >= 0 else 0
    try:
        content = response['choices'][0]['message']['content']
        if not isinstance(content, str) or len(content) > 4096:
            return {}, usage
        value = json.loads(content)
        if not isinstance(value, dict):
            return {}, usage
        if kind == 'move':
            m, ev = value.get('move'), value.get('eval')
            valid_ev = type(ev) in (int, float) and -1 <= ev <= 1 and math.isfinite(ev)
            return {'move': m if type(m) is int and 0 <= m < 18 else None,
                    'eval': ev if valid_ev else None}, usage
        return {'winner': value.get('winner') if value.get('winner') in ('player0', 'player1', 'draw') else None,
                'reason': value.get('reason', '')[:160] if isinstance(value.get('reason', ''), str) else ''}, usage
    except (KeyError, IndexError, TypeError, ValueError):
        return {}, usage


class Worker:
    def __init__(self, root, transport, engine_factory=Engine, oracle=ref):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / 'games').mkdir(exist_ok=True)
        (self.root / 'queue').mkdir(exist_ok=True)
        self.transport = transport
        self.engine_factory = engine_factory
        self.oracle = oracle
        self.status = read_json(self.root / 'status.json') if (self.root / 'status.json').exists() else {}

    def stopped(self):
        return (self.root / 'STOP').exists() or (self.root.parent / 'STOP').exists()

    def publish(self):
        streak = 0
        games = [read_json(p) for p in sorted((self.root / 'games').glob('game-*.json'))]
        usage = {'requests': 0, 'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0,
                 'prompt_cache_hit_tokens': 0, 'prompt_cache_miss_tokens': 0}
        for game in games:
            for key in usage:
                usage[key] += game.get('usage', {}).get(key, 0)
            if game['status'] == 'terminal':
                streak = streak + 1 if game['deepseek_outcome'] == -1 else 0
                if streak >= 5:
                    self.status.update(disabled=True, disabled_reason='five_consecutive_terminal_losses')
        self.status.update(model=MODEL, consecutive_losses=streak, usage=usage,
            games=len(games), terminal_games=sum(g['status'] == 'terminal' for g in games),
            updated_at=time.time())
        atomic_json(self.root / 'status.json', self.status)
        try:
            write_summary(self.root, self.status, games)
        except OSError:
            # The readable summary is derived data. A reader holding it open
            # must not abort a game whose authoritative checkpoint was saved.
            pass
        return self.status

    def disable(self, reason):
        self.status.update(disabled=True, disabled_reason=reason)
        self.publish()

    def save(self, path, game):
        atomic_json(path, game)
        self.publish()

    def ask(self, path, game, state, kind, correction=False):
        existing = game.get('last_call')
        if existing:
            if existing['kind'] != kind or existing['ply'] != len(game['moves']):
                raise CloudError('checkpoint_mismatch')
            if existing['status'] == 'received':
                return existing['answer']
            raise CloudError('interrupted_request_uncertain')
        game['last_call'] = {'kind': kind, 'ply': len(game['moves']), 'status': 'pending'}
        game['usage']['requests'] = game['usage'].get('requests', 0) + 1
        self.save(path, game)
        try:
            response = self.transport(payload_for(game, state, kind, correction))
        except CloudError as exc:
            if exc.disable:
                self.disable(exc.code)
            raise
        answer, usage = parse_response(response, kind)
        for key, value in usage.items():
            game['usage'][key] = game['usage'].get(key, 0) + value
        game['last_call'].update(status='received', answer=answer)
        self.save(path, game)
        return answer

    def play(self, job, number):
        path = self.root / 'games' / f'game-{number:06d}.json'
        game = read_json(path) if path.exists() else {
            'id': number, 'cycle': job['cycle'], 'deepseek_side': (number - 1) % 2,
            'model': MODEL, 'status': 'playing', 'state': dataclasses.asdict(self.oracle.initial()),
            'moves': [], 'usage': {}, 'correction': False, 'review_complete': False}
        cached = game.get('last_call', {})
        if (game['status'] == 'terminal' and cached.get('kind') == 'review'
                and cached.get('status') == 'received' and cached.get('ply') == len(game['moves'])
                and isinstance(cached.get('answer'), dict)):
            # A status/summary write could fail after this paid answer reached
            # the game checkpoint. Restore it even if an older worker marked
            # review_complete/local_review_error, without another API call.
            game.update(review=cached['answer'], review_complete=True, review_status='received')
            game.pop('last_call', None)
            self.save(path, game)
            return game
        if game['status'] in ('aborted', 'truncated') or game.get('review_complete'):
            return game
        self.save(path, game)
        engine = None
        try:
            while game['status'] == 'playing':
                if self.stopped() or self.status.get('disabled'):
                    return game
                state = state_from(game['state'])
                outcome = self.oracle.terminal(state)
                if outcome is not None:
                    scores = list(state.scores)
                    if max(scores) < 82 and not self.oracle.legal(state):
                        scores = [scores[0] + sum(state.pits[:9]), scores[1] + sum(state.pits[9:])]
                    game.update(status='terminal', deepseek_outcome=outcome * (1 if game['deepseek_side'] == 0 else -1),
                        result={'winner': {1: 'player0', -1: 'player1', 0: 'draw'}[outcome],
                                'reason': '82_stones' if max(state.scores) >= 82 else 'empty_row_sweep', 'scores': scores})
                    self.save(path, game)  # Count loss before any optional paid review.
                    break
                if len(game['moves']) >= min(int(job.get('max_plies', 500)), 500):
                    game.update(status='truncated', result=None)
                    self.save(path, game)
                    return game
                if state.side == game['deepseek_side']:
                    answer = self.ask(path, game, state, 'move', game['correction'])
                    m = answer.get('move')
                    if m not in self.oracle.legal(state) or answer.get('eval') is None:
                        game.pop('last_call', None)
                        if game['correction']:
                            raise CloudError('invalid_move_twice')
                        game['correction'] = True
                        self.save(path, game)
                        continue
                    entry = {'move': m, 'side': state.side, 'eval': answer['eval']}
                else:
                    if engine is None:
                        engine = self.engine_factory(job['engine'], job['model'], job.get('blend', .5))
                    reply = engine.request({'state': dataclasses.asdict(state), 'depth': int(job.get('depth', 30)),
                        'nodes': int(job.get('nodes', 5000)), 'time_ms': int(job.get('time_ms', 0))})
                    m = reply['global_move']
                    if type(m) is not int or m not in self.oracle.legal(state):
                        raise CloudError('illegal_engine_move')
                    entry = {'move': m, 'side': state.side}
                child = self.oracle.move(state, m)
                self.oracle.validate(child)
                game['moves'].append(entry)
                game.update(state=dataclasses.asdict(child), correction=False)
                game.pop('last_call', None)
                self.save(path, game)
            if self.status.get('disabled'):
                game.update(review_complete=True, review_status='skipped_cloud_disabled')
            elif self.stopped():
                return game
            elif game['status'] == 'terminal':
                game['review'] = self.ask(path, game, state_from(game['state']), 'review')
                game.update(review_complete=True, review_status='received')
                game.pop('last_call', None)
            self.save(path, game)
        except CloudError as exc:
            if game['status'] == 'terminal':
                game.update(review_complete=True, review_status=exc.code)
            else:
                game.update(status='aborted', result=None, error=exc.code)
            self.save(path, game)
        except PermissionError:
            # Essential I/O exhausted its bounded retry. Stop before any next
            # API request; keep received responses and moves resumable as saved.
            raise
        except Exception:
            # Engine/local failures are never game losses; do not serialize exception data.
            if game['status'] == 'terminal':
                game.update(review_complete=True, review_status='local_review_error')
            else:
                game.update(status='aborted', result=None, error='local_engine_or_checkpoint_error')
            self.save(path, game)
        finally:
            if engine is not None:
                try:
                    engine.close()
                except Exception:
                    pass
        return game

    def process_queue(self):
        self.publish()
        for path in sorted((self.root / 'queue').glob('cycle-*/job.json')):
            if self.stopped() or self.status.get('disabled'):
                break
            job = read_json(path)
            if (path.parent / 'report.json').exists():
                continue
            try:
                verify_snapshot(job)
            except (OSError, ValueError, KeyError):
                atomic_json(path.parent / 'report.json', {'cycle': job.get('cycle'), 'games': [],
                    'completed': False, 'error': 'candidate_snapshot_verification_failed'})
                self.status['latest_error'] = 'candidate_snapshot_verification_failed'
                self.publish()
                continue
            progress_path = path.parent / 'progress.json'
            progress = read_json(progress_path) if progress_path.exists() else {}
            if 'game_ids' not in progress:
                reserved = [i for p in (self.root / 'queue').glob('cycle-*/progress.json')
                            for i in read_json(p).get('game_ids', [])]
                existing = [int(p.stem.split('-')[-1]) for p in (self.root / 'games').glob('game-*.json')]
                start = max(reserved + existing + [0]) + 1
                progress['game_ids'] = list(range(start, start + 3))
                atomic_json(progress_path, progress)
            games = []
            for number in progress['game_ids']:
                if self.stopped() or self.status.get('disabled'):
                    break
                games.append(self.play(job, number))
            if all(g['status'] != 'playing' for g in games) and (len(games) == 3 or self.status.get('disabled')):
                atomic_json(path.parent / 'report.json', {'cycle': job['cycle'], 'games': games,
                    'completed': len(games) == 3, 'disabled': self.status.get('disabled', False)})
            self.publish()
        return self.status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--key-file')
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--poll-seconds', type=float, default=5)
    args = parser.parse_args()
    root = Path(args.root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    with worker_lock(root):
        worker = Worker(root, None)
        if worker.publish().get('disabled') or worker.stopped():
            return
        try:
            worker.transport = Transport(load_key(args.key_file))
        except Exception:
            worker.disable('credential_unavailable')
            return
        while True:
            worker.process_queue()
            if args.once or worker.status.get('disabled') or worker.stopped():
                break
            time.sleep(min(max(args.poll_seconds, 1), 30))


if __name__ == '__main__':
    main()
