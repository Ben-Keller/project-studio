"""Publish only the gallery assets used by Studio, outside the app process."""
import json
from pathlib import Path
import re
import shutil
import tempfile


def publish_previews(source, state):
    cache = state / 'private' / 'gallery-cache'
    if source.resolve() != source or cache.resolve() != cache:
        raise ValueError('Refusing linked gallery or cache')
    if not source.is_dir():
        return
    cache.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache.parent) as work:
        stage = Path(work) / 'new'
        stage.mkdir(mode=0o700)
        copy = source / 'portfolio.json'
        if not copy.is_symlink() and copy.is_file() and copy.stat().st_size <= 2_000_000:
            shutil.copyfile(copy, stage / copy.name)
        for folder in source.iterdir():
            if (not re.fullmatch('[a-z0-9][a-z0-9_-]{0,99}', folder.name)
                    or folder.is_symlink() or not folder.is_dir()):
                continue
            dest = stage / folder.name
            for name in ('card.jpg', 'cover.jpg'):
                image = folder / name
                if image.is_symlink() or not image.is_file() or image.stat().st_size > 5_000_000:
                    continue
                dest.mkdir(exist_ok=True)
                shutil.copyfile(image, dest / name)
            manifest = folder / 'media.json'
            if (not dest.exists() or manifest.is_symlink() or not manifest.is_file()
                    or manifest.stat().st_size > 2_000_000):
                continue
            try:
                data = json.loads(manifest.read_bytes())
            except ValueError:
                continue
            if isinstance(data, dict) and data.get('id') == folder.name and isinstance(data.get('project'), str):
                (dest / 'media.json').write_text(json.dumps({'id': folder.name, 'project': data['project']}))
        marker = '.studio-previews'
        (stage / marker).touch()
        old = Path(work) / 'old'
        if cache.exists():
            if not (cache / marker).is_file():
                raise ValueError('Unrecognized gallery cache')
            cache.rename(old)
        try:
            stage.rename(cache)
        except BaseException:
            if old.exists():
                old.rename(cache)
            raise


if __name__ == '__main__':
    from app.paths import state_root, catalog_path
    from app.workspace import atomic_json, project_media_root, preview_root

    if project_media_root() != preview_root():
        if not project_media_root().is_dir():
            raise SystemExit('Gallery unavailable. Existing previews retained.')
        publish_previews(project_media_root(), state_root())
    atomic_json(catalog_path().with_name('media-revision.json'), {'version': 1})
