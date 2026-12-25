"""Exercise the real page renderers without a running server or private records."""
from io import BytesIO
import os
import re
import tempfile
import unittest
from unittest.mock import Mock, patch

from app import auth, navigation
import local_tools_launcher as launcher


class NavigationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, PROJECT_STUDIO_DATA_DIR=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        state = patch.object(launcher, '_user_catalog', launcher.catalog())
        state.start()
        self.addCleanup(state.stop)

    def render(self, url, loader=False):
        handler = object.__new__(launcher.Handler)
        handler.path = url
        handler.wfile = BytesIO()
        handler.headers = {}
        handler.send_response = lambda code: self.assertEqual(code, 200)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None
        if loader:
            auth.loader(handler)
        else:
            with patch.object(launcher.studio_credentials, 'authorized', return_value=True):
                handler._dispatch_get()
        return handler.wfile.getvalue().decode()

    def test_cancelled_activity_reply_closes_only_the_disconnected_client(self):
        handler = Mock()
        handler.wfile.write.side_effect = BrokenPipeError()
        launcher._json_response(handler, {"running": False})
        self.assertIs(handler.close_connection, True)
        handler.wfile.write.side_effect = OSError("unexpected write failure")
        with self.assertRaisesRegex(OSError, "unexpected write failure"):
            launcher._json_response(handler, {})

    def test_menu_in_all_pages_and_loading_screens(self):
        for active, path in navigation.VIEWS:
            for loading in (True, False):
                with self.subTest(active=active, loading=loading):
                    page = self.render(path, loading)
                    self.assertEqual(page.count('class="studio-header"'), 1)
                    nav = re.search(r'<nav class="mode-nav".*?</nav>', page).group()
                    self.assertEqual(re.findall(r'<a href="([^"]+)"[^>]*>([^<]+)</a>', nav),
                                     [(href, label) for label, href in navigation.VIEWS])
                    self.assertEqual(nav.count('aria-current="page"'), 1)
                    self.assertIn('aria-current="page">' + active + '</a>', nav)
                    self.assertNotIn('<!-- studio-header -->', page)

    def test_explicit_mode_wins_over_preference(self):
        for saved, target in [('studio', 'portfolio'), ('portfolio', 'studio')]:
            with patch.object(launcher, 'preferences', return_value={'projectStudioMode': saved}):
                self.assertIn('aria-current="page">' + saved.title() + '</a>', self.render('/'))
                self.assertIn('aria-current="page">' + target.title() + '</a>', self.render('/?mode='+target))
