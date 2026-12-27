# One queue for heavy commands: Slurm

A job waits for a machine with room, gets the processors and memory it asked for and no more, and its exit code comes
back to you. One machine is enough; more machines make it worth more. The controller always runs on `host-main`.

## What you must have first

- Debian 13 with systemd and its own Slurm packages on every machine; no other version was tried.
- Your user may run `sudo` without a password on every machine, also over SSH.
- `bwrap` on `host-main` (package `bubblewrap`), `python3`, and `ssh <name>` without a question for every other machine.
- The same user name and user number on all machines, and the ports 6817, 6818 and 61001 to 62000 open between them.

## Start

1. Fill in `[queue]` of `setup.toml`: one `[[queue.machines]]` block per machine. Needed: `name`, `cpus` (`nproc`) and
   `memory_mb` (`free -m`); for a machine beside `host-main` also `address`, and `address` of `[queue]` itself.
2. `python3 setup/mdaai-setup apply queue` checks them and writes `state/slurm/conf/`.
3. `ops/slurm/slurm-setup install` installs the packages of Debian and starts the services. The key of the queue is made
   on `host-main` and goes to the others by SSH; it is never printed.
4. `ops/slurm/slurm-run -c 1 -m 200 -- hostname` must print a machine and end with 0.
5. Set `alarm 1` in `state/rules/QUEUE-SWITCH` and add `idle-wait` to `[units]` of `setup.toml`.

A new machine from bare hardware: `ops/newhost/add-machine` writes its block into `setup.toml`, applies it and installs the
queue there; `--remove` takes it out again. Fill in `address` of `[queue]` first.

A changed number: `setup.toml`, `apply queue`, then `ops/slurm/slurm-setup config`. Running jobs go on.

## Use

    ops/slurm/slurm-run -c 4 -m 6000 -n web -d /opt/mdaai/work/my-app -- npm test

`-D 1` = one of the machine's places for disk-heavy jobs, `-C ssd` = kind of machine, `-p ssd` = that kind if it has room
now, else any, `-x host-b` = not that machine, `-e NAME` = take this variable along (nothing else goes along).

- rc 137 with "asked N MB, that was too little" = ended for memory, not a red test. rc 75 = the command did not run or its
  end is not known: never a result. `squeue` and `sinfo` show the queue.
- Use `slurm-run` or `srun-lan`, never plain `srun`: where `/etc/hosts` gives the own name as 127.0.1.1, it hangs.
- The folder of `-d` must be on the machine that takes the job. `slurm-run` does not copy it.
- `/tmp` in memory counts as memory of the job that writes there.

## Tools per machine (switch `features`)

`-C node26` or `-C 'pg18&rust'` starts a job only where a green check found that tool. List the tools of your projects in
`state/rules/MACHINE-TOOLS.tsv` and their names in `tools` of `[queue]`; `bin/main-ops/machines-ready --features` (unit
`machines-ready`, once an hour) checks them. No machine has the tool: the job waits and starts when a check finds it.
Then set `features 1` and run `slurm-setup config`. `no-tool` in `sinfo` is down on purpose, it only carries the names.

## Memory really used (switch `sizes`)

Every run that ended leaves a line in `state/slurm/use.tsv`: time, job, class, machine, MB asked, MB used, processors
asked, used, seconds waited, run, end, rc. `slurm-run -k <class> -m auto:<MB>` asks for what the class really used, while
`sizes 1` is set and there are at least three runs; else for `<MB>`.

## Files

| File | What |
|---|---|
| slurm.conf | settings that are the same everywhere; your machines come in from `setup.toml` |
| cgroup.conf | processors and memory held by the kernel |
| job-prolog, job-epilog | 150 MB/s of disk per job (other number: `DISK_MBPS=` in `/etc/slurm/disk-limit`); the memory really used |
| slurmctld-small.conf | the controller: 512 MB and one processor at most, its state in memory |
| lan.conf | the services listen on the addresses you gave, not on all |
| slurm-setup | `install`, `config`, `remove <host>`, `status` |

## Way back and limits

`ops/slurm/slurm-setup remove host-b`, `host-main` last, takes away the packages it added, the config, the key and the logs.
It refuses while the machine has jobs, or when other packages would go with them.

- A restart of `host-main` forgets the queue. A machine that goes away is noticed after 30 to 50 seconds and its job is
  queued again, so a job that writes outside its own folder must bear to run twice.
- A machine that is itself a container may have no limit for the disk.
- Slurm does not see what runs outside it: leave room with `keep_cores` and `keep_mb`.
