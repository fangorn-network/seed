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
