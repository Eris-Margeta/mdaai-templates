# hotbuild_class.py: tells whether a command is a quick app reload, a full build or a test build.
# Used by the hot loop guard and the worker records.
# Without it, each of them could judge the same command in a different way.
import re

_HOT = re.compile(r"mac-ios-hot")
_BUILD = re.compile(r"mac-ios-build(?:\.sh)?(?:\s|$)")
_TEST_MODE = re.compile(r"(^|[\s;&|])(TEST_ARGS|FULL_PAR|MAC_FULL_OK)=")


def is_hot_cmd(cmd):
    return bool(cmd and _HOT.search(cmd))


def is_ios_build_cmd(cmd):
    return bool(cmd and _BUILD.search(cmd))


def is_test_mode_build(cmd):
    return bool(cmd and _TEST_MODE.search(cmd))
