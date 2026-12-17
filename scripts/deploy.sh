
#!/usr/bin/env bash

set -Eeuo pipefail

cd /home/ubuntu/TenderLens

REGISTRY="248124046191.dkr.ecr.ap-south-1.amazonaws.com"
REGION="ap-south-1"

NEW_TAG="${1:?Image tag is required}"

if [[ ! "$NEW_TAG" =~ ^[a-f0-9]{40}-[0-9]+-[0-9]+$ ]]; then
    echo "Invalid image tag"
    exit 1
fi

COMPOSE=(
    docker compose
    -f docker-compose.yaml
    -f docker-compose.ecr.yaml
)

# Prevent concurrent deployments.
exec 9>"$HOME/.tenderlens-deploy.lock"

flock -n 9 || {
    echo "Another deployment is already running"
    exit 1
}

echo "Starting deployment: $NEW_TAG"

# Identify the currently running version.
CURRENT_IMAGE=$(docker inspect tenderlens-backend \
    --format '{{.Config.Image}}')

OLD_TAG="${CURRENT_IMAGE##*:}"

if [[ ! "$OLD_TAG" =~ ^[a-f0-9]{40}-[0-9]+-[0-9]+$ ]]; then
    echo "Current image is not a versioned ECR image"
    exit 1
fi

CURRENT_FRONTEND=$(docker inspect tenderlens-frontend \
    --format '{{.Config.Image}}')

if [[ "$CURRENT_IMAGE" != "$REGISTRY/tenderlens/backend:$OLD_TAG" ||
      "$CURRENT_FRONTEND" != "$REGISTRY/tenderlens/frontend:$OLD_TAG" ]]; then
    echo "Backend and frontend image versions do not match"
    exit 1
fi

export ECR_REGISTRY="$REGISTRY"

echo "Current version: $OLD_TAG"
echo "Target version: $NEW_TAG"

# Authenticate with Amazon ECR.
aws ecr get-login-password --region "$REGION" |
    docker login --username AWS --password-stdin "$REGISTRY"

trap 'docker logout "$REGISTRY" >/dev/null 2>&1 || true' EXIT

# Ensure previous images are available for rollback.
export IMAGE_TAG="$OLD_TAG"

for service in backend frontend; do
    docker image inspect \
        "$REGISTRY/tenderlens/$service:$OLD_TAG" >/dev/null
done


# ==================================================
# CONTAINER READINESS CHECK
# ==================================================

wait_for_container() {

    local container="$1"
    local status

    echo "Waiting for $container to become healthy..."

    for ((attempt=1; attempt<=30; attempt++)); do

        status=$(docker inspect \
            --format '{{.State.Health.Status}}' \
            "$container" 2>/dev/null) || status="unavailable"

        if [[ "$status" == "healthy" ]]; then
            echo "$container is healthy"
            return 0
        fi

        echo "Attempt $attempt/30: $status"

        sleep 2

    done

    echo "$container did not become healthy"

    return 1
}


# ==================================================
# HTTP READINESS CHECK
# ==================================================

wait_for_http() {

    local url="$1"
    local status

    echo "Checking HTTP endpoint: $url"

    for ((attempt=1; attempt<=12; attempt++)); do

        if status=$(curl \
            --silent \
            --show-error \
            --fail \
            --max-time 5 \
            --output /dev/null \
            --write-out '%{http_code}' \
            "$url") && [[ "$status" == "200" ]]; then

            echo "HTTP check passed: $url"
            return 0

        fi

        echo "HTTP attempt $attempt/12 failed"

        sleep 3

    done

    echo "HTTP health check failed: $url"

    return 1
}


# ==================================================
# APPLICATION HEALTH CHECKS
# ==================================================

health_check() {

    wait_for_container tenderlens-backend || return 1

    wait_for_container tenderlens-frontend || return 1

    echo "Running frontend health check..."

    wait_for_http \
        "http://127.0.0.1:5173/" || return 1

    echo "Running backend health check..."

    wait_for_http \
        "http://127.0.0.1:5173/health/" || return 1

    echo "Running Django system checks..."

    "${COMPOSE[@]}" exec -T backend \
        python manage.py check || return 1

    echo "Checking pending database migrations..."

    "${COMPOSE[@]}" exec -T backend \
        python manage.py migrate --check || return 1

    echo "All health checks passed"

    return 0
}


# ==================================================
# AUTOMATIC ROLLBACK
# ==================================================

rollback() {

    echo "Deployment failed. Restoring $OLD_TAG"

    export IMAGE_TAG="$OLD_TAG"

    "${COMPOSE[@]}" up \
        -d \
        --no-build \
        --pull never \
        --wait \
        --wait-timeout 180 \
        backend frontend || return 1

    # Refresh Nginx connections after backend recreation.
    "${COMPOSE[@]}" restart --no-deps frontend || return 1

    # Wait for readiness again after the restart.
    health_check || return 1

    echo "Rollback completed successfully"
    echo "Restored version: $OLD_TAG"

    return 0
}


# ==================================================
# PERSIST SUCCESSFUL DEPLOYMENT VERSION
# ==================================================

persist_version() {

    local temp_env

    temp_env=$(mktemp .env.tmp.XXXXXX) || return 1

    chmod 600 "$temp_env" || {
        rm -f "$temp_env"
        return 1
    }

    if ! sed '/^IMAGE_TAG=/d' .env > "$temp_env"; then
        rm -f "$temp_env"
        return 1
    fi

    if ! printf '\nIMAGE_TAG=%s\n' "$NEW_TAG" >> "$temp_env"; then
        rm -f "$temp_env"
        return 1
    fi

    if ! mv -f "$temp_env" .env; then
        rm -f "$temp_env"
        return 1
    fi

    return 0
}


# ==================================================
# DEPLOY NEW VERSION
# ==================================================

export IMAGE_TAG="$NEW_TAG"

echo "Validating Docker Compose configuration..."

"${COMPOSE[@]}" config --quiet

echo "Pulling new images from Amazon ECR..."

"${COMPOSE[@]}" pull backend frontend

echo "Deploying new application version..."

if "${COMPOSE[@]}" up \
    -d \
    --no-build \
    --pull never \
    --wait \
    --wait-timeout 180 \
    backend frontend &&

    "${COMPOSE[@]}" restart --no-deps frontend &&

    health_check &&

    persist_version; then

    echo "========================================"
    echo "DEPLOYMENT SUCCESSFUL"
    echo "Active version: $NEW_TAG"
    echo "========================================"

else

    echo "Deployment verification failed"

    rollback || {
        echo "ROLLBACK FAILED: Manual intervention required"
        exit 2
    }

    exit 1

fi

exit 0