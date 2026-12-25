"""Run with a Pillow-enabled Python on the Mac used for curation."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

try:
    from scripts import project_media as media
except ModuleNotFoundError as error:
    if error.name != 'PIL':
        raise
    media = None


@unittest.skipUnless(media and sys.platform == 'darwin', 'Requires macOS and Pillow')
class Visuals(unittest.TestCase):
    def test_gallery_publication_notifies_only_its_own_workspace(self):
        import os
        from unittest.mock import patch
        from app.workspace import project_media_root
        from local_tools_launcher import _media_stamp
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, PROJECT_STUDIO_DATA_DIR=tmp):
            gallery = project_media_root()
            gallery.mkdir()
            media.index(gallery.parent)
            self.assertEqual(_media_stamp(), '0')
            media.index(gallery)
            self.assertNotEqual(_media_stamp(), '0')

    def test_cover_compositions(self):
        images = [media.Image.new('RGB', (600,400), c) for c in ('red','blue','green')]
        def cover(layout, inputs):
            return media.compose('demo', 'Demo', 'screen', inputs, 'Cover: '+layout, (.5,.5))[1]
        mosaic = cover('mosaic', images)
        for point, channel in [((500,500),0), ((1600,250),2), ((1600,750),1)]:
            self.assertGreater(mosaic.getpixel(point)[channel], 100)
        for layout in ('mosaic','duo','trio'):
            with self.assertRaises(ValueError):
                cover(layout, images[:2])
        for layout in ('pair','stack','inset','split'):
            self.assertEqual(cover(layout, images[:2]).size, media.SIZE)

    def test_named_screen_survives_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve()
            root = path/'gallery'
            guide = path/'brief.md'
            guide.write_text('Feature: Evidence\nFocus: 50 50\n')
            phone = path/'menu.png'
            media.Image.new('RGB',(390,844),'blue').save(phone)
            args = (root,'demo','Demo',None,'screen','Example',[phone])
            media.curate(*args,guide,screens={'phone-menu':phone})
            out = root/'demo/view-phone-menu.jpg'
            original = out.read_bytes()
            media.curate(*args)
            self.assertEqual(out.read_bytes(),original)
            self.assertFalse((root/'History').exists())
            media.index(root)
            self.assertIn('demo/view-phone-menu.jpg',(root/'index.html').read_text())
            with self.assertRaises(ValueError):
                media.curate(*args,screens={'../outside':phone})
            self.assertEqual(out.read_bytes(),original)

    def test_unregistered_app_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve()
            root = path/'gallery'
            guide = path/'brief.md'
            guide.write_text('Feature: Evidence\nFocus: 50 50\nPortrait: 2 fit\nShow <example>.\n')
            files = [path/'first.png', path/'second.png']
            for file, color in zip(files, ('red', 'blue')):
                media.Image.new('RGB', (600, 400), color).save(file)
            args = (root, 'demo', 'Demo', None, 'screen', 'Example')
            media.curate(*args, files, guide)
            pack = root/'demo'
            old = (pack/'media.json').read_bytes()
            with media.Image.open(pack/'feature.jpg') as im:
                self.assertEqual(im.size, (1080,1350))
                self.assertGreater(im.getpixel((540,790))[2], 240)
            media.index(root)
            page = (root/'index.html').read_text()
            self.assertIn('demo/board.jpg', page)
            self.assertIn('&lt;example&gt;', page)
            self.assertNotIn(str(path), page)
            media.curate(*args, files)
            self.assertFalse((root/'History').exists())
            with self.assertRaisesRegex(ValueError, 'distinct'):
                media.curate(*args, files[:1]*2)
            with self.assertRaisesRegex(ValueError, 'Portrait source'):
                media.curate(*args, files[:1])
            media.Image.new('RGB', (600,400), 'green').save(files[1])
            with self.assertRaisesRegex(ValueError, 'changed'):
                media.curate(*args, files, expected=json.loads(old)['sources'])
            self.assertEqual((pack/'media.json').read_bytes(), old)
            # Re-exporting an image does not approve unrelated changes to the UI.
            manifest = pack/'media.json'
            prior = dict(json.loads(old), activity={'src':'earlier'})
            old = json.dumps(prior).encode()
            manifest.write_bytes(old)
            media.curate(*args, files)
            self.assertEqual(json.loads(manifest.read_bytes())['activity'],prior['activity'])
            self.assertEqual((pack/'SHOTS.md').read_text(), guide.read_text())
            self.assertEqual(next((root/'History').glob('*/media.json')).read_bytes(), old)


class VisualActivity(unittest.TestCase):
    def test_scope_edits_deletions_and_unavailable_paths(self):
        from app.visual_activity import snapshot, status
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            app = base/'apps/web'
            app.mkdir(parents=True)
            (base/'SHOTS.md').write_text('Watch: apps/web\n')
            page = app/'home.tsx'
            page.write_text('entry')
            item = {'processes':[{'repo':str(base)}]}
            meta = {'activity':snapshot(base,item)}
            (base/'apps/other.tsx').write_text('sibling')
            (app/'README.md').write_text('docs')
            (app/'dist').mkdir()
            (app/'dist/build.js').write_text('generated')
            self.assertEqual(status(base,item,meta)[0], 'unchanged')
            page.write_text('new landing page')
            self.assertEqual(status(base,item,meta), ('review','UI activity in apps/web'))
            other = app/'new.css'
            other.touch()
            meta['activity'] = snapshot(base,item)
            other.unlink()
            self.assertEqual(status(base,item,meta)[0], 'review')
            self.assertEqual(status(base,{},meta)[0], 'manual')
            (base/'SHOTS.md').write_text('Watch: ../outside\n')
            self.assertEqual(status(base,item,meta)[0], 'manual')
