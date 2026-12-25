"""Credential routing for the approved local preview path. No commands run."""
from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import projects
from app.registry import catalog
from install_related_desktop_apps import default_apps
import local_tools_launcher as launcher


class PreviewLaunchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        tools = root / 'tools'
        self.runner = tools / 'bin' / 'demo'
        self.runner.parent.mkdir(parents=True)
        self.runner.touch(mode=0o700)
        self.script = tools / 'helper.py'
        self.script.touch()
        env = patch.dict(os.environ, PROJECT_STUDIO_DATA_DIR=str(root / 'state'),
                         STUDIO_TOOLS=str(tools), EXAMPLE_PRIVATE_VALUE='not passed')
        env.start()
        self.addCleanup(env.stop)
        self.repo = root / 'source'
        self.repo.mkdir()
        self.reference = self.repo / '.studio-secrets.json'
        self.manifest = dict(version=1, project='demo', local_profiles=['fixture', 'preview'],
                             profiles={'preview': [['/bin/bash','-c','.venv/bin/python src/app.py --preview']],
                                       'dev': [['/bin/bash','-c','.venv/bin/python src/app.py --real-processing']]})
        self.reference.write_text(json.dumps(self.manifest))
        command = 'demo "$STUDIO_TOOLS/helper.py" --preview --web-port 8010 --api-port 8011'
        path = self.repo / 'project-studio.json'
        path.write_text(json.dumps(dict(id='demo', name='Test', url='http://localhost:8010/',
            env={'PYTHONDONTWRITEBYTECODE':'1'},
            processes=[dict(name='local', command=command, ports=[8011,8010])])))
        projects.commit(catalog(), projects.plan(path))
        self.app, = default_apps()
        self.process, = self.app.processes
        self.record = projects.verified(self.app.slug)

    def start(self, app, process):
        with patch.object(launcher, '_find_app', return_value=app), \
                patch.object(launcher, 'STATE_ROOT', self.repo / 'logs'), \
                patch.object(launcher, '_children', {}), \
                patch.object(launcher.subprocess, 'Popen', return_value=SimpleNamespace(pid=123)) as popen:
            started = launcher._start_process(app, process)
            self.assertEqual(started, popen.called)
            return popen.call_args

    def test_explicit_preview_uses_only_clean_toolchain(self):
        call = self.start(self.app, self.process)
        self.assertEqual(call.args[0], ['/bin/bash', '-c', self.process.command])
        self.assertNotIn('EXAMPLE_PRIVATE_VALUE', call.kwargs['env'])
        self.assertEqual(call.kwargs['cwd'], str(self.repo))

    def test_approval_is_still_required(self):
        self.reference.write_text(json.dumps({**self.manifest, 'local_profiles': []}))
        self.assertIsNone(self.start(self.app, self.process))

    def test_ambiguous_or_real_commands_keep_the_development_gate(self):
        command = self.process.command
        for other in (command.replace('--preview', '--real-processing'),
                      command + ' --real-processing', command + ' && launch-real',
                      command + '\nother', command + ' # --preview', command.replace('8010','8020'),
                      command.replace('--web-port','--api-port'), command.replace('demo ', 'other '),
                      command.replace('helper.py', '../helper.py'), command.replace('=1 ', '=$(command) ')):
            with self.subTest(other=other):
                changed = replace(self.process, command=other)
                app = replace(self.app, processes=(changed,))
                self.assertFalse(launcher._local_preview(app, changed, self.record, self.repo, self.manifest))
        # Even an otherwise matching command without its local tool must use the shared runner.
        self.script.unlink()
        call = self.start(self.app, self.process)
        self.assertEqual(call.args[0][-5:], ['_run','--','/bin/bash','-c',command])

    def test_requires_a_unique_explicit_local_profile_and_studio_registration(self):
        for override in ({'local_profiles': []}, {'local_profiles':'preview'},
                         {'local_profiles':['preview', 'preview']}, {'profiles': {}},
                         {'profiles':{'preview':self.manifest['profiles']['dev']}},
                         {'profiles':{'preview':self.manifest['profiles']['preview'] * 2}}):
            self.assertFalse(launcher._local_preview(self.app, self.process, self.record,
                                                     self.repo, {**self.manifest, **override}))
        for record in ({}, {**self.record, 'toolchain':'system'}, {**self.record, 'dependencies':{}}):
            self.assertFalse(launcher._local_preview(self.app, self.process, record, self.repo, self.manifest))
