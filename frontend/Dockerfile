# =============================================================================
#  Search Jobs Frontend - Dockerfile (multi-stage)
#  Stage 1: Build with Node     Stage 2: Serve with nginx
# =============================================================================

# ---- Stage 1: Build --------------------------------------------------------
FROM node:22.12-bookworm-slim AS build

WORKDIR /app

# Install dependencies first (layer caching)
COPY package.json package-lock.json ./
RUN npm ci

# Copy source and build
COPY . .
RUN npm run build

# ---- Stage 2: Serve --------------------------------------------------------
# The unprivileged image runs every nginx process as a non-root user on port 8080.
FROM nginxinc/nginx-unprivileged:1.27-alpine

# Copy built assets from stage 1
COPY --from=build /app/dist /usr/share/nginx/html

# Custom nginx config (SPA fallback, caching, gzip, security headers)
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 8080

CMD ["nginx", "-g", "daemon off;"]
