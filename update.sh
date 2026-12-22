#!/bin/sh
# Deploys the latest commit of the current branch, only if its CI passed on GitHub.
# If the new version does not become healthy, the previous one is rebuilt.
set -eu

healthy() {
    for _ in $(seq 1 30); do
        state=$(docker inspect -f '{{.State.Health.Status}}' igpsport-mcp 2>/dev/null || true)
        [ "$state" = healthy ] && return 0
        sleep 5
    done
    return 1
}

ci_passed() {  # $1 = owner/name, $2 = commit
    runs=$(curl -fsS -m 30 -H 'Accept: application/vnd.github+json' \
        "https://api.github.com/repos/$1/actions/runs?head_sha=$2") || return 1
    echo "$runs" | grep -q '"conclusion": *"success"' &&
        ! echo "$runs" | grep -Eq '"conclusion": *(null|"(failure|cancelled|timed_out)")'
}

main() {
    cd "$(dirname "$0")"
    branch=$(git rev-parse --abbrev-ref HEAD)
    git fetch -q origin "$branch"
    current=$(git rev-parse HEAD)
    target=$(git rev-parse "origin/$branch")
    [ "$current" = "$target" ] && return 0
    [ "$(cat .git/igpsport-failed 2>/dev/null || true)" = "$target" ] && return 0

    repo=$(git remote get-url origin | sed -E 's#^.*github\.com[:/]##; s#\.git$##')
    if ! ci_passed "$repo" "$target"; then
        echo "Waiting: CI has not passed for $target."
        return 0
    fi

    git merge -q --ff-only "$target"
    if docker compose up -d --build && healthy; then
        docker image prune -f --filter label=org.opencontainers.image.title=igpsport-mcp >/dev/null
        echo "Updated to $target."
    else
        echo "Update to $target failed: going back to $current." >&2
        echo "$target" > .git/igpsport-failed
        git reset -q --hard "$current"
        docker compose up -d --build
        return 1
    fi
}

main "$@"
