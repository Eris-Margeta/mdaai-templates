# What a worker must know about one repository

`<folder name of the repository>.md` in this folder is added to the prompt of every worker that `bin/main-ops/claude-worker.sh`
starts there. Write only what a fresh copy needs and what cost somebody time: how packages are installed, where builds go, which
tests are slow. No file = nothing is added. The facts of a project itself belong in the project.
