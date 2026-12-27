#!/bin/bash
# judge-loop.sh: keeps sending finished, not yet judged work of the given projects to be judged.
# Run it in the background; it wakes on new results and stops after a while.
# Without it, finished work waits until someone remembers to judge it.
. /opt/mdaai/hq/bin/main-ops/lib/napchg.sh
main() {
  cd /opt/mdaai/hq || exit 1
  end=$(($(date +%s) + 12 * 3600))
  while [ "$(date +%s)" -lt "$end" ]; do
    for p in "$@"; do bin/main-ops/judge-unjudged "$p" >/dev/null 2>&1; done
    napchg 120 state/jobs /opt/mdaai/work/outbox
  done
}
main "$@"; exit $?
