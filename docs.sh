#!/usr/bin/env bash
# Builds the documentation into ./site from src/, tests/ and docs/.
set -euo pipefail
cd "$(dirname "$0")"
D=$PWD/docs/design
OUT=$PWD/site
VENV=${DOCS_VENV:-${TMPDIR:-/tmp}/testtorrent-docs-venv}
MD=$(mktemp -d "${TMPDIR:-/tmp}/client-docs.XXXXXX")
trap 'rm -rf "$MD"' EXIT
export PYTHONDONTWRITEBYTECODE=1
[ -x "$VENV/bin/python" ] || uv venv -q --python 3.12 "$VENV"
VIRTUAL_ENV=$VENV uv pip install -q pdoc==16.0.0 -r pyproject.toml
rm -rf "$OUT"
mkdir -p "$OUT/tests" "$OUT/reference"

# The API pages, from the docstrings. proof is generated, so only its front is shown.
PYTHONPATH=src "$VENV/bin/pdoc" -o "$OUT/reference" testtorrent '!testtorrent\.proof\.'

# Start page, with the output of a real run against an address where nothing listens.
mkdir "$MD/demo"
printf 'def test_one():\n    assert 1 + 1 == 2\n\n\ndef test_two():\n    assert "a".upper() == "A"\n' >"$MD/demo/test_demo.py"
{
  cat docs/start.md
  (cd "$MD/demo" && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH="$OLDPWD/src" TESTTORRENT_STORE=http://127.0.0.1:1 TESTTORRENT_JOB=docs \
    "$VENV/bin/python" -m pytest -q -p testtorrent.schedule.plugin -p no:cacheprovider) | sed -n '/^testtorrent: job=/p; / testtorrent /,$p'
  printf '```\n'
} >"$MD/index.md"
rm -rf "$MD/demo"

# Unit list: each module's opening sentence and its public functions, read from the source.
{
  printf '# Units\n\n[Start](index.html). Each unit links to its generated page.\n\n'
  printf '| Unit | What it is for | Public functions and methods |\n|---|---|---|\n'
  for f in src/testtorrent/{__init__,job,selection_testmon}.py src/testtorrent/schedule/{__init__,plugin,worker,controller,decision,file_proof,records,store,settings}.py \
    src/testtorrent/environment/{__init__,core}.py src/testtorrent/proof/__init__.py; do
    mod=${f#src/}; mod=${mod%.py}; mod=${mod%/__init__}
    sentence=$(sed -n '1{s/^"""//;s/"""$//;p;}' "$f")
    [ -n "$sentence" ] && [ "$sentence" != "$(sed -n 1p "$f")" ] || { echo "no opening docstring: $f" >&2; exit 1; }
    page=reference/$mod.html
    [ "$mod" != testtorrent/environment/core ] || page=reference/testtorrent/environment.html  # pdoc shows core on its package
    funcs=
    if [ "$mod" != testtorrent/proof ]; then
      funcs=$(awk -v p="$page" '/^class /{split($2,a,/[(:]/); c=a[1]"."; next}
        /^def [a-z]/{c=""; split($2,a,"("); printf "[%s](%s#%s) ", a[1], p, a[1]}
        /^    def [a-z]/ && c!=""{split($2,a,"("); printf "[%s%s](%s#%s%s) ", c, a[1], p, c, a[1]}' "$f")
    fi
    printf '| [%s](%s) | %s | %s |\n' "${mod//\//.}" "$page" "${sentence//|/\\|}" "${funcs:--}"
  done
} >"$MD/units.md"

# Design pages: the design documents' own words, cut by heading. An empty cut stops the build.
body() { # PAGE WHAT, text on stdin
  local text; text=$(cat)
  grep -qvE '^(#|[[:space:]]*$)' <<<"$text" || { echo "EMPTY CUT on page $1.html: $2" >&2; exit 1; }
  printf '%s\n\n' "$text"
}
section() { # PAGE FILE START: from the line matching START up to the next "## " heading
  awk -v start="$3" '!on && $0 ~ start {on=1; print; next} on && /^## /{exit} on' "$2" | body "$1" "'$3' in ${2#"$PWD/"}"
}
{ cat docs/proof.md; for n in 1 2 3 4 5; do section proof "$D/model.md" "^## $n[.]"; done; } >"$MD/proof.md"
{ cat docs/split.md; sed 1d "$D/swarm.md" | body split "all of docs/design/swarm.md"; } >"$MD/split.md"
{ cat docs/claims.md; for h in '^Status:' '^## The same logic' '^## Known solution' '^## The rule' '^## Grader' '^## Not doing'; do
    section claims "$D/claims.md" "$h"; done | sed 's/ (see the open decision)//'; } >"$MD/claims.md"
{ cat docs/collection.md; for h in '^Known solution' '^## Mapping' '^## What a job does' '^## Layers' '^## Accepted limits'; do
    section collection "$D/collection.md" "$h"; done; } >"$MD/collection.md"

cp "$D/roles.md" "$MD/roles.md"
cp docs/where-to-change.md "$MD/where-to-change.md"
cp docs/limits.md "$MD/limits.md"

# Test sources as pages, with an anchor on each test.
for f in tests/schedule/test_*.py tests/proof/test_*.py tests/environment/test_*.py; do
  n=$(basename "$f" .py)
  {
    printf '<!doctype html><meta charset="utf-8"><title>%s</title><p><a href="../index.html">Start</a> · %s</p><pre>\n' "$n" "$f"
    # A test module's docstring may state a sentence range by hand; the page drops it, as it goes stale.
    sed 's/Sentences [BC][0-9]* to [BC][0-9]*/Sentences/; s/&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g' "$f" |
      awk '/^def test_/{split($2,a,"("); name=a[1]; split(name,p,"_"); short=p[1]"_"p[2]
        if (!(short in seen)) {printf "<span id=\"%s\"></span>", short; seen[short]=1}
        if (name!=short) printf "<span id=\"%s\"></span>", name} {print}'
    printf '</pre>\n'
  } >"$OUT/tests/$n.html"
done

# Sentences B, C, F, J, K, M, N and R, each with the tests named after it.
{
  printf '# Sentences and their tests\n\n[Start](index.html). A test belongs to a sentence by its name (`test_b4_...`). The link shows that the test exists, not that it passed in this build.\n'
  for set in "B:swarm.md:swarm" "C:collection.md:collection" "F:collection.md:collection" "K:claims.md:claims" "M:memory.md:memory" "N:processes.md:processes" "J:arguments.md:arguments" "R:roles.md:roles"; do
    IFS=: read -r letter file _ <<<"$set"
    last=$(grep -oE "^(- )?$letter[0-9]+" "$D/$file" | sed 's/^- //' | tail -1)
    printf '\n## %s1 to %s, from `docs/design/%s`\n\n| # | Sentence | Test |\n|---|---|---|\n' "$letter" "$last" "$file"
    grep -E "^(- )?$letter[0-9]+\. " "$D/$file" | sed 's/^- //' | while IFS= read -r line; do
      id=${line%%.*}; text=${line#*. }; low=$(printf '%s' "$id" | tr 'BCFJKMNR' 'bcfjkmnr')
      links=
      while IFS=: read -r test_file test_name; do
        [ -n "$test_file" ] || continue
        links+="[$test_name](tests/$(basename "$test_file" .py).html#$test_name)<br>"
      done < <(grep -HoE "^def test_([a-z][0-9]+_)*${low}_[a-z0-9_]+" tests/schedule/test_*.py | sed 's/:def /:/')
      printf '| %s | %s | %s |\n' "$id" "${text//|/\\|}" "${links:-**no test**}"
    done
  done
} >"$MD/sentences.md"

# Every sentence the design documents and pages list must have a row on the sentences page.
ids() { grep -oE "^[[:space:]*-]*$1[0-9]+[.):]" | grep -oE '[A-Z][0-9]+' || true; }
for doc in swarm collection claims; do
  listed=$(awk '/^## Sentences/{on=1; next} /^## /{on=0} on' "$D/$doc.md" | ids '[A-Z]')
  [ -n "$listed" ] || { echo "EMPTY CUT on page sentences.html: no sentences under '## Sentences' in docs/design/$doc.md" >&2; exit 1; }
  for id in $listed $(ids '[BC]' <"$MD/split.md") $(ids '[BC]' <"$MD/collection.md"); do
    grep -q "^| $id |" "$MD/sentences.md" || { echo "MISSING from page sentences.html: $id (listed in the design pages)" >&2; exit 1; }
  done
done

# Markdown to HTML with marked.
for page in "$MD"/*.md; do
  name=$(basename "$page" .md)
  {
    printf '<!doctype html><meta charset="utf-8"><title>%s</title>\n' "$(sed -n '1s/^# //p' "$page")"
    printf '<style>body{font:16px/1.5 system-ui;max-width:62em;margin:2em auto;padding:0 1em}pre{background:#f4f4f4;padding:.8em;overflow:auto}td,th{border:1px solid #ccc;padding:.4em;vertical-align:top}table{border-collapse:collapse}</style>\n'
    npx -y marked@18.4.5 --gfm -i "$page"
  } >"$OUT/$name.html"
done

# Every relative link must lead to a file, and every anchor to an id.
broken=0 links=0
while IFS= read -r page; do
  while IFS= read -r href; do
    case $href in http*|mailto:*|data:*|*'$'*|'') continue ;; esac  # $: a template inside pdoc's search script
    links=$((links + 1))
    file=${href%%#*} anchor=
    [[ $href == *#* ]] && anchor=${href#*#}
    target=$page
    [ -n "$file" ] && target=$(dirname "$page")/$file
    if [ ! -f "$target" ]; then echo "broken link: $page -> $href"; broken=$((broken + 1))
    elif [ -n "$anchor" ] && [[ $target == *.html ]] && ! grep -qF "id=\"$anchor\"" "$target"; then echo "broken anchor: $page -> $href"; broken=$((broken + 1)); fi
  done < <(grep -o 'href="[^"]*"' "$page" | cut -d'"' -f2)
done < <(find "$OUT" -name '*.html' | sort)
echo "links checked: $links, broken: $broken"
echo "site: $OUT/index.html"
[ "$broken" = 0 ]
