# {{CARD_PREFIX}}-<n> (<tier>; wall <minutes>) <one-line goal>
ORDER:    owner/orders/<file> | in-session: "<quoted request>"
TIER:     <tier>-<effort> [WHY: <why a cheaper tier cannot>]
WHERE:    <folder or repo + branch>
FILES:    <paths/globs it may change; NEW for new files>
DEPENDS:  none
DATASAFE: <optional; required on cards that touch data>
LESSONS:  none
DO:       1 ...
ACCEPT:   1 ...
TEST:     <one runnable command>
RESULT:   DID {{CARD_PREFIX}}-<n> <evidence> | DIDNT {{CARD_PREFIX}}-<n> WHY:<OWN|DEP|SPEC|TOOL|INFRA> <reason>
