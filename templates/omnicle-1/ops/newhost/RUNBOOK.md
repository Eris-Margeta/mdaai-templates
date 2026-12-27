# The recipe: a new machine

One command adds it, the same command goes on after a break, and one command takes it out again.
You need: the new machine, a network cable, a screen and a keyboard for five minutes.

## 1. At the machine

1. Plug in power, the network cable (same network as the controller), screen and keyboard.
2. Switch it on and open the BIOS (usually Del or F2). Switch **on**: virtualization ("Intel Virtualization Technology" or
   "SVM Mode") and start over the network ("Network Boot" or "PXE"). Save.
3. On the controller type the command of part 2. When it says `waiting`, start the machine again and choose the network in
   its boot menu (F11, F12 or F8). From here on you can go away from the machine.

## 2. The command

    ops/newhost/add-machine <name> --for tests --plan     shows what would happen, changes nothing
    ops/newhost/add-machine <name> --for tests            does it

The name is yours to choose: small letters, digits, `-`. The kind of machine follows from the work:

| `--for` | Kind | Why |
|---|---|---|
| tests | Proxmox | the jobs run in a VM: made again in minutes, the machine below stays clean |
| control | Proxmox | a VM can be saved, moved and put back when the control program breaks |
| storage | Debian | the disks must be seen directly: their health, their sleep, and a pool any other Debian can read |
| gpu | Debian | the job needs the graphics card itself; this recipe does not pass a card into a VM |

`--kind proxmox` or `--kind debian` chooses otherwise. `--at <address>` gives the address; without it the first free one is taken.
First time in an installation: copy `settings.example.toml` to `settings.toml` and fill it in.

## 3. What you see

| Line | What happens |
|---|---|
| `step install` | the machine starts over the network and shows its disks; Debian goes onto one of them |
| `step pve` | kind Proxmox: Debian becomes Proxmox, one restart |
| `step host` or `bare` | the VM for the jobs, or the user and the work disk on the machine itself |
| `step base`, `console` | packages, caches with a limit each; a password for the screen goes into the secret store |
| `step tools`, `slurm` | the tools the jobs need (and `extra` from `settings.toml`); the queue knows the machine |
| `step proof` | one restart, everything must come back by itself, then one real job |
| `step trial`, `places` | the trial of the merge check, then the machine is written into every list |
| **Time** | from the command to `is added`, from empty disks without a break (trial VMs): Debian 11 min (673 s); Proxmox 42 min (2493 s), of which 10 min are two starts of a VM inside a VM, slow only in the trial |

`ok` = is so already, `do` = done now, `would` = missing (`--plan`). At the end: `is added`. Then commit what `git status` shows.

**The disk question.** An empty disk is used without asking. A disk with something on it is shown with its size, serial number
and content, and you are asked. Type its name and everything on it is erased; press only Enter and it is left alone. Without a
terminal the command stops and shows both answers: `--erase <disk>:<serial number>` or `--leave-disk <disk>:<serial number>`. The machine waits.
A disk with data that has no serial number, or the same one as another disk, is never erased by this command, because nothing
says for certain which disk it is after a start. Leave it alone (then no disk that looks the same is touched after the
installation), or empty it yourself or take it out.

**The merge check waits for the trial.** It uses a machine only after restart, first job and trial were green. A machine whose
trial was red takes jobs of the queue, but no part of the merge check.

## 4. If it does not go on

First: type the same command again. It looks at every step and does only what is missing.

| You see | Do |
|---|---|
| `waiting` for minutes | Cable? Network start on in the BIOS? Chosen in the boot menu? Same network as the controller? |
| `virtualization is OFF` | BIOS, part 1, step 2 |
| `not empty` or `has data on it` | the disk question above |
| `answers, but not to our key` | another machine has this address: `--at` with a free one |
| `no login ... with our key` | look at its screen; does it have the address the command shows? |
| `a machine of another name` | the address belongs to a machine that is in use: `--at` with another one |
| `FAIL` and some lines | the last lines of the log on the new machine: `/var/log/<tag>-add-machine.log` |
| `jobs run on` | wait for them, then the same command |

`ops/newhost/places check` shows every machine that stands in one list and is missing in another.

## 5. Out again

`ops/newhost/add-machine <name> --remove` takes it out of every list and the queue. It refuses while jobs run there. If the
machine is broken and never comes back: add `--gone`.

## Not automatic

- **Graphics driver:** a machine for `gpu` gets no driver. Install it by hand.
- **Fan control:** the machine keeps what its BIOS does.
- **Backup:** there is none. Everything of `tests` can be made again; for `storage` and `control` set one up yourself.
- **Wiping on removal:** `--remove` erases nothing on the machine. Erase the disks yourself before you give it away.
