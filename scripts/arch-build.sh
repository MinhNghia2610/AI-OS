#!/bin/bash
# AIOS Desktop Build Environment — Arch Linux Docker Container
#
# Sets up an Arch Linux container with all dependencies needed to
# compile the AIOS Wayland compositor (Rust + Smithay + wgpu).
#
# Usage:
#   ./scripts/arch-build.sh          # Start interactive build shell
#   ./scripts/arch-build.sh --build  # Build and exit
#   ./scripts/arch-build.sh --check  # Run cargo check and exit

set -euo pipefail

AIOS_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE_NAME="aios-arch-builder"
CONTAINER_NAME="aios-builder"

# Build the Docker image if it doesn't exist
if ! docker image inspect "$IMAGE_NAME" &>/dev/null; then
    echo "==> Building AIOS Arch builder image..."
    docker build \
        --platform linux/amd64 \
        -t "$IMAGE_NAME" \
        -f - "$AIOS_ROOT" <<'DOCKERFILE'
FROM archlinux:latest

# Install system dependencies for Rust + Wayland + GPU
RUN pacman -Syu --noconfirm && \
    pacman -S --noconfirm \
        base-devel \
        git \
        curl \
        wget \
        rustup \
        clang \
        lld \
        cmake \
        mesa \
        libglvnd \
        vulkan-icd-loader \
        vulkan-tools \
        vulkan-headers \
        libxkbcommon \
        libxkbcommon-x11 \
        wayland \
        wayland-protocols \
        egl-wayland \
        libinput \
        udev \
        libdrm \
        pkg-config \
        python \
        python-pip \
        sudo \
    && rustup default stable 2>/dev/null || true \
    && pacman -Scc --noconfirm

# Ensure rust is available
RUN if ! command -v rustc &>/dev/null; then \
        curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y; \
    fi

ENV PATH="/root/.cargo/bin:${PATH}"
WORKDIR /aios

CMD ["/bin/bash"]
DOCKERFILE
    echo "==> Image built successfully"
fi

# Parse action
ACTION="${1:-shell}"

case "$ACTION" in
    shell)
        echo "==> Starting interactive build shell..."
        docker run --rm -it \
            --platform linux/amd64 \
            --name "$CONTAINER_NAME" \
            -v "$AIOS_ROOT:/aios" \
            -v "$AIOS_ROOT/desktop:/aios/desktop" \
            -w /aios \
            "$IMAGE_NAME" \
            /bin/bash -c '
                source "$HOME/.cargo/env" 2>/dev/null || true
                echo "=== AIOS Build Environment ==="
                echo "Rust: $(rustc --version 2>/dev/null || echo not installed)"
                echo "Cargo: $(cargo --version 2>/dev/null || echo not installed)"
                echo ""
                echo "To build: cd /aios/desktop && cargo build"
                echo "To check: cd /aios/desktop && cargo check"
                echo ""
                exec /bin/bash
            '
        ;;
    build)
        echo "==> Building AIOS Desktop compositor..."
        docker run --rm -t \
            --platform linux/amd64 \
            --name "$CONTAINER_NAME" \
            -v "$AIOS_ROOT:/aios" \
            -w /aios/desktop \
            "$IMAGE_NAME" \
            /bin/bash -c '
                source "$HOME/.cargo/env" 2>/dev/null || true
                echo "Building..."
                cargo build 2>&1
            '
        ;;
    check)
        echo "==> Running cargo check..."
        docker run --rm -t \
            --platform linux/amd64 \
            --name "$CONTAINER_NAME" \
            -v "$AIOS_ROOT:/aios" \
            -w /aios/desktop \
            "$IMAGE_NAME" \
            /bin/bash -c '
                source "$HOME/.cargo/env" 2>/dev/null || true
                echo "Running cargo check..."
                cargo check 2>&1
            '
        ;;
    *)
        echo "Usage: $0 [shell|build|check]"
        exit 1
        ;;
esac
