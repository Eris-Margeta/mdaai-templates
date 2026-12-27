# ci_repo_profiles.py: holds, per repository, the local commands that stand in for each hosted CI job.
# The local CI program imports it, so local checks follow the hosted workflow.
TLAPIN = "/opt/mdaai/work/tools/tla/tla2tools.jar"
TLAENV = 'export TLA_TOOLS="${TLA_TOOLS:-%s}"; ' % TLAPIN

ZIGPIN = 'test "$(zig version)" = "$(cat .zig-version)"'


def S(h, label, cmd=None, why=None):
    return {"h": h, "label": label, "cmd": cmd, "why": why}


EXAMPLEDB = {
    "tree": "/opt/mdaai/hq/exampledb",
    "workflows": [".github/workflows/ci.yml"],
    "jobs": {
        "ci.yml:check": [
            S(
                "93eed0b6c4",
                "install Zig",
                ZIGPIN,
                "the runner installs Zig; here the version is compared",
            ),
            S("36b0b9000e", "model check", TLAENV + "make models"),
        ],
        "ci.yml:test": [S("716060f9a5", "tests", "zig build test")],
    },
    "small": ["zig build test"],
}

EXAMPLELIB = {
    "tree": "/opt/mdaai/work/examplelib",
    "workflows": [".github/workflows/ci.yml"],
    "jobs": {
        "ci.yml:fmt": [S("bf5fab0610", "format", "cargo fmt --all --check")],
        "ci.yml:clippy": [S("8b9849bf86", "lints", "cargo clippy --locked")],
        "ci.yml:test": [S("d2a8a7ac9d", "tests", "cargo test --locked")],
    },
    "umasks": ["002", "022"],
}

PROFILES = {"exampledb": EXAMPLEDB, "examplelib": EXAMPLELIB}
