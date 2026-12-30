import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import seed


class SeedTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        root = self.home / '.seed'
        root.mkdir()
        clients = {c: (self.home / c, f, d) for c, (_, f, d) in seed.CLIENTS.items()}
        self.calls, self.remote = [], []
        for m in (patch.multiple(seed, ROOT=root, APP=root/'seed.py', CONFIG=root/'config.json',
                                 CLIENTS=clients, rpc=self.rpc),
                  patch.dict(os.environ, FANGORN_TOKEN='mock'),
                  patch('builtins.input', return_value='enable'), patch('subprocess.Popen')):
            m.start()
            self.addCleanup(m.stop)
        self.existing = {'hooks': {'Stop': [{'hooks': [{'command': 'echo hi', 'type': 'command'}]}]}}
        self.settings = self.home / 'claude' / 'settings.json'
        seed.save(self.settings, self.existing)
        self.args = SimpleNamespace(client='both', project=self.home, name='shelves')
        with contextlib.redirect_stdout(io.StringIO()):
            seed.install(self.args)
        self.cfg = seed.read(seed.CONFIG)
        self.db = seed.database()
        self.addCleanup(self.db.close)

    def rpc(self, token, method, **args):
        self.calls.append(method)
        if method == 'whoami':
            return dict(address='alice' if token == 'mock' else 'bob', privateRepos=['me'])
        if method == 'my_search':
            return self.remote
        self.assertEqual(args['repo'], 'me')
        if method == 'my_get':
            return next(r for r in self.remote if r['id'] == args['id'])
        self.assertEqual(method, 'publish')
        self.remote.extend(dict(repo='me', **r) for r in args['records'])
        return dict(txHash='ok')

    def event(self, client='codex', name='UserPromptSubmit', sid='123', **extra):
        base, _, folder = seed.CLIENTS[client]
        path = base / folder / (sid + '.jsonl')
        path.parent.mkdir(exist_ok=True, parents=True)
        event = dict(session_id=sid, transcript_path=str(path), cwd=str(self.home),
                     hook_event_name=name, prompt='What color?')
        with contextlib.redirect_stdout(io.StringIO()) as out:
            seed.hook(client, {**event, **extra})
        return path, out.getvalue()

    def turn(self):
        path, _ = self.event()
        with path.open('a') as f:
            for kind, message in [('user_message', 'What color?'), ('tool', 'hidden'),
                                  ('agent_message', 'We chose blue because of contrast. api_key=secret')]:
                print(json.dumps(dict(type='event_msg', payload=dict(type=kind, message=message))), file=f)
        self.event(name='Stop')
        self.event(name='SessionEnd')

    def test_cross_client(self):
        self.turn()
        seed.flush(self.db, self.cfg)
        self.assertEqual(len(self.remote), 1)
        self.assertNotRegex(str(self.remote), 'hidden|secret')
        self.db.execute('DELETE FROM recent')
        self.db.commit()
        self.remote.append(dict(self.remote[0], payload=dict(self.remote[0]['payload'], project='other', markdown='wrong')))
        path, output = self.event('claude')
        self.assertIn('blue', json.loads(output)['hookSpecificOutput']['additionalContext'])
        self.assertNotIn('wrong', output)
        self.assertFalse(self.event('claude')[1])
        path.write_text(json.dumps(dict(sessionId='123', type='assistant', message=dict(content=[
            dict(type='thinking', text='hidden'), dict(type='text', text='Next label box seven')])) ) + '\n')
        self.event('claude', 'Stop')
        seed.flush(self.db, self.cfg)
        self.assertIn('box seven', str(self.remote))
        self.assertNotIn('hidden', str(self.remote))

    def test_uncertain_write(self):
        self.turn()
        def lost(*args, **kwargs):
            result = self.rpc(*args, **kwargs)
            if args[1] == 'publish':
                raise TimeoutError
            return result
        with patch.object(seed, 'rpc', lost), self.assertRaises(TimeoutError):
            seed.flush(self.db, self.cfg)
        seed.flush(self.db, self.cfg)
        self.assertEqual(self.calls.count('publish'), 1)
        self.assertIn('my_get', self.calls)

    def test_account(self):
        self.turn()
        with patch.dict(os.environ, FANGORN_TOKEN='wrong'), self.assertRaises(RuntimeError):
            seed.flush(self.db, self.cfg)
        self.assertNotIn('publish', self.calls)

    def test_scope(self):
        self.event(cwd='/tmp')
        self.event(agent_id='child')
        self.event(transcript_path='/tmp/123.jsonl')
        self.assertNotIn('my_search', self.calls)
        path, _ = self.event(name='Stop')
        path.write_text('{"type":"event_msg","payload":{"type":"user_message","message":"old"}}\n')
        self.turn()
        seed.flush(self.db, self.cfg)
        self.assertNotIn('old', str(self.remote))

    def test_settings(self):
        seed.hooks('claude', True)
        self.assertEqual(len(seed.read(self.settings)['hooks']['Stop']), 2)
        seed.hooks('claude', False)
        self.assertEqual(seed.read(self.settings), self.existing)

    def test_pause(self):
        self.turn()
        seed.save(seed.CONFIG, dict(self.cfg, paused=True))
        seed.flush(self.db, self.cfg)
        self.assertFalse(self.remote)

    def test_consolidation(self):
        self.assertEqual(seed.consolidate(['Decision A'], 'Decision A\nNext B'), ['Decision A', 'Next B'])

    def test_late_transcript(self):
        path, _ = self.event(transcript_path=None)
        with path.open('w') as f:
            for text in ('older private text', 'What color?'):
                print(json.dumps(dict(type='event_msg', payload=dict(type='user_message', message=text))), file=f)
        self.event(name='Stop')
        seed.flush(self.db, self.cfg)
        self.assertNotIn('older private text', str(self.remote))
        self.assertIn('What color?', str(self.remote))

    def test_background_batch(self):
        self.turn()
        self.turn()
        seed.worker(0)
        self.assertEqual(len(self.remote), 2)
        self.assertEqual(self.calls.count('publish'), 1)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM queue').fetchone()[0], 0)

    def test_oauth_callback(self):
        from concurrent.futures import ThreadPoolExecutor
        from urllib.request import urlopen
        from urllib.error import HTTPError
        import hashlib
        import base64

        def callback(url):
            params = seed.parse_qs(seed.urlsplit(url).query)
            redirect = params['redirect_uri'][0]
            self.assertTrue(redirect.startswith('http://127.0.0.1:'))
            self.assertEqual(params['scope'], ['fangorn offline_access'])
            self.challenge = params['code_challenge'][0]
            query = dict(iss=seed.ISSUER, state=params['state'][0], code='mock')
            for invalid in (dict(state='invalid'), dict(iss='https://other.test')):
                with self.assertRaises(HTTPError):
                    urlopen(redirect + '?' + seed.urlencode({**query, **invalid}), timeout=4)
            with urlopen(redirect + '?' + seed.urlencode(query), timeout=4) as response:
                self.assertEqual(response.status, 200)

        def post(endpoint, body):
            if endpoint == 'register':
                return dict(client_id='cli')
            self.assertEqual(body['code'], 'mock')
            digest = hashlib.sha256(body['code_verifier'].encode()).digest()
            self.assertEqual(base64.urlsafe_b64encode(digest).decode().rstrip('='), self.challenge)
            return dict(access_token='mock', refresh_token='first', expires_in=3600)

        with ThreadPoolExecutor(1) as pool, patch.object(seed, 'oauth_post', post), contextlib.redirect_stdout(io.StringIO()):
            jobs = []
            with patch.object(seed, 'open_browser', lambda url: jobs.append(pool.submit(callback, url))):
                self.args.auth = 'oauth'
                seed.install(self.args)
            jobs[0].result()
        cfg = seed.read(seed.CONFIG)
        self.assertTrue(cfg['oauth'])
        self.assertEqual(seed.credentials(cfg), 'mock')
        self.assertEqual((seed.ROOT / 'oauth.json').stat().st_mode & 0o777, 0o600)

    def test_oauth_refresh(self):
        from concurrent.futures import ThreadPoolExecutor
        cfg = self.cfg
        seed.configure_auth(cfg, 'mock', dict(access='old', refresh='first', client_id='cli', expires=0), False)
        result = dict(access_token='mock', refresh_token='second', expires_in=3600)
        with patch.object(seed, 'oauth_post', return_value=result) as post, ThreadPoolExecutor(2) as pool:
            self.assertEqual(list(pool.map(seed.credentials, [cfg, cfg])), ['mock', 'mock'])
            self.assertEqual(post.call_count, 1)
        self.assertEqual(seed.read(seed.ROOT/'oauth.json')['refresh'], 'second')
        seed.recall(self.db, cfg, 'shelves', 'labels')
        self.assertIn('my_search', self.calls)

    def test_lost_refresh(self):
        seed.configure_auth(self.cfg, 'mock', dict(access='old', refresh='first', client_id='cli', expires=0), False)
        with patch.object(seed, 'oauth_post', side_effect=TimeoutError) as post:
            with self.assertRaises(TimeoutError):
                seed.credentials(self.cfg)
            with self.assertRaises(RuntimeError):
                seed.credentials(self.cfg)
            self.assertEqual(post.call_count, 1)

    def test_wrong_wallet(self):
        self.args.auth = 'oauth'
        with patch.object(seed, 'sign_in', return_value=dict(access='wrong')), self.assertRaises(RuntimeError):
            seed.install(self.args)
        self.assertEqual(seed.read(seed.CONFIG), self.cfg)
        self.assertFalse((seed.ROOT/'oauth.json').exists())

    def test_decline_setup(self):
        self.args.auth = 'oauth'
        with patch.object(seed, 'sign_in', return_value=dict(access='mock')), patch('builtins.input', return_value='n'), contextlib.redirect_stdout(io.StringIO()):
            seed.install(self.args)
        self.assertEqual(seed.read(seed.CONFIG), self.cfg)
        self.assertFalse((seed.ROOT/'oauth.json').exists())

    def report(self, check=False):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            seed.status(self.db, self.cfg, check)
        return out.getvalue()

    def test_status_lifecycle(self):
        self.assertIn('Configured · waiting', self.report())
        self.turn()
        calls = self.calls.copy()
        report = self.report()
        self.assertEqual(calls, self.calls)
        self.assertIn('Hook ran', report)
        self.assertRegex(report, r'Waiting to save +1')
        self.assertNotIn('blue', report)
        seed.flush(self.db, self.cfg)
        report = self.report()
        self.assertIn('1 known on this device', report)
        self.assertIn('Last save confirmed', report)
        self.assertRegex(report, r'Waiting to save +0')
        self.assertNotIn('blue', report)

    def test_status_remote_check(self):
        self.turn()
        seed.flush(self.db, self.cfg)
        self.db.execute('DELETE FROM receipts')
        self.db.commit()
        self.remote.append(dict(self.remote[0], repo='other', id='different'))
        self.turn()
        self.calls.clear()
        for _ in range(2):
            output = self.report(True)
            self.assertIn('1 known on this device', output)
            self.assertIn('Connected', output)
            self.assertNotIn('blue', output)
            self.assertRegex(output, r'Waiting to save +1')
        self.assertNotIn('publish', self.calls)

    def test_pending_is_not_waiting(self):
        self.turn()
        self.db.execute("UPDATE queue SET batch='sent'")
        self.db.commit()
        output = self.report()
        self.assertRegex(output, r'Waiting to save +0')
        self.assertRegex(output, r'Awaiting confirmation +1')
        self.assertNotIn('blue', output)

    def test_recall_original_on_later_prompt(self):
        self.event()
        def hit(client, minute, text):
            p = dict(seed=1, client=client, project='shelves', markdown=text,
                     date=seed.datetime.datetime(2026,12,30,13,minute).astimezone().isoformat())
            return dict(repo='me', id=client, type='checkpoint', payload=p)
        self.remote = [hit('codex', 40, 'Later mention of 1:37 PM'), hit('claude', 37, 'User: hello, world')]
        _, out = self.event(prompt='use Seed, what is my message from 1:37pm?')
        ctx = json.loads(out)['hookSpecificOutput']['additionalContext']
        self.assertIn('Claude Code', ctx)
        self.assertIn('hello, world', ctx)
        self.assertNotIn('Later mention', ctx)
        self.assertEqual(self.calls.count('my_search'), 2)
        self.assertFalse(self.event(prompt='continue normally')[1])

    def test_recall_before_publish(self):
        self.turn()
        self.calls.clear()
        clock = seed.datetime.datetime.now().strftime('%H:%M')
        _, out = self.event('claude', prompt='Use Seed to recall my message at ' + clock)
        self.assertIn('blue', out)
        self.assertIn('waiting to save', out)
        self.assertNotIn('secret', out)
        self.assertEqual(self.calls, [])

    def test_installed_skill_preserves_edits(self):
        for client in seed.CLIENTS:
            skill = seed.CLIENTS[client][0]/'skills/seed/SKILL.md'
            self.assertIn('name: seed', skill.read_text())
            if client == 'claude':
                skill.write_text('edited')
            seed.manage_skill(client, remove=True)
            self.assertEqual(skill.exists(), client == 'claude')

    def test_failure_still_routes_recall(self):
        self.event()
        with patch.object(seed, 'rpc', side_effect=TimeoutError):
            _, out = self.event(prompt='Use Seed, find my secret message')
        self.assertIn('Fangorn search unavailable', out)
        self.assertIn('Do not run tools', out)
