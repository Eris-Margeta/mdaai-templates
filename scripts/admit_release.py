#!/usr/bin/env python3
"""Mirror one tagged template release into this index. Copies bytes; never executes template code.

    python3 scripts/admit_release.py ID CHECKOUT CATALOG_VERSION

CHECKOUT is a clone of the template's canonical repository. The release is the tag
v<VERSION>, read from Git, so uncommitted files are never mirrored. A new ID also needs
its entry (id, title, description, protocol, source.repository, license) in templates.json first.
"""
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ('installCommand', 'installCommandWindows')


def git(checkout, *args):
    return subprocess.run(['git', '-C', str(checkout), *args], check=True, capture_output=True).stdout


def write(path, data):
    path.write_text(json.dumps(data, indent=2) + '\n')


def admit(ident, checkout, catalog_version, root=ROOT):
    if not re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', ident):
        raise ValueError('invalid template id')
    catalog = json.loads((root / 'templates.json').read_text())
    export = json.loads((root / 'export-manifest.json').read_text())
    template = next(t for t in catalog['templates'] if t['id'] == ident)
    version = git(checkout, 'show', 'HEAD:VERSION').decode().strip()
    revision = git(checkout, 'rev-parse', '--verify', 'refs/tags/v' + version + '^{commit}').decode().strip()
    modes = {}
    for line in filter(None, git(checkout, 'ls-tree', '-r', '-z', revision).decode().split('\0')):
        details, name = line.split('\t', 1)
        modes[name] = details.split()[0]
    names = list(modes)
    # A package manifest, when present, selects the portable files; otherwise all tracked files are.
    package = {}
    if 'export-manifest.json' in names:
        package = {f['path']: f for f in json.loads(git(checkout, 'show', revision + ':export-manifest.json'))['files']}
        names = [n for n in names if n in package]
    prefix = 'templates/' + ident + '/'
    roles = {f['path']: f['role'] for f in template.get('files', [])}
    before = {e['path']: e for e in export['files']}
    repository = template['source']['repository']
    files, entries, payload = [], [], {}
    for name in sorted(names, key=lambda n: prefix + n):
        if modes[name] not in ('100644', '100755'):
            raise ValueError('only regular files can be mirrored: ' + name)
        data = git(checkout, 'show', revision + ':' + name)
        path, digest = prefix + name, hashlib.sha256(data).hexdigest()
        role = roles.get(path) or package.get(name, {}).get('role', 'required')
        old = before.get(path)
        if old and old['sha256'] == digest:
            upstream = old['upstreamProvenance']
        elif name in package:
            keys = ('sourcePath', 'sourceRevision', 'sourceBaseRevision', 'sourceSha256', 'transformation', 'publicReleaseAdaptation')
            upstream = {k: package[name][k] for k in keys if k in package[name]}
        else:
            upstream = {'sourcePath': name, 'sourceRevision': revision, 'sourceSha256': digest, 'transformation': 'none; original template content'}
        payload[path] = data
        files.append({'path': path, 'sha256': digest, 'size': len(data), 'role': role})
        entries.append({'path': path, 'sourceRepository': repository, 'sourcePath': name, 'sourceRevision': revision,
                        'sourceSha256': digest, 'sha256': digest, 'size': len(data), 'transformation': 'none', 'role': role,
                        'upstreamProvenance': upstream})
    identity = json.loads(payload[prefix + 'TEMPLATE-IDENTITY.json'])
    template.update(templateVersion=version, source={'repository': repository, 'revision': revision},
                    status='review-before-adoption', complete=False, entrypoint=prefix + 'AGENTS.md')
    for field in FIELDS:
        template.pop(field, None)
        if field in identity:
            template[field] = identity[field]
    template['files'] = files
    others = [e for e in export['files'] if not e['path'].startswith(prefix)]
    export['files'] = sorted(others + entries, key=lambda e: e['path'])
    if ident == catalog['templates'][0]['id']:
        for asset in export['catalogAssets']:
            asset['sourceRevision'] = revision
    catalog['catalogVersion'] = catalog_version
    folder = root / 'templates' / ident
    if folder.exists():
        shutil.rmtree(folder)
    for path, data in payload.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
        if modes[path.removeprefix(prefix)] == '100755':
            (root / path).chmod(0o755)
    write(root / 'templates.json', catalog)
    write(root / 'export-manifest.json', export)
    (root / 'VERSION').write_text(catalog_version + '\n')
    print(f'{ident} {version} at {revision}: {len(files)} files')


if __name__ == '__main__':
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    admit(*sys.argv[1:])
