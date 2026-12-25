"""Allowlist for install commands. Visitors paste these into a terminal.

Only the whole commands in forms() pass; everything else is refused. The build never runs them.
"""
import re

OWNER = 'Eris-Margeta'
FIELDS = ('installCommand', 'installCommandWindows')
MAX_LENGTH = 300
NAME = r'[A-Za-z0-9_][A-Za-z0-9._-]*'
PATH = NAME + r'(?:/' + NAME + r')*'
ARGS = r'(?: [A-Za-z0-9._=/-]+)*'


def forms(repository, tag, windows):
    """Every allowed command, whole. None runs a file from the visitor's disk: the only code that
    can run is the script piped from this template's release tag. `cd` enters only the fetched folder."""
    base, tag = re.escape('https://github.com/' + repository), re.escape(tag)
    home = re.escape(repository.split('/')[1].removesuffix('.git'))
    asset = base + '/releases/download/' + tag + '/' + NAME
    script = '(?:' + asset + '|' + base + '/raw/(?:refs/tags/)?' + tag + '/' + PATH + ')'
    archive = '(?:' + asset + r'\.tar\.gz|' + base + '/archive/refs/tags/' + tag + r'\.tar\.gz)'
    clone = 'git clone (?:--depth 1 )?--branch ' + tag + ' ' + base + r'(?:\.git)?'
    then = '; ' if windows else ' && '
    cloned = [clone + '(?:' + then + 'cd ' + home + ')?', clone + ' (' + NAME + ')(?:' + then + r'cd \1)?']
    if windows:
        return cloned + ['irm ' + script + r' \| iex']
    return cloned + ['curl -fsSL ' + script + r' \| (?:sh|bash)(?: -s --' + ARGS + ')?',
                     'mkdir (?:-p )?(' + NAME + ') && curl -fsSL ' + archive + r' \| tar -xz(?: --strip-components=1)? -C \1(?: && cd \1)?']


def check(command, repository, version, windows=False):
    """Return the command unchanged, or raise ValueError with the reason."""
    if not isinstance(command, str) or not command or len(command) > MAX_LENGTH:
        raise ValueError('install command must be one line of 1 to ' + str(MAX_LENGTH) + ' characters')
    if not re.fullmatch('[ -~]+', command) or '..' in command:
        raise ValueError('install command must be one plain ASCII line without ".."')
    if not re.fullmatch(re.escape(OWNER) + '/' + NAME, repository):
        raise ValueError('install command needs a source repository under github.com/' + OWNER + '/')
    hosts = re.findall(r'[A-Za-z][A-Za-z0-9+.-]*://[^\s]*', command)
    if any(not url.startswith('https://github.com/' + OWNER + '/') for url in hosts):
        raise ValueError('install command fetches from outside https://github.com/' + OWNER + '/')
    tag = 'v' + version
    if not any(re.fullmatch(form, command) for form in forms(repository, tag, windows)):
        raise ValueError('install command is not an allowed form (own repository, release tag ' + tag + ', no local file is run): ' + command)
    return command


def check_template(template, required=False):
    repository, version = template['source']['repository'], template['templateVersion']
    if 'installCommand' not in template:
        if required or 'installCommandWindows' in template:
            raise ValueError('installCommand is missing')
        return
    for field in FIELDS:
        if field in template:
            check(template[field], repository, version, windows=field == 'installCommandWindows')
