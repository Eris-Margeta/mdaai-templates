// holy-time-is-money 0.4.0 hook runtime
// holy-time-is-money.mjs: watches how long commands take and stops or flags slow, wasteful ones.
// Runs as a hook of the AI session around tool calls, on prompts and at session start.
// Without it, a session sits and waits on slow commands, again and again.
import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, realpathSync, statSync, unlinkSync, writeFileSync } from "node:fs";
import { basename, delimiter, dirname, isAbsolute, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
export const HOOK_VERSION = "0.4.0";
export const HANDOVER_START = "<!-- htim:handover:start -->";
export const HANDOVER_END = "<!-- htim:handover:end -->";
export const HANDOVER_HEADINGS = ["### Rules", "### Measured top wastes", "### Open speedups"];
export const DEFAULT_CONFIG = {
    slowSeconds: 60,
    factor: 3,
    minFeedbackSeconds: 120,
    foregroundSeconds: 120,
    slow: [],
    allow: [],
    backgroundWrappers: [],
    transparentWrappers: [],
    reuseMarks: [],
    place: false,
    handoverGate: true,
    handoverAgentTool: false,
    block: true,
};
export function loadConfig(projectDir) {
    const path = join(projectDir, ".htim.json");
    if (!existsSync(path))
        return { ...DEFAULT_CONFIG };
    const raw = JSON.parse(readFileSync(path, "utf8"));
    return { ...DEFAULT_CONFIG, ...raw };
}
export const STEPS_HEADER = "# time\tsession\ttool\tlabel\tseconds\tmode\tstatus\n";
export function parseSteps(text) {
    const out = [];
    for (const line of text.split("\n")) {
        if (line.length === 0 || line.startsWith("#"))
            continue;
        const f = line.split("\t");
        if (f.length < 7)
            continue;
        const at = Date.parse(f[0]);
        const seconds = Number(f[4]);
        if (!Number.isFinite(at) || !Number.isFinite(seconds))
            continue;
        out.push({ at, session: f[1], tool: f[2], label: f[3], seconds, mode: f[5], status: f[6] });
    }
    return out;
}
export function readSteps(path) {
    try {
        return parseSteps(readFileSync(path, "utf8"));
    }
    catch {
        return [];
    }
}
export function appendStep(path, s) {
    mkdirSync(dirname(path), { recursive: true });
    const c = (x) => x.replace(/[\t\n\r]/g, " ");
    const line = `${new Date(s.at).toISOString()}\t${c(s.session)}\t${c(s.tool)}\t${c(s.label)}\t${s.seconds.toFixed(2)}\t${s.mode}\t${c(s.status)}\n`;
    appendFileSync(path, existsSync(path) ? line : STEPS_HEADER + line);
}
export function median(xs) {
    if (xs.length === 0)
        return NaN;
    const s = [...xs].sort((a, b) => a - b);
    const m = s.length >> 1;
    return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}
const isMeasured = (s) => (s.mode === "fg" || s.mode === "wrapped" || s.mode === "tool") && (s.status === "ok" || s.status === "fail");
export function realRuns(xs) {
    const s = [...xs].sort((a, b) => a - b);
    let cut = 0;
    let gap = 10;
    for (let i = 1; i <= s.length - 3; i++) {
        const g = s[i] / Math.max(s[i - 1], 0.1);
        if (g >= gap) {
            gap = g;
            cut = i;
        }
    }
    return s.slice(cut);
}
export function history(steps, label, last = 20) {
    return steps.filter((s) => s.label === label && isMeasured(s)).slice(-last).map((s) => s.seconds);
}
export function fmt(sec) {
    if (!Number.isFinite(sec))
        return "?";
    if (sec < 10)
        return `${sec.toFixed(1)}s`;
    if (sec < 60)
        return `${Math.round(sec)}s`;
    if (sec < 3600) {
        const m = Math.floor(sec / 60);
        const s = Math.round(sec - m * 60);
        return s === 60 ? `${m + 1}m 00s` : `${m}m ${String(s).padStart(2, "0")}s`;
    }
    return `${(sec / 3600).toFixed(1)} h`;
}
function words(segment) {
    const out = [];
    const re = /"([^"]*)"|'([^']*)'|(\S+)/g;
    let m;
    while ((m = re.exec(segment)) !== null)
        out.push(m[1] ?? m[2] ?? m[3]);
    return out;
}
const WRAPPERS = new Set(["sudo", "env", "time", "nice", "ionice", "command", "exec", "npx", "bunx", "pnpx", "stdbuf", "caffeinate", "timeout", "gtimeout"]);
const WRAPPER_ARGS = {
    timeout: { opts: new Set(["-s", "--signal", "-k", "--kill-after"]), operands: 1 },
    gtimeout: { opts: new Set(["-s", "--signal", "-k", "--kill-after"]), operands: 1 },
    nice: { opts: new Set(["-n", "--adjustment"]), operands: 0 },
    ionice: { opts: new Set(["-c", "--class", "-n", "--classdata", "-p", "--pid", "-P", "--pgid", "-u", "--uid"]), operands: 0 },
    sudo: { opts: new Set(["-u", "--user", "-g", "--group", "-C", "--close-from", "-h", "--host", "-p", "--prompt", "-r", "--role", "-t", "--type", "-U", "--other-user", "-D", "--chdir"]), operands: 0 },
    env: { opts: new Set(["-u", "--unset", "-C", "--chdir"]), operands: 0 },
    stdbuf: { opts: new Set(["-i", "--input", "-o", "--output", "-e", "--error"]), operands: 0 },
};
const SETUP = new Set(["cd", "pushd", "popd", "export", "source", ".", "set", "echo", "printf", "true", "mkdir", "unset", "ulimit", "trap"]);
const LEAD_KEYWORDS = new Set(["do", "then", "else", "elif", "if", "while", "until", "!", "{", "(", "time"]);
const STRUCTURE = new Set(["for", "select", "case", "done", "fi", "esac", "}", ")", "function"]);
function core(tokens) {
    let i = 0;
    while (i < tokens.length) {
        const t = tokens[i];
        if (/^[A-Za-z_][A-Za-z0-9_]*=/.test(t) || LEAD_KEYWORDS.has(t))
            i++;
        else if (WRAPPERS.has(t)) {
            const spec = WRAPPER_ARGS[t];
            i++;
            while (i < tokens.length && tokens[i].startsWith("-")) {
                const o = tokens[i];
                i++;
                if (o === "--")
                    break;
                if (spec?.opts.has(o))
                    i++;
            }
            i += Math.min(spec?.operands ?? 0, Math.max(0, tokens.length - i - 1));
        }
        else
            break;
    }
    return tokens.slice(i);
}
function shellString(tokens) {
    if (tokens.length < 3 || !/^(ba|z|da|k)?sh$/.test(basename(tokens[0])))
        return undefined;
    for (let j = 1; j < tokens.length - 1 && tokens[j].startsWith("-"); j++) {
        if (/^-[a-z]*c[a-z]*$/.test(tokens[j]))
            return tokens[j + 1];
    }
    return undefined;
}
function nestedShellStrings(command) {
    const out = [];
    const re = /(?:^|[\s;&|(])(?:\S*\/)?(?:ba|z|da|k)?sh((?:\s+-[A-Za-z]+)*)\s+('([^']*)'|"([^"]*)")/g;
    let m;
    while ((m = re.exec(command)) !== null)
        if (/\s-[a-z]*c[a-z]*\b/.test(m[1]))
            out.push(m[3] ?? m[4]);
    return out;
}
function substitutions(command) {
    const live = command.replace(/"(?:\\[^]|[^"\\])*"|'[^']*'/g, (q) => (q.startsWith("'") ? "''" : q));
    return [...live.matchAll(/\$\(([^()]*(?:\([^()]*\)[^()]*)*)\)/g)].map((m) => m[1]);
}
const FIXED_TIMEOUT = /(^|[\s;&|(])g?timeout((?:\s+-(?:s|k|-signal|-kill-after)(?:=|\s+)\S+|\s+-[-\w]+)*)\s+[0-9.]+[smhd]?\s+/g;
export function hasFixedTimeout(command) {
    return new RegExp(FIXED_TIMEOUT.source).test(stripHeredocs(command));
}
export function stripFixedTimeout(command) {
    return command.replace(FIXED_TIMEOUT, "$1").trim();
}
export function stripHeredocs(command) {
    return command.replace(/<<-?[ \t]*(['"]?)([A-Za-z_][\w-]*)\1([^\n]*)\n[^]*?\n[ \t]*\2[ \t]*(?=\n|$)/g, (_m, _q, _tag, rest) => rest);
}
function splitCommands(command, pipes) {
    const out = [];
    let cur = "";
    let quote = "";
    for (let i = 0; i < command.length; i++) {
        const c = command[i];
        if (c === "\\" && quote !== "'") {
            cur += c + (command[++i] ?? "");
        }
        else if (quote) {
            if (c === quote)
                quote = "";
            cur += c;
        }
        else if (c === '"' || c === "'") {
            quote = c;
            cur += c;
        }
        else if (c === ";" || c === "\n" || ((c === "&" || c === "|") && command[i + 1] === c) || (pipes && c === "|")) {
            if ((c === "&" || c === "|") && command[i + 1] === c)
                i++;
            out.push(cur);
            cur = "";
        }
        else
            cur += c;
    }
    if (quote)
        return command.split(pipes ? /&&|\|\||[;\n|]/ : /&&|\|\||[;\n]/);
    out.push(cur);
    return out;
}
export function segments(command) {
    return splitCommands(stripHeredocs(command), true)
        .map((s) => s.trim())
        .filter((s) => s.length > 0);
}
export function wrappedInner(command) {
    const m = /(?:\b(?:holy-time-is-money|htim)(?:\.m?js|@[\w.-]+)?|holy-time-is-money\/\S*\/cli\.js)\s+wait-active\b[^]*?\s--\s+([^]*)$/.exec(command);
    return m ? m[1].trim() : undefined;
}
export function throughWrappers(command, wrappers = []) {
    for (const w of wrappers) {
        const [word, ...sub] = w.trim().split(/\s+/);
        const t = words(command.trim());
        if (word === undefined || t[0] === undefined)
            continue;
        const name = word.replace(/^\.\//, "");
        const head = t[0].replace(/^\.\//, "");
        if ((head !== name && !head.endsWith("/" + name)) || sub.some((x, i) => t[i + 1] !== x))
            continue;
        const cut = /\s--\s/.exec(command);
        if (cut)
            return throughWrappers(command.slice(cut.index + cut[0].length).trim(), wrappers);
    }
    return command;
}
function isTailFollow(t) {
    if (basename(t[0] ?? "") !== "tail")
        return false;
    for (const w of t.slice(1)) {
        if (w === "--")
            break;
        if (/^--follow(=.*)?$/.test(w))
            return true;
        if (/^-[A-Za-z]*[fF]/.test(w))
            return true;
    }
    return false;
}
const INTERPRETER = /^(?:(?:ba|z|da|k)?sh|python[\d.]*|node|ruby|perl|php|Rscript)$/;
const isInlineLabel = (label) => INTERPRETER.test(label);
function segmentLabel(seg) {
    const t = core(words(seg));
    if (t.length === 0)
        return "";
    if (isTailFollow(t))
        return "tail -f";
    if (INTERPRETER.test(basename(t[0]))) {
        for (const w of t.slice(1)) {
            if (w === "-m" || w === "-c" || w === "-e" || w === "-")
                break;
            if (w.startsWith("-"))
                continue;
            if (/[./]/.test(w))
                return `${basename(t[0])} ${basename(w)}`;
            break;
        }
    }
    const parts = [basename(t[0]).replace(/^(\.\/)/, "")];
    for (let i = 1; i < t.length && parts.length < 3; i++) {
        const w = t[i];
        if (w === "-m" && t[i + 1] && INTERPRETER.test(basename(t[0]))) {
            parts.push(`-m ${t[i + 1]}`);
            break;
        }
        if (!/^[A-Za-z][\w:-]*$/.test(w))
            break;
        parts.push(w);
    }
    return parts.join(" ");
}
const CHEAP = new Set(["tail", "head", "grep", "egrep", "fgrep", "rg", "cat", "wc", "sed", "awk", "sort", "uniq", "tee", "less", "ls", "pwd", "which", "date", "jq", "cut", "tr", "basename", "dirname", "readlink", "realpath", "test", "[", "stat", "file", "du", "df", "column"]);
export function labelFor(rawCommand, cfg) {
    const command = throughWrappers(rawCommand, cfg?.transparentWrappers);
    const inner = wrappedInner(command);
    if (inner !== undefined)
        return labelFor(inner, cfg);
    const t = core(words(command.trim()));
    const nested = shellString(t);
    if (nested !== undefined)
        return labelFor(nested, cfg);
    const labels = [];
    let first = "";
    let loop = false;
    for (const seq of splitCommands(stripHeredocs(command), false)) {
        const head = splitCommands(seq, true)[0].trim();
        if (/^(for|while|until|select)\s/.test(head))
            loop = true;
        const w = core(words(head));
        if (w.length === 0)
            continue;
        const l = segmentLabel(head);
        if (STRUCTURE.has(w[0]))
            continue;
        if (!first)
            first = l;
        if (SETUP.has(w[0]) || (CHEAP.has(basename(w[0])) && l !== "tail -f"))
            continue;
        if (!labels.includes(l))
            labels.push(l);
    }
    const label = labels.length > 0 ? labels.join(" && ") : first;
    return label.length > 0 ? label.slice(0, 120) + (loop && labels.length > 0 ? LOOP : "") : "shell";
}
const LOOP = " (loop)";
function sleepSeconds(command) {
    const m = /^\s*sleep((?:\s+\d+(?:\.\d+)?[smhd]?)+)\s*$/.exec(command);
    if (!m)
        return undefined;
    const unit = { s: 1, m: 60, h: 3600, d: 86400 };
    return m[1].trim().split(/\s+/).reduce((a, x) => a + parseFloat(x) * (unit[x.slice(-1)] ?? 1), 0);
}
export const DEFAULT_SLOW = [
    { kind: "test suite", re: /^(npm|pnpm|yarn|bun)\s+(run\s+)?test\b/ },
    { kind: "test suite", re: /^(pytest|jest|vitest|mocha|rspec|phpunit|tox|nox|ctest|playwright\s+test|cypress\s+run)\b/ },
    { kind: "test suite", re: /^python3?\s+-m\s+(pytest|unittest)\b/ },
    { kind: "test suite", re: /^(cargo|go|swift|dotnet|mix|deno|flutter|dart)\s+test\b/ },
    { kind: "test suite", re: /^xcodebuild\b.*\btest\b/ },
    { kind: "build", re: /^(npm|pnpm|yarn|bun)\s+(run\s+)?build\b/ },
    { kind: "build", re: /^(cargo|go|swift|dotnet)\s+build\b/ },
    { kind: "build", re: /^(\.\/)?(gradlew|gradle|mvn|mvnw)\b/ },
    { kind: "build", re: /^xcodebuild\b/ },
    { kind: "build", re: /^docker\s+(build|buildx\s+build|compose\s+build)\b/ },
    { kind: "build", re: /^(bazel|bazelisk)\s+(build|test)\b/ },
    { kind: "build", re: /^(flutter\s+build|eas\s+build|expo\s+run)\b/ },
    { kind: "build", re: /^make(?![\w-])/ },
    { kind: "clone", re: /^git\s+clone\b/ },
    { kind: "clone", re: /^gh\s+repo\s+clone\b/ },
    { kind: "worktree", re: /^git\s+worktree\s+add\b/ },
    { kind: "deploy", re: /^(kubectl\s+(apply|rollout)|helm\s+(install|upgrade)|terraform\s+apply|pulumi\s+up|cdk\s+deploy)\b/ },
    { kind: "deploy", re: /^(fly|flyctl|netlify|wrangler|firebase|serverless|sls)\s+deploy\b/ },
    { kind: "deploy", re: /^(vercel|fastlane|ansible-playbook)\b/ },
    { kind: "deploy", re: /^docker\s+push\b/ },
];
export function defaultSlowKind(rawCommand, cfg) {
    const command = throughWrappers(rawCommand, cfg.transparentWrappers);
    for (const seg of segments(command)) {
        const norm = core(words(seg)).join(" ").replace(/^\.\//, "");
        for (const r of DEFAULT_SLOW)
            if (r.re.test(norm))
                return r.kind;
    }
    for (const inner of [...nestedShellStrings(stripHeredocs(command)), ...substitutions(stripHeredocs(command))]) {
        const k = defaultSlowKind(inner, { ...cfg, slow: [] });
        if (k !== undefined)
            return k;
    }
    for (const p of cfg.slow)
        if (new RegExp(p).test(command))
            return "configured slow";
    return undefined;
}
function isWrapperSegment(seg, wrappers) {
    const w = core(words(seg))[0];
    if (w === undefined)
        return false;
    const word = w.replace(/^\.\//, "");
    return wrappers.some((e) => {
        const x = e.replace(/^\.\//, "");
        return word === x || word.endsWith("/" + x);
    });
}
export function isBackground(command, input, cfg) {
    if (input["run_in_background"] === true || input["is_background"] === true)
        return true;
    const c = command.trim();
    const wr = cfg?.backgroundWrappers ?? [];
    if (wr.length > 0) {
        const segs = segments(command);
        const wrapped = segs.filter((sg) => isWrapperSegment(sg, wr));
        if (wrapped.length > 0 && defaultSlowKind(segs.filter((sg) => !wrapped.includes(sg)).join(" ; "), { ...DEFAULT_CONFIG, ...cfg }) === undefined)
            return true;
    }
    if (/(^|[^&])&\s*(disown\s*)?$/.test(c))
        return true;
    if (/(^|[;&|]\s*)(nohup|setsid|systemd-run|disown)\b/.test(c))
        return true;
    if (/\b(tmux\s+new(-session)?\s+[^;|&]*-d|screen\s+-d?m)/.test(c))
        return true;
    return false;
}
export const isWrapped = (command) => wrappedInner(command) !== undefined;
const AGENT_LAUNCH = /(^|[\s;&|(])(claude\s+[^;&|]*(-p|--print)\b|codex\s+exec\b|gemini\s+[^;&|]*(-p|--prompt)\b)/;
export function isAgentLaunch(command) {
    return AGENT_LAUNCH.test(stripHeredocs(command));
}
function suggestLimit(medianSec) {
    const s = Number.isFinite(medianSec) ? Math.max(600, medianSec * 3) : 1800;
    return `${Math.ceil(s / 60)}m`;
}
export function shellQuote(s) {
    return /^[\w@%+=:,./-]+$/.test(s) ? s : `'${s.replace(/'/g, `'\\''`)}'`;
}
export function compareVersions(a, b) {
    const n = (v) => v.split(/[-+]/)[0].split(".").map((x) => Number(x) || 0);
    const [x, y] = [n(a), n(b)];
    for (let i = 0; i < 3; i++)
        if ((x[i] ?? 0) !== (y[i] ?? 0))
            return (x[i] ?? 0) < (y[i] ?? 0) ? -1 : 1;
    return 0;
}
function installedVersion() {
    for (const dir of (process.env["PATH"] ?? "").split(delimiter)) {
        if (!dir || /node_modules[\\/]\.bin[\\/]?$/.test(dir))
            continue;
        try {
            const real = realpathSync(join(dir, "htim"));
            for (let d = dirname(real); d !== dirname(d); d = dirname(d)) {
                const f = join(d, "package.json");
                if (!existsSync(f))
                    continue;
                const pkg = JSON.parse(readFileSync(f, "utf8"));
                return pkg.name === "holy-time-is-money" ? pkg.version : undefined;
            }
            return undefined;
        }
        catch {
        }
    }
    return undefined;
}
export function cliCommand(cfg) {
    if (cfg?.command)
        return cfg.command;
    const v = installedVersion();
    return v !== undefined && compareVersions(v, HOOK_VERSION) >= 0 ? "htim" : `npx holy-time-is-money@${HOOK_VERSION}`;
}
function asArguments(command) {
    const c = command.trim();
    const simple = segments(c).length === 1 && !/[<>`$(){}*?~&'"\\]/.test(c) && !/^[A-Za-z_]\w*=/.test(c);
    return simple ? c : `sh -c ${shellQuote(c)}`;
}
export function wrapCommand(command, limit, cli = `npx holy-time-is-money@${HOOK_VERSION}`) {
    return `${cli} wait-active --limit ${limit} --summary -- ${asArguments(command)}`;
}
function placedInner(command) {
    const m = /(?:\b(?:holy-time-is-money|htim)(?:\.m?js|@[\w.-]+)?|holy-time-is-money\/\S*\/cli\.js)\s+place\b[^]*?\s--\s+([^]*)$/.exec(command);
    return m ? m[1].trim() : undefined;
}
export function isHeavy(command, steps, cfg) {
    return slowReason(command, labelFor(command, cfg), steps, cfg).why !== undefined;
}
export function isKnownLight(command, steps, cfg) {
    const label = labelFor(command, cfg);
    return !isHeavy(command, steps, cfg) && !isInlineLabel(label) && history(steps, label).length >= 3;
}
function slowReason(command, label, steps, cfg) {
    const nap = sleepSeconds(command);
    if (nap !== undefined)
        return { median: nap, why: nap >= cfg.slowSeconds ? `it sleeps ${fmt(nap)}` : undefined };
    const known = (l) => (isInlineLabel(l) ? [] : history(steps, l));
    let h = known(label);
    if (label.endsWith(LOOP)) {
        const one = known(label.slice(0, -LOOP.length));
        if (!(median(h) >= median(one)))
            h = one;
    }
    const med = median(h);
    if (h.length >= 1 && med >= cfg.slowSeconds)
        return { median: med, why: `measured median ${fmt(med)} over ${h.length} run${h.length === 1 ? "" : "s"} in .htim/steps.tsv` };
    const kind = defaultSlowKind(command, cfg);
    if (kind !== undefined && !(h.length >= 3 && med < cfg.slowSeconds))
        return { median: med, why: `on the default slow list (${kind}); no fast measured runs yet` };
    return { median: med };
}
function expandVars(s) {
    return s
        .replace(/^~(?=\/|$)/, process.env["HOME"] ?? "~")
        .replace(/\$\{([A-Za-z_]\w*)\}|\$([A-Za-z_]\w*)/g, (m, a, b) => process.env[(a ?? b)] ?? m);
}
export function referencedFiles(command, cwd) {
    const bases = [cwd];
    for (const seg of segments(command)) {
        const w = words(seg);
        if (w[0] === "cd" && w[1])
            bases.push(resolve(bases[bases.length - 1], expandVars(w[1])));
    }
    const cands = new Set();
    const raw = expandVars(command.replace(/\$\(\s*cat\s+/g, " ")).replace(/[()<>`"';|&]/g, " ");
    for (const w of raw.split(/\s+/)) {
        const v = w.replace(/^@/, "").replace(/^--?[\w-]+=/, "");
        if (v.length > 0 && v.length < 512 && /[\w.]/.test(v))
            cands.add(v);
    }
    const found = new Set();
    for (const c of cands) {
        for (const base of isAbsolute(c) ? [""] : bases) {
            const p = isAbsolute(c) ? c : resolve(base, c);
            try {
                if (statSync(p).isFile())
                    found.add(p);
            }
            catch {
            }
        }
    }
    return [...found];
}
export function hasHandoverBlock(text) {
    return verifyHandoverText(text).ok;
}
export function verifyHandoverText(text) {
    const missing = [];
    const a = text.indexOf(HANDOVER_START);
    const b = text.indexOf(HANDOVER_END);
    if (a < 0)
        missing.push(HANDOVER_START);
    if (b < 0)
        missing.push(HANDOVER_END);
    if (a >= 0 && b >= 0 && b < a)
        missing.push("end marker after start marker");
    const inner = a >= 0 && b > a ? text.slice(a, b) : "";
    for (const h of HANDOVER_HEADINGS)
        if (!inner.includes(h))
            missing.push(h);
    if (inner.length > 0 && !/^- \S/m.test(inner))
        missing.push("at least one rule line");
    return { ok: missing.length === 0, missing };
}
const handoverFix = (cli) => `Put the wall-time block into the successor's prompt. Generate it with
  ${cli} handover            (prints the block)
  ${cli} handover >> brief.md  (append to a prompt file)
and pass the prompt (or the file) that contains it. Check a prompt file with
  ${cli} verify-handover brief.md`;
export function decideShell(command, input, steps, cfg, cwd) {
    const label = labelFor(command, cfg);
    const plain = throughWrappers(command, cfg.transparentWrappers);
    const bg = isBackground(plain, input, cfg);
    const wrapped = isWrapped(plain);
    const mode = bg ? "bg" : wrapped ? "wrapped" : "fg";
    if (cfg.handoverGate && isAgentLaunch(command)) {
        const inline = hasHandoverBlock(command) || /\b(holy-time-is-money|htim)(@[\w.-]+)?\s+handover\b/.test(command);
        const viaFile = !inline && referencedFiles(command, cwd).some((f) => {
            try {
                return hasHandoverBlock(readFileSync(f, "utf8"));
            }
            catch {
                return false;
            }
        });
        if (!inline && !viaFile) {
            return {
                allow: false,
                label,
                mode,
                message: `holy-time-is-money: blocked an agent launch without the handover block.\nA successor session that does not get the wall-time rules and the measured wastes starts from zero and repeats them.\n${handoverFix(cliCommand(cfg))}`,
            };
        }
    }
    if (!cfg.block)
        return { allow: true, label, mode };
    const placed = cfg.place ? placedInner(plain) : undefined;
    if (mode !== "fg" && (!cfg.place || placed !== undefined))
        return { allow: true, label, mode };
    for (const p of cfg.allow)
        if (new RegExp(p).test(command))
            return { allow: true, label, mode };
    const payload = placed ?? wrappedInner(plain) ?? plain;
    const { why, median: med } = slowReason(payload, labelFor(payload, cfg), steps, cfg);
    if (why === undefined)
        return { allow: true, label, mode };
    const cli = cliCommand(cfg);
    if (cfg.place && placed === undefined && sleepSeconds(payload) === undefined) {
        return {
            allow: false,
            label,
            mode,
            message: `holy-time-is-money: refused a heavy step on this machine: "${label}" (${why}).
A heavy step goes to the least loaded known machine (.htim/machines.tsv), not to the one the agent runs on. Run it as
  ${cli} wait-active --limit ${suggestLimit(med)} --summary -- ${cli} place -- ${asArguments(stripFixedTimeout(payload))}
Output that must land in this tree: ${cli} place --local -- <cmd>. Machines and their room: ${cli} place status.`,
        };
    }
    const timed = hasFixedTimeout(command);
    const inner = timed ? stripFixedTimeout(command) : command.trim();
    const head = timed
        ? `holy-time-is-money: blocked a slow step under a fixed timeout: "${label}" (${why}).
A fixed timeout kills the step at N seconds whether it is still working or not, and until then it holds this whole session in the foreground. Drop the timeout and rerun it one of these ways:`
        : `holy-time-is-money: blocked a slow step in the foreground: "${label}" (${why}).
A foreground run holds this whole session until the step ends, and a fixed timeout around it kills work that is still going. Rerun it one of these ways:`;
    return {
        allow: false,
        label,
        mode,
        message: `${head}
  1. the same command with run_in_background: true (Claude Code Bash) or is_background (Gemini), then read its result file when it ends;
  2. ${inner.length > 400 ? `${cli} wait-active --limit ${suggestLimit(med)} --summary -- sh -c '<the same command>'` : wrapCommand(inner, suggestLimit(med), cli)}
     (keeps going while it works, stops it when idle or at the hard cap, one result line).
Three measured runs under ${fmt(cfg.slowSeconds)} (for example under wait-active) and this label is allowed in the foreground again. Project exceptions: "allow" in .htim.json.`,
    };
}
export function decideAgentTool(input, cfg) {
    const prompt = typeof input["prompt"] === "string" ? input["prompt"] : "";
    if (!cfg.handoverAgentTool || hasHandoverBlock(prompt))
        return { allow: true, label: "Agent", mode: "fg" };
    return { allow: false, label: "Agent", mode: "fg", message: `holy-time-is-money: blocked a subagent prompt without the handover block (handoverAgentTool is on in .htim.json).\n${handoverFix(cliCommand(cfg))}` };
}
export function feedbackFor(label, mode, seconds, prior, cfg, diskWait = 0) {
    if (mode !== "fg" && mode !== "wrapped")
        return undefined;
    if (seconds < Math.max(cfg.minFeedbackSeconds, cfg.foregroundSeconds))
        return undefined;
    const real = isInlineLabel(label) ? [] : realRuns(prior);
    const med = median(real);
    const disk = diskWait >= 20 ? ` This machine waited for its disk ${Math.round(diskWait)}% of the last 5 minutes: look there first, and do not add parallel work.` : "";
    if (real.length >= 3 && seconds >= cfg.minFeedbackSeconds && seconds > cfg.factor * med) {
        return {
            message: `holy-time-is-money: "${label}" took ${fmt(seconds)}, ${(seconds / med).toFixed(1)}x its median ${fmt(med)} over ${real.length} ${real.length < prior.length ? "real runs" : "runs"}. Before running it again, find what changed: a cache that missed (look for hits=/misses=), a full rebuild where an incremental one would do, a whole suite where one test would do, or a lock/queue wait. Fix it or report it as SPEEDUP: ${label} ${fmt(seconds)} -> <fix>.${disk}`,
            speedup: "find what changed, fix, record before/after",
        };
    }
    if (mode === "fg" && seconds >= cfg.foregroundSeconds) {
        return {
            message: `holy-time-is-money: "${label}" held this session in the foreground for ${fmt(seconds)}. Run it in the background (run_in_background: true) or under \`${cliCommand(cfg)} wait-active --limit <dur> --summary -- <cmd>\`${isInlineLabel(label) ? "." : "; once its median says so, the PreToolUse hook blocks it in the foreground."}${disk}`,
            speedup: "background or wait-active; then make it faster",
        };
    }
    return undefined;
}
export function diskWait() {
    try {
        return Number(/^some .*avg300=([\d.]+)/m.exec(readFileSync("/proc/pressure/io", "utf8"))?.[1] ?? 0);
    }
    catch {
        return 0;
    }
}
const REUSE_MARKS = ["\\breused=(?!(?:0|[Nn]o|[Ff]alse|[Nn]one)\\s*$)\\S+\\s*$", "^BUNDLE-SKIP\\b"];
export function saysReused(response, cfg) {
    const r = response;
    const text = typeof r === "string" ? r : r && typeof r === "object" ? [r["stdout"], r["output"], r["stderr"]].filter((x) => typeof x === "string").join("\n") : "";
    if (text.length === 0)
        return false;
    const res = [...REUSE_MARKS, ...cfg.reuseMarks].map((x) => new RegExp(x));
    return text.trimEnd().split("\n").slice(-20).some((l) => res.some((x) => x.test(l)));
}
const holdsSession = (s) => s.mode === "fg" && (SHELL_TOOLS.has(s.tool) || s.tool === "guard");
export function topWastes(steps, opts = {}) {
    const since = (opts.now ?? Date.now()) - (opts.days ?? 14) * 86400_000;
    const by = new Map();
    for (const s of steps) {
        if (s.at < since || (opts.excludeSession && s.session === opts.excludeSession))
            continue;
        const e = by.get(s.label) ?? { xs: [], fg: 0, blocked: 0 };
        if (s.status === "blocked")
            e.blocked++;
        else if (isMeasured(s) && s.seconds >= 5) {
            e.xs.push(s.seconds);
            if (holdsSession(s))
                e.fg++;
        }
        else
            continue;
        by.set(s.label, e);
    }
    const out = [];
    for (const [label, e] of by) {
        const total = e.xs.reduce((a, b) => a + b, 0);
        if (total === 0)
            continue;
        out.push({ label, runs: e.xs.length, total, median: median(realRuns(e.xs)), foreground: e.fg, blocked: e.blocked });
    }
    return out.sort((a, b) => b.total - a.total || b.blocked - a.blocked).slice(0, opts.limit ?? 3);
}
export function fmtWaste(w, i) {
    const parts = [`${i + 1}. ${w.label}: ${w.runs} run${w.runs === 1 ? "" : "s"}, ${fmt(w.total)} total, median ${fmt(w.median)}`];
    if (w.foreground > 0)
        parts.push(`${w.foreground} in the foreground (run in background / wait-active)`);
    if (w.blocked > 0)
        parts.push(`${w.blocked} blocked`);
    return parts.join(", ");
}
export function readSpeedups(path) {
    let text = "";
    try {
        text = readFileSync(path, "utf8");
    }
    catch {
        return [];
    }
    const out = [];
    for (const line of text.split("\n")) {
        if (line.length === 0 || line.startsWith("#"))
            continue;
        const f = line.split("\t");
        if (f.length < 4)
            continue;
        out.push({ id: Number(f[0]), at: Date.parse(f[1]), status: f[2], text: f.slice(3).join(" ") });
    }
    const by = new Map();
    for (const s of out)
        by.set(s.id, { ...(by.get(s.id) ?? s), status: s.status, text: s.text || (by.get(s.id)?.text ?? "") });
    return [...by.values()].sort((a, b) => a.id - b.id);
}
export function addSpeedup(path, text, now = Date.now()) {
    const all = readSpeedups(path);
    const clean = text.replace(/[\t\n\r]+/g, " ").trim();
    const dup = all.find((s) => s.status === "open" && s.text === clean);
    if (dup)
        return dup;
    const id = all.reduce((m, s) => Math.max(m, s.id), 0) + 1;
    mkdirSync(dirname(path), { recursive: true });
    const line = `${id}\t${new Date(now).toISOString()}\topen\t${clean}\n`;
    appendFileSync(path, existsSync(path) ? line : "# id\ttime\tstatus\ttext\n" + line);
    return { id, at: now, status: "open", text: clean };
}
export function closeSpeedup(path, id, note = "", now = Date.now()) {
    const s = readSpeedups(path).find((x) => x.id === id);
    if (!s)
        return false;
    appendFileSync(path, `${id}\t${new Date(now).toISOString()}\tdone\t${s.text}${note ? ` [done: ${note.replace(/[\t\n\r]+/g, " ")}]` : ""}\n`);
    return true;
}
const AUTO_PREFIX = "[auto] ";
const LEGACY_AUTO = /-> (find what changed, fix, record before\/after|background or wait-active; then make it faster)$/;
export const AUTO_DAILY_SECONDS = 30 * 60;
export const isAutoSpeedup = (s) => s.text.startsWith(AUTO_PREFIX) || LEGACY_AUTO.test(s.text.replace(/ \[done: [^\]]*\]$/, ""));
export const speedupCost = (s) => Number(/cost=(\d+)s/.exec(s.text)?.[1] ?? 0);
export function upsertAutoSpeedup(path, label, steps, current, fix, cfg, now = Date.now()) {
    const since = now - 86400_000;
    const slow = steps.filter((x) => x.label === label && x.at >= since && isMeasured(x) && x.seconds >= cfg.minFeedbackSeconds && x.mode !== "bg").map((x) => x.seconds);
    slow.push(current);
    const total = slow.reduce((a, b) => a + b, 0);
    if (total < AUTO_DAILY_SECONDS)
        return undefined;
    const text = `${AUTO_PREFIX}${label}: ${slow.length}x slow, cost=${Math.round(total)}s (${fmt(total)}) today -> ${fix}`.replace(/[\t\n\r]+/g, " ");
    const all = readSpeedups(path);
    const have = all.find((x) => x.status === "open" && x.text.startsWith(`${AUTO_PREFIX}${label}: `));
    mkdirSync(dirname(path), { recursive: true });
    if (have) {
        appendFileSync(path, `${have.id}\t${new Date(now).toISOString()}\topen\t${text}\n`);
        return { ...have, text };
    }
    return addSpeedup(path, text, now);
}
const BULK_NOTE = " [done: bulk-close auto]";
export function bulkCloseAuto(path, now = Date.now()) {
    const open = readSpeedups(path).filter((x) => x.status === "open" && isAutoSpeedup(x));
    if (open.length === 0)
        return 0;
    const at = new Date(now).toISOString();
    appendFileSync(path, open.map((x) => `${x.id}\t${at}\tdone\t${x.text}${BULK_NOTE}\n`).join(""));
    return open.length;
}
export function reopenAuto(path, now = Date.now()) {
    const done = readSpeedups(path).filter((x) => x.status === "done" && x.text.endsWith(BULK_NOTE));
    if (done.length === 0)
        return 0;
    const at = new Date(now).toISOString();
    appendFileSync(path, done.map((x) => `${x.id}\t${at}\topen\t${x.text.slice(0, -BULK_NOTE.length)}\n`).join(""));
    return done.length;
}
export function rankedOpen(path) {
    const open = readSpeedups(path).filter((x) => x.status === "open");
    const manual = open.filter((x) => !isAutoSpeedup(x)).reverse();
    const auto = open.filter(isAutoSpeedup).sort((a, b) => speedupCost(b) - speedupCost(a) || b.id - a.id);
    return { manual, auto, shown: [...manual, ...auto] };
}
export const IDLE_RULE = "Every resource is used unless not needed; not needed requires `htim idle reason`.";
export const RULES = [
    "Slow steps (builds, test suites, clones, worktree add, deploys, anything measured slow) never run in the foreground: run_in_background, or `htim wait-active --limit <dur> --summary -- <cmd>`. A hook blocks them otherwise.",
    "Before rerunning anything long, say what changed since its last result. Nothing changed: reuse the result.",
    "One failing test first, with the single-test filter, until green. Then the full suite once.",
    "No fixed timeouts and no blind sleeps around long work; wait on the process or a state file (`wait-file`).",
    "Logs go to files; read the exit code and the last lines, not the whole log.",
    "A step that is still running is not a failure: keep waiting while it is active, report its real result.",
    "Report a slow loop as `SPEEDUP: <where> <cost now> -> <fix>`; record it with `htim speedup add \"...\"`.",
    "Every handover prompt carries the block from `htim handover`; agent launches without it are blocked.",
    IDLE_RULE,
];
export function pathsFor(project) {
    const steps = process.env["HTIM_STEPS"] ?? join(project, ".htim", "steps.tsv");
    return {
        project,
        steps,
        speedups: process.env["HTIM_SPEEDUPS"] ?? join(project, ".htim", "speedups.tsv"),
        runDir: join(dirname(steps), "run"),
        errors: join(dirname(steps), "hook-errors.log"),
    };
}
export function sessionBlock(p, excludeSession) {
    const wastes = topWastes(readSteps(p.steps), { excludeSession });
    const r = rankedOpen(p.speedups);
    const lines = [
        "## Wall time (htim hooks): slow steps (build, tests, clone, deploy) go in the background or `htim wait-active --limit <dur> --summary -- <cmd>`; a hook blocks them in the foreground. Nothing changed = reuse the result; one failing test first; no fixed timeouts or blind sleeps; logs to files.",
        `Report slow loops with \`htim speedup add "<where> <cost> -> <fix>"\`; handovers carry \`htim handover\`. ${IDLE_RULE}`,
        `Top wastes (14 d, earlier sessions): ${wastes.length === 0 ? "none measured yet" : wastes.map((w, i) => fmtWaste(w, i)).join("; ")}`,
        `Open speedups: ${r.manual.length} manual, ${r.auto.length} auto (htim speedup list).`,
    ];
    const top = r.shown.slice(0, 3).map((s) => `#${s.id} ${clip(s.text, 100)}`);
    if (top.length > 0)
        lines.push(`Top: ${top.join(" | ")}`);
    return lines.join("\n");
}
export const HANDOVER_RULES = [
    "Slow steps (build, tests, clone, deploy) never run in the foreground: run_in_background or `htim wait-active --limit <dur> --summary -- <cmd>`; a hook blocks them.",
    "Nothing changed since the last result: reuse it. One failing test first (filter), then the full suite once.",
    "No fixed timeouts or blind sleeps: wait on the process or `wait-file`. A running step is not a failure.",
    "Logs to files; read exit code and last lines. Report slow loops as `SPEEDUP: <where> <cost> -> <fix>`.",
    "Every handover prompt carries the block from `htim handover`.",
];
const clip = (t, n) => (t.length > n ? t.slice(0, n - 1) + "…" : t);
export function handoverBlock(p, idle = []) {
    const wastes = topWastes(readSteps(p.steps), { days: 14 }).slice(0, 3);
    const r = rankedOpen(p.speedups);
    const open = r.shown;
    const lines = [
        HANDOVER_START,
        "## Wall time: carried over (holy-time-is-money)",
        "",
        "### Rules",
        ...HANDOVER_RULES.map((r) => `- ${r}`),
        "",
        "### Measured top wastes",
        ...(wastes.length === 0 ? ["- none measured yet"] : wastes.map((w, i) => clip(fmtWaste(w, i), 110))),
        "",
        "### Open speedups",
        ...(open.length === 0 ? ["- none open"] : [`- ${r.manual.length} open manual (htim speedup list); top 10 by cost:`, ...open.slice(0, 10).map((s) => `- #${s.id} ${clip(s.text, 90)}`)]),
        "",
        "### Idle resources",
        `- ${IDLE_RULE}`,
        ...idle.map((l) => clip(l, 110)),
        HANDOVER_END,
    ];
    return lines.join("\n") + "\n";
}
export function normalizeEvent(name) {
    switch ((name ?? "").toLowerCase().replace(/[-_]/g, "")) {
        case "pretooluse":
        case "beforetool":
        case "pre":
            return "pre";
        case "posttooluse":
        case "aftertool":
        case "post":
            return "post";
        case "posttoolusefailure":
        case "postfailure":
            return "post-failure";
        case "sessionstart":
            return "session-start";
        case "userpromptsubmit":
        case "beforeagent":
        case "prompt":
            return "prompt";
        default:
            return undefined;
    }
}
const SHELL_TOOLS = new Set(["Bash", "run_shell_command", "shell", "exec_command"]);
function projectDir(input) {
    return process.env["CLAUDE_PROJECT_DIR"] ?? process.env["GEMINI_PROJECT_DIR"] ?? (typeof input["cwd"] === "string" ? input["cwd"] : process.cwd());
}
function eventName(ev, input) {
    if (typeof input["hook_event_name"] === "string")
        return input["hook_event_name"];
    return { pre: "PreToolUse", post: "PostToolUse", "post-failure": "PostToolUseFailure", "session-start": "SessionStart", prompt: "UserPromptSubmit" }[ev];
}
function context(ev, input, text) {
    return JSON.stringify({ hookSpecificOutput: { hookEventName: eventName(ev, input), additionalContext: text } });
}
function startFile(p, id) {
    return join(p.runDir, id.replace(/[^\w.-]/g, "_"));
}
export function runHook(ev, input, now = Date.now()) {
    const p = pathsFor(projectDir(input));
    const cfg = loadConfig(p.project);
    const session = typeof input["session_id"] === "string" ? input["session_id"] : "-";
    const tool = typeof input["tool_name"] === "string" ? input["tool_name"] : "-";
    const ti = (input["tool_input"] ?? {});
    const toolUseId = typeof input["tool_use_id"] === "string" ? input["tool_use_id"] : "";
    const command = typeof ti["command"] === "string" ? ti["command"] : "";
    const cwd = typeof input["cwd"] === "string" ? input["cwd"] : p.project;
    const ok = { code: 0, stdout: "", stderr: "" };
    if (ev === "pre") {
        let d;
        if (SHELL_TOOLS.has(tool) && command)
            d = decideShell(command, ti, readSteps(p.steps), cfg, cwd);
        else if (tool === "Agent" || tool === "Task")
            d = decideAgentTool(ti, cfg);
        if (d && !d.allow) {
            appendStep(p.steps, { at: now, session, tool, label: d.label, seconds: 0, mode: d.mode, status: "blocked" });
            return { code: 2, stdout: "", stderr: d.message ?? "blocked" };
        }
        if (toolUseId) {
            mkdirSync(p.runDir, { recursive: true });
            writeFileSync(startFile(p, toolUseId), JSON.stringify({ at: now, label: d?.label, mode: d?.mode }));
        }
        return ok;
    }
    if (ev === "post" || ev === "post-failure") {
        let seconds;
        let start = {};
        if (typeof input["duration_ms"] === "number")
            seconds = input["duration_ms"] / 1000;
        if (toolUseId) {
            const f = startFile(p, toolUseId);
            try {
                const v = JSON.parse(readFileSync(f, "utf8"));
                start = typeof v === "number" ? { at: v } : v;
                if (seconds === undefined && start.at !== undefined)
                    seconds = (now - start.at) / 1000;
                unlinkSync(f);
            }
            catch {
            }
        }
        if (seconds === undefined || !Number.isFinite(seconds))
            return ok;
        const isShell = SHELL_TOOLS.has(tool) && command.length > 0;
        const plain = throughWrappers(command, cfg.transparentWrappers);
        const label = isShell ? (start.label ?? labelFor(command, cfg)) : tool;
        const mode = isShell ? (start.mode ?? (isBackground(plain, ti, cfg) ? "bg" : isWrapped(plain) ? "wrapped" : "fg")) : "tool";
        const reused = isShell && ev === "post" && saysReused(input["tool_response"], cfg);
        const steps = readSteps(p.steps);
        const prior = history(steps, label);
        appendStep(p.steps, { at: now, session, tool, label, seconds, mode, status: reused ? "reused" : ev === "post" ? "ok" : "fail" });
        if (reused)
            return ok;
        const allowed = isShell && cfg.allow.some((a) => new RegExp(a).test(command));
        const fb = feedbackFor(label, allowed && mode === "fg" ? "allowed" : mode, seconds, prior, cfg, seconds >= cfg.foregroundSeconds ? diskWait() : 0);
        if (!fb)
            return ok;
        upsertAutoSpeedup(p.speedups, label, steps, seconds, fb.speedup, cfg, now);
        const evName = eventName(ev, input);
        return { code: 0, stdout: JSON.stringify({ decision: "block", reason: fb.message, hookSpecificOutput: { hookEventName: evName, additionalContext: fb.message } }), stderr: "" };
    }
    if (ev === "session-start") {
        try {
            for (const f of readdirSync(p.runDir)) {
                const full = join(p.runDir, f);
                if (now - statSync(full).mtimeMs > 86400_000)
                    unlinkSync(full);
            }
        }
        catch {
        }
        const source = typeof input["source"] === "string" ? input["source"] : "startup";
        const block = sessionBlock(p, session);
        appendStep(p.steps, { at: now, session, tool: "-", label: "session-start", seconds: 0, mode: "meta", status: source });
        return { code: 0, stdout: context(ev, input, block), stderr: "" };
    }
    const mark = startFile(p, `prompt-${session}`);
    if (existsSync(mark))
        return ok;
    try {
        mkdirSync(p.runDir, { recursive: true });
        writeFileSync(mark, String(now));
    }
    catch {
    }
    const w = topWastes(readSteps(p.steps), { limit: 1 })[0];
    const line = `[holy-time-is-money] slow steps run in background or under wait-active (foreground is blocked); handover prompts carry \`${cliCommand(cfg)} handover\`.${w ? ` Top waste: ${w.label} ${fmt(w.total)}.` : ""}`;
    return { code: 0, stdout: context(ev, input, line), stderr: "" };
}
export function readStdin() {
    try {
        return readFileSync(0, "utf8");
    }
    catch {
        return "";
    }
}
export function hookMain(argv, stdin) {
    let input = {};
    try {
        input = stdin.trim().length > 0 ? JSON.parse(stdin) : {};
    }
    catch {
        input = {};
    }
    const ev = normalizeEvent(argv[0]) ?? normalizeEvent(typeof input["hook_event_name"] === "string" ? input["hook_event_name"] : undefined);
    if (!ev)
        return { code: 0, stdout: "", stderr: "" };
    try {
        return runHook(ev, input);
    }
    catch (e) {
        try {
            const p = pathsFor(projectDir(input));
            mkdirSync(dirname(p.errors), { recursive: true });
            appendFileSync(p.errors, `${new Date().toISOString()}\t${ev}\t${e instanceof Error ? e.message : String(e)}\n`);
        }
        catch {
        }
        return { code: 0, stdout: "", stderr: "" };
    }
}
function isMain() {
    try {
        return process.argv[1] !== undefined && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url));
    }
    catch {
        return false;
    }
}
if (isMain()) {
    const r = hookMain(process.argv.slice(2), readStdin());
    if (r.stdout)
        process.stdout.write(r.stdout + "\n");
    if (r.stderr)
        process.stderr.write(r.stderr + "\n");
    process.exitCode = r.code;
}
