# machine-names.sh: lists the other machines from the HOST lines of state/rules/MACHINES.md.
# Loaded by shell tools.
# Without it, each tool keeps its own list and a new machine is forgotten in one of them.
MACHINES_LIB=${BASH_SOURCE[0]%/*}
machines() {
  local out
  out=$(awk '$1 == "HOST" && NF >= 3 && $2 ~ /^[A-Za-z0-9][A-Za-z0-9._-]*$/ && $3 ~ /^\/[A-Za-z0-9._\/-]*$/ {
    print $2, $3, ($2 == "host-c" ? "host-c" : "vm") }' "${1:-${PLACE_RULES:-$MACHINES_LIB/../../../state/rules/MACHINES.md}}" 2>/dev/null)
  [ -z "$out" ] || printf '%s\n' "$out"
}
