# The main session waits for nothing longer than 60 seconds

While a command runs in the foreground, the main session hears neither the owner nor the workers.

- A step that can take longer than 60 seconds (checkout of a big repository, local check, landing, deploy, test suite) starts with `bin/main-ops/bg <id>-<step> -- <cmd>`. Its end comes back as a line in the inbox.
- `bin/main-ops/step-time` writes the time of every card step into `.htim/steps.tsv`. A step that takes much longer than its usual time puts an `ALARM-SLOW-<step>` line in the inbox: find out why before you wait on.
- A step that is slow every time gets a card that makes it faster.
