# Machine Settings

This folder holds machine-level configuration files managed by the repository so a reinstall never loses hand-tuned settings and drift is caught by `bin/main-ops/machine-settings`.

Each setting is stored as the actual file that goes on the machine, with four required header lines at the top:

```conf
# target: /etc/sysctl.d/92-mdaai-write-queue.conf
# machines: spinning disks
# cause: why this setting exists and what failed without it
# way-back: exact steps to remove and revert the setting
```

## Header fields

- `target`: absolute path where the file lives on the machine (no `..` segments).
- `machines`: which machines the setting applies to, expressed as `all` or a machine fact (comma-separated facts mean all must hold):
  - `all` — applies to every machine.
  - `runs Docker` — applies when `<root>/etc/docker`, `<root>/usr/bin/docker`, or `<root>/usr/bin/dockerd` exists (or `<root>/etc/machine-facts` lists `runs Docker`).
  - `spinning disks` — applies when any non-ROM, non-loop block device under `<root>/sys/block/*/queue/rotational` is `1` (or `<root>/etc/machine-facts` lists `spinning disks`).
  - `has systemd` — applies when `<root>/etc/systemd` exists.
  - `machine:<name>` — matches `--machine <name>` (or `<root>/etc/hostname`).
- `cause`: short reason and date for the setting.
- `way-back`: how to undo the setting safely.

## Usage

Compare a machine root (read-only):

```bash
bin/main-ops/machine-settings compare --root /
bin/main-ops/machine-settings compare --root /path/to/root --machine host-main
```

Output contract:

- Match: silent (exit `0`).
- Changed setting: one `CHANGED <target> ...` line showing both repo and machine values (exit `1`).
- Missing file: one `MISSING <target>` line (exit `1`).
- File on the machine in a managed `.d` folder not known by the repository: one `UNKNOWN <path>` line (exit `1`; dotfiles and `README*` are ignored).
- `--apply` requires `--machine <name>`; calling `--apply` without a named machine, or when `<root>/etc/hostname` exists and is neither `<name>` nor `dev-<name>`, is refused (exit `2`) without writing.
- Unknown arguments or words are refused (exit `2`); `--help` answers without acting (exit `0`).
