# fill.py: replaces placeholders in network-boot templates with values from the environment.
# Called by pxe/setup.sh when preparing a network install.
# Without it, install templates would have to hard-code addresses or keys.
import os
import re
import sys

text = open(sys.argv[1]).read()
gone = sorted(k for k in set(re.findall(r"@([A-Z_]+)@", text)) if "PXE_" + k not in os.environ)
if gone:
    sys.exit("fill.py: %s: no value for %s" % (sys.argv[1], ", ".join(gone)))
with open(sys.argv[2], "w") as f:
    f.write(re.sub(r"@([A-Z_]+)@", lambda m: os.environ["PXE_" + m.group(1)], text))
