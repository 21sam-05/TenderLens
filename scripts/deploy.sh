
#!/usr/bin/env bash

set -Eeuo pipefail

cd /home/ubuntu/TenderLens

REGISTRY="248124046191.dkr.ecr.ap-south-1.amazonaws.com"
REGION="ap-south-1"
NEW_TAG="${1:?Image tag is required}"

# Validate image tag
if [[ ! "$NEW_TAG" =~ ^[a-f0-9]{40}-[0-9]+-[0-9]+$ ]]; then
    echo "Invalid image tag"
    exit 1
fi

COMPOSE=(
    docker compose
    -f docker-compose.yaml
    -f docker-compose.ecr.yaml
)

# Prevent simultaneous deployments
exec 9>"$HOME/.tenderlens-deploy.lock"

flock -n 9 || {
    echo "Another deployment is already running"
    exit 1
}

echo "Starting deployment: $NEW_TAG"


# ==========================================
# RECORD CURRENT DEPLOYMENT VERSION
# ==========================================

CURRENT_IMAGE=$(docker inspect tenderlens-backend \
    --format '{{.Config.Image}}')

OLD_TAG="${CURRENT_IMAGE##*:}"

if [[ ! "$OLD_TAG" =~ ^[a-f0-9]{40}-[0-9]+-[0-9]+$ ]]; then
    echo "Current image is not a versioned ECR image"
    exit 1
fi

CURRENT_FRONTEND=$(docker inspect tenderlens-frontend \
    --format '{{.Config.Image}}')

if [[ "$CURRENT_FRONTEND" != "$REGISTRY/tenderlens/frontend:$OLD_TAG" ]]; then
    echo "Backend and frontend image versions do not match"
    exit 1
fi

export ECR_REGISTRY="$REGISTRY"

echo "Current version: $OLD_TAG"
echo "Target version: $NEW_TAG"


# ==========================================
# AUTHENTICATE WITH AMAZON ECR
# ==========================================

aws ecr get-login-password --region "$REGION" | \
    docker login \
        --username AWS \
        --password-stdin "$REGISTRY"

# Clean up ECR authentication on exit,
# whether deployment succeeds or fails.
trap 'docker logout "$REGISTRY" >/dev/null 2>&1 || true' EXIT


# ==========================================
# VERIFY PREVIOUS IMAGES FOR ROLLBACK
# ==========================================

export IMAGE_TAG="$OLD_TAG"

for service in backend frontend; do
    docker image inspect \
        "$REGISTRY/tenderlens/$service:$OLD_TAG" \
        >/dev/null
done


# ==========================================
# HEALTH CHECK FUNCTION
# ==========================================

health_check() {

    echo "Running frontend health check..."

    curl --fail --silent --show-error \
        --max-time 15 \
        --retry 5 \
        --retry-connrefused \
        --retry-delay 2 \
        http://127.0.0.1:5173/ >/dev/null || return 1

    echo "Running backend health check..."

    curl --fail --silent --show-error \
        --max-time 15 \
        --retry 5 \
        --retry-connrefused \
        --retry-delay 2 \
        http://127.0.0.1:5173/health/ >/dev/null || return 1

    echo "Running Django system checks..."

    "${COMPOSE[@]}" exec -T backend \
        python manage.py check || return 1

    echo "Checking pending database migrations..."

    "${COMPOSE[@]}" exec -T backend \
        python manage.py migrate --check || return 1

    echo "All health checks passed"

    return 0
}


# ==========================================
# ROLLBACK FUNCTION
# ==========================================

rollback() {

    echo "Deployment failed. Restoring $OLD_TAG"

    export IMAGE_TAG="$OLD_TAG"

    "${COMPOSE[@]}" up -d \
        --no-build \
        --pull never \
        --wait \
        --wait-timeout 180 \
        backend frontend || return 1

    "${COMPOSE[@]}" restart frontend || return 1

    health_check || return 1

    echo "Rollback completed successfully"
    echo "Restored version: $OLD_TAG"

    return 0
}


# ==========================================
# PERSIST SUCCESSFUL DEPLOYMENT VERSION
# ==========================================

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


# ==========================================
# DOWNLOAD NEW IMAGES
# ==========================================

export IMAGE_TAG="$NEW_TAG"

echo "Validating Docker Compose configuration..."

"${COMPOSE[@]}" config --quiet

echo "Pulling new images from Amazon ECR..."

"${COMPOSE[@]}" pull backend frontend


# ==========================================
# DEPLOY NEW VERSION
# ==========================================

echo "Deploying new application version..."

if "${COMPOSE[@]}" up -d \
    --no-build \
    --pull never \
    --wait \
    --wait-timeout 180 \
    backend frontend \
    && "${COMPOSE[@]}" restart frontend \
    && health_check \
    && persist_version
then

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