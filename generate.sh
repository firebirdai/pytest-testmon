#!/bin/sh
# Rebuilds testtorrent/nodes/models/ (the only node types) and testtorrent/swarm/wire/ (routes only)
# from the server's API document, with OpenAPI Generator.
#
# Deviation from OpenAPI Generator's documented use: two of its templates are overridden, one line in
# api_client.mustache (where it looks models up) and the imports in api.mustache. The reason: the
# generator only puts a client's models inside the client, and the node types have one definition,
# in testtorrent/nodes/models/, which the wire must use. Recheck both on every generator upgrade.
set -eu
cd "$(dirname "$0")"
spec="${TESTMON_SERVER:-$PWD/../testmon-server}/browser/openapi/openapi.json"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# The wire holds the run API only: the other routes of the document belong to earlier clients.
# Deviation, too: each `const` is rewritten to the one-value `enum` that means the same, because the
# generator drops `const` and then cannot tell the branches of a oneOf apart.
docker run --rm -i ghcr.io/jqlang/jq:1.7.1 '.paths |= with_entries(select(.key | startswith("/v2/runs")))
    | walk(if type == "object" and (.const | type) == "string" then .type = "string" | .enum = [.const] | del(.const) else . end)' \
    < "$spec" > "$work/openapi.json"

docker run --rm -v "$work":/work --entrypoint sh openapitools/openapi-generator-cli:v7.29.0 -euc '
    generate() {
        docker-entrypoint.sh generate -i /work/openapi.json -g python "$@" >>/work/log 2>&1 ||
            { cat /work/log; exit 1; }
    }
    generate -o /work/models --package-name testtorrent.nodes \
        --global-property models,supportingFiles=__init__.py,modelTests=false,modelDocs=false

    # The generator names a model package <package>.models and nests it inside its own client, so
    # two template lines point the wire at the one generated above.
    names=$(sed -n "s/^from testtorrent\.nodes\.models\.[a-z0-9_]* import \([A-Za-z0-9]*\)$/\1/p" \
        /work/models/testtorrent/nodes/models/__init__.py | paste -sd, -)
    docker-entrypoint.sh author template -g python -o /work/templates >>/work/log 2>&1
    mkdir /work/override
    sed "s/{{modelPackage}}/testtorrent.nodes.models/g" /work/templates/api_client.mustache \
        >/work/override/api_client.mustache
    sed -e "s/{{#imports}}/from uuid import UUID\nfrom testtorrent.nodes.models import $names/" -e "/{{import}}/d" \
        -e "/{{\/imports}}/d" /work/templates/api.mustache >/work/override/api.mustache

    generate -o /work/wire --package-name testtorrent.swarm.wire -t /work/override \
        --global-property apis,supportingFiles,apiTests=false,apiDocs=false
'

rm -rf testtorrent/nodes/models testtorrent/swarm/wire
cp -R "$work/models/testtorrent/nodes/models" testtorrent/nodes/models
cp -R "$work/wire/testtorrent/swarm/wire" testtorrent/swarm/wire
# The empty model package the wire run writes beside its routes is not part of the wire.
rm -rf testtorrent/swarm/wire/models
