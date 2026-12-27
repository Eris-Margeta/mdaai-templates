# disks.py: inspects block devices and partitions to decide which disks are empty or hold data.
# Called by askdisk.sh during network installation.
# Without it, disk selection would rely on fragile text parsing or unstable device order.
import json
import sys

try:
    with open(sys.argv[1]) as f:
        s = json.load(f)
except FileNotFoundError:
    s = {}
cmd, a = sys.argv[2], sys.argv[3:]
disks = sorted(s.get("disks", []), key=lambda d: d["name"])
if cmd == "list":
    for d in disks:
        on = d.get("on", "").replace(" ", "_") or "-"
        print(d["name"], d["gb"], d["kind"], d.get("serial") or "noserial", on)
elif cmd == "get":
    print(s.get(a[0], "") or "")
elif cmd == "choose":
    least, alone, left, yes = int(a[0]), int(a[1]), a[2].split(), a[3].split()
    serials = [d.get("serial") or "noserial" for d in disks]
    yes = [
        x for x in yes if not x.endswith(":noserial") and serials.count(x.partition(":")[2]) == 1
    ]
    usable = [
        d
        for d in disks
        if d["name"] not in left
        and "%s:%s" % (d["name"], d.get("serial") or "noserial") not in left
        and (not d.get("on") or "%s:%s" % (d["name"], d.get("serial") or "noserial") in yes)
    ]
    can = [d for d in usable if int(d["gb"]) >= least]

    def rank(d):
        return "nvme ssd hdd".split().index(d["kind"])

    can = [
        d
        for d in can
        if int(d["gb"]) >= alone
        or any(x is not d and int(x["gb"]) >= 130 and rank(x) <= rank(d) for x in usable)
    ]
    if not can:
        print(
            "no disk for the system: %d GB is the least with a second disk for the jobs, %d GB without; "
            "it must be empty or have your yes" % (least, alone)
        )
        sys.exit(1)
    d = min(can, key=lambda d: (rank(d), int(d["gb"]), d["name"]))
    print("%s:%s" % (d["name"], d.get("serial") or "noserial"))
else:
    sys.exit("disks.py: unknown word %s" % cmd)
