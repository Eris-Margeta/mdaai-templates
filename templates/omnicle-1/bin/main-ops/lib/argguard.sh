# argguard.sh: checks the options and words of a shell tool before the tool does anything.
# Tools load it in their first lines; same rules as argguard.py.
# Without it, a mistyped option can start real work.
argguard_head() {
  local l n=0
  while IFS= read -r l || [ -n "$l" ]; do
    n=$((n + 1))
    [ $n = 1 ] && [ "${l:0:2}" = '#!' ] && continue
    [ "${l:0:1}" = '#' ] || break
    l=${l#\#}
    printf '%s\n' "${l# }"
  done <"$1"
}

argguard() {
  local spec=$1 me=${0##*/} t a name min=0 max=0 free=0 dashdash=0 n=0 bad='' help=0 flags=' ' vals=' '
  shift
  local -a list
  read -ra list <<<"$spec"
  for t in "${list[@]}"; do
    case $t in
    --) dashdash=1 ;;
    -*=) vals+="${t%=} " ;;
    -*) flags+="$t " ;;
    *)
      [[ $t =~ ^([0-9]+)(-([0-9]+)|\+(\.\.\.)?)?$ ]] || {
        echo "$me: argguard: bad spec word '$t'" >&2
        exit 2
      }
      min=${BASH_REMATCH[1]} max=${BASH_REMATCH[3]:-${BASH_REMATCH[1]}}
      [[ $t == *+* ]] && max=-1
      [[ $t == *... ]] && free=1
      ;;
    esac
  done
  while [ $# -gt 0 ]; do
    a=$1
    shift
    [ $free = 1 ] && [ $n -ge "$min" ] && break
    case $a in
    --help | -h)
      help=1
      break
      ;;
    --)
      [ $dashdash = 1 ] && break
      bad=${bad:-"unknown option '--'"}
      ;;
    -?*)
      name=${a%%=*}
      if [[ $a =~ [[:space:]] && $a != -*=* ]] || [[ $a =~ ^-[0-9.]+$ && $flags$vals != *" $a "* ]]; then
        n=$((n + 1))
      elif [[ $flags == *" $a "* ]]; then
        :
      elif [[ $vals == *" $name "* ]]; then
        [ "$a" = "$name" ] || continue
        if [ $# = 0 ] || [[ $1 == --* || $1 == -h || $flags$vals == *" $1 "* ]]; then
          bad=${bad:-"option $a needs a value"}
        else shift; fi
      else
        bad=${bad:-"unknown option '$name'"}
      fi
      ;;
    *) n=$((n + 1)) ;;
    esac
    [ "$max" -ge 0 ] && [ $n -gt "$max" ] && bad=${bad:-"a word too many: '$a'"}
  done
  if [ $help = 1 ]; then
    argguard_head "$0"
    exit 0
  fi
  [ -z "$bad" ] || {
    echo "$me: ${bad//$'\n'/ }; see $me --help" >&2
    exit 2
  }
}
