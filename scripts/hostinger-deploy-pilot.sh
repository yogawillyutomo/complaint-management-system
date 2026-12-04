#!/usr/bin/env bash
# Install a reviewed copy outside the repository as the forced SSH command.
# V1 pilot: only approved account-view / deployment-support paths.
set -Eeuo pipefail
umask 077

cmd=${SSH_ORIGINAL_COMMAND-}
deny() { printf '%s\n' CMS_DEPLOY_COMMAND_DENIED >&2; exit 126; }
stop() { printf 'STOP: %s\n' "$1" >&2; exit 1; }
if [[ "$cmd" == cms-deploy-probe ]]; then
    printf '%s\n' CMS_DEPLOY_PROBE_OK
    exit 0
fi
if [[ "$cmd" != cms-deploy-status && ! "$cmd" =~ ^cms-deploy\ ([0-9a-f]{40})$ ]]; then
    deny
fi
target=""
if [[ "$cmd" != cms-deploy-status ]]; then
    target="${BASH_REMATCH[1]}"
fi

app="$HOME/apps/cms-telkom"
web="$HOME/domains/cms-telkom.com/public_html"
[[ -d "$app/.git" && -d "$web" ]] || stop "Expected paths absent"
cd -P "$app"
[[ "$PWD" == "$app" ]] || stop "Unexpected physical source path"
[[ "$(cd -P "$web" && pwd -P)" == "$web" ]] || stop "Unexpected physical web path"
[[ "$(git symbolic-ref --short HEAD)" == main ]] || stop "Branch is not main"
[[ -z "$(git status --porcelain --untracked-files=all)" ]] || stop "Working tree not clean"
case "$(git remote get-url origin)" in
    https://github.com/yogawillyutomo/complaint-management-system|https://github.com/yogawillyutomo/complaint-management-system.git) ;;
    *) stop "Unexpected origin" ;;
esac
[[ -f .env && ! -L .env && -f vendor/autoload.php ]] || stop "Application runtime missing"
old="$(git rev-parse HEAD)"
asset_check() {
    cmp -s public/build/manifest.json "$web/build/manifest.json" &&
    cmp -s public/build/assets/app-CXYqtIqF.css "$web/build/assets/app-CXYqtIqF.css" &&
    cmp -s public/build/assets/app-BvRk9kiK.js "$web/build/assets/app-BvRk9kiK.js"
}
smoke() {
    local path code
    for path in /login /build/assets/app-CXYqtIqF.css /build/assets/app-BvRk9kiK.js /.env /.git/config /composer.json /vendor/autoload.php /storage/logs/laravel.log; do
        code="$(curl --silent --show-error --max-time 20 --output /dev/null --write-out '%{http_code}' "https://cms-telkom.com$path")" || return 1
        case "$path" in
            /login|/build/*) [[ "$code" == 200 ]] || return 1 ;;
            *) [[ "$code" == 403 || "$code" == 404 ]] || return 1 ;;
        esac
    done
}
if [[ "$cmd" == cms-deploy-status ]]; then
    asset_check || stop "Public assets differ"
    printf 'CMS_DEPLOY_STATUS_OK HEAD=%s\n' "$old"
    exit 0
fi

exec 9>"$HOME/.ssh/cms-telkom-deploy.lock"
flock -n 9 || stop "Another deployment holds the lock"
[[ -z "$(git status --porcelain --untracked-files=all)" && "$(git rev-parse HEAD)" == "$old" ]] || stop "Source changed during preflight"
git -c core.hooksPath=/dev/null fetch --no-tags origin refs/heads/main:refs/remotes/origin/main >/dev/null 2>&1 || stop "Fetch failed"
[[ "$(git rev-parse refs/remotes/origin/main)" == "$target" ]] || stop "Target is not current remote main"
git merge-base --is-ancestor "$old" "$target" || stop "Target is not a fast-forward"
asset_check || stop "Existing public assets differ"
smoke || stop "Baseline HTTP smoke failed"

# Fail closed on any changes outside the pilot, including dependency or migration changes.
changes="$(git diff --name-status --no-renames "$old" "$target")"
while IFS=$'\t' read -r status path; do
    [[ -n "$status" ]] || continue
    case "$status:$path" in
        M:resources/views/layouts/app.blade.php|M:resources/views/profile.blade.php|M:tests/Feature/ProfileTest.php|M:resources/views/livewire/profile/update-password-form.blade.php|M:tests/Feature/Auth/PasswordUpdateTest.php|M:scripts/hostinger-deploy-pilot.sh|A:scripts/hostinger-deploy-pilot.sh|A:.github/workflows/deploy-hostinger.yml|A:docs/deployment/HOSTINGER_PILOT.md) ;;
        *) stop "Changes outside pilot scope; manual release review required" ;;
    esac
    entry="$(git ls-tree "$target" -- "$path")"
    [[ "$entry" == "100644 blob "* ]] || stop "Unexpected file type or mode"
done <<< "$changes"
if [[ "$old" == "$target" ]]; then
    printf 'CMS_DEPLOY_ALREADY_CURRENT HEAD=%s\n' "$old"
    exit 0
fi

rollback_needed=1
cleanup() {
    local rc=$?
    trap - EXIT
    if (( rc != 0 && rollback_needed )); then
        if git -c core.hooksPath=/dev/null reset --keep "$old" >/dev/null 2>&1 &&
           php artisan view:cache >/dev/null 2>&1 &&
           [[ "$(git rev-parse HEAD)" == "$old" ]] &&
           asset_check && smoke; then
            printf 'CMS_DEPLOY_ROLLBACK_OK HEAD=%s\n' "$old" >&2
        else
            printf '%s\n' CMS_DEPLOY_ROLLBACK_FAILED_MANUAL_RECOVERY_REQUIRED >&2
        fi
    fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT HUP TERM
git -c core.hooksPath=/dev/null merge --ff-only "$target" >/dev/null 2>&1 || stop "Fast-forward failed"
php artisan view:cache >/dev/null 2>&1 || stop "Blade compilation failed"
[[ "$(git rev-parse HEAD)" == "$target" && -z "$(git status --porcelain --untracked-files=all)" ]] || stop "Source verification failed"
asset_check || stop "Public asset verification failed"
smoke || stop "Post-deploy HTTP smoke failed"
rollback_needed=0
printf 'CMS_DEPLOY_OK HEAD=%s\n' "$target"
