# test_cutgate_plus_sep.py
import os, sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "bin", "main-ops")
)
import cutgate

CASES = [
    ("python3 -I a.py + python3 -I b.py + bash c.sh", True),
    ("python3 -I a.py && bash c.sh", False),
    ("echo 'a + b'", False),
    ("echo $((1 + 2))", False),
    ("expr 1 + 2", False),
]
passed = 0
for cmd, refused in CASES:
    r = cutgate.testsyntax_refusal("# card\nTEST: %s\nLAST LINE: x\n" % cmd)
    ok = bool(r) == refused and (not refused or "' + '" in r and "' && '" in r)
    print("%s %r -> %r" % ("ok  " if ok else "FAIL", cmd, r))
    passed += ok
print("test_cutgate_plus_sep=%d/%d" % (passed, len(CASES)))
sys.exit(0 if passed == len(CASES) else 1)
