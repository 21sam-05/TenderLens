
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

# Prevent simultaneous deployments
exec 9>"$HOME/.tenderlens-deploy.lock"
flock -n 9 || {
    echo "Another deployment is already running"
    exit 1
}

echo "Starting deployment: $NEW_TAG"

# Record the currently running version
CURRENT_IMAGE=$(docker inspect tenderlens-backend \
    --format '{{.Config.Image}}')

OLD_TAG="${CURRENT_IMAGE##*:}"

if [[ ! "$OLD_TAG" =~ ^[a-f0-9]{40}-[0-9]+-[0-9]+$ ]]; then
    echo "Current image is not a versioned ECR image"
    exit 1
fi

export ECR_REGISTRY="$REGISTRY"

echo "Current version: $OLD_TAG"
echo "Target version: $NEW_TAG"

# Authenticate with ECR using EC2 IAM role
aws ecr get-login-password --region "$REGION" | \
    docker login --username AWS --password-stdin "$REGISTRY"

# Preserve previous images
export IMAGE_TAG="$OLD_TAG"

for service in backend frontend; do
    docker image inspect \
        "$REGISTRY/tenderlens/$service:$OLD_TAG" \
        >/dev/null
done

health_check() {
    curl --fail --silent --show-error \
        --max-time 15 \
        http://127.0.0.1:5173/ >/dev/null

    curl --fail --silent --show-error \
        --max-time 15 \
        http://127.0.0.1:5173/health/ >/dev/null

    "${COMPOSE[@]}" exec -T backend \
        python manage.py check

    "${COMPOSE[@]}" exec -T backend \
        python manage.py migrate --check
}

rollback() {
    echo "Deployment failed. Restoring $OLD_TAG"

    export IMAGE_TAG="$OLD_TAG"

    "${COMPOSE[@]}" up -d \
        --no-build \
        --pull never \
        --wait \
        --wait-timeout 180 \
        backend frontend

    "${COMPOSE[@]}" restart frontend

    health_check

    echo "Rollback completed successfully"
}

# Download the new images before replacing containers
export IMAGE_TAG="$NEW_TAG"

"${COMPOSE[@]}" config --quiet

"${COMPOSE[@]}" pull backend frontend

# Deploy the new version
if "${COMPOSE[@]}" up -d \
    --no-build \
    --pull never \
    --wait \
    --wait-timeout 180 \
    backend frontend \
    && "${COMPOSE[@]}" restart frontend \
    && health_check
then
    # Persist the successful deployment version
    sed -i '/^IMAGE_TAG=/d' .env
    printf '\nIMAGE_TAG=%s\n' "$NEW_TAG" >> .env

    echo "DEPLOYMENT SUCCESSFUL"
    echo "Active version: $NEW_TAG"
else
    rollback || {
        echo "ROLLBACK FAILED: Manual intervention required"
        exit 2
    }

    exit 1
fi

docker logout "$REGISTRY"
