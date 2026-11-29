# syntax=docker/dockerfile:1
# The front of Docs built from the feat/docs-in-drive-docs branch (Twake bar,
# share dialog of the Workplace, intent service page), served by the nginx of
# the upstream front image. Build context: the `out/` directory of
# `NEXT_PUBLIC_TWAKE_PLATFORM=true yarn build` in src/frontend/apps/impress;
# without that variable the build is a plain Docs, with no Twake bar.
FROM lasuite/impress-frontend:v6.0.4
COPY --chown=1000:1000 . /app/

# The upstream server, plus the share page of the SHARE intent, which Drive
# frames: every other page still refuses any frame.
COPY <<'EOF' /etc/nginx/conf.d/default.conf
# shortcut: the instances that may frame /share/ are the siblings of the host
# of Docs (docs.example.com -> https://*.example.com), true on the dev; an
# instance on another domain needs this value from the environment.
map $host $twake_share_ancestors {
  "~^[^.]+\.(?<parent>.+)$" "https://*.$parent";
  default "'none'";
}

server {
  listen 8080;
  listen 3000;
  server_name localhost;

  root /app;

  location /_next/static/ {
      try_files $uri =404;

      add_header Cache-Control "public, max-age=31536000, immutable";
      add_header X-Frame-Options DENY always;
  }

  location / {
      try_files $uri index.html $uri/index.html =404;

      add_header Cache-Control "no-cache";
      add_header X-Frame-Options DENY always;
  }

  location /share/ {
      try_files $uri $uri/index.html =404;

      add_header Cache-Control "no-cache";
      add_header Content-Security-Policy "frame-ancestors $twake_share_ancestors" always;
  }

  location ~ "^/docs/[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}/?$" {
      try_files $uri /docs/[id]/index.html;

      add_header Cache-Control "no-cache";
      add_header X-Frame-Options DENY always;
  }

  location ~ "^/user-reconciliations/(active|inactive)/[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}/?$" {
      try_files $uri /user-reconciliations/$1/[id]/index.html;

      add_header Cache-Control "no-cache";
      add_header X-Frame-Options DENY always;
  }

  error_page 404 /404.html;
  location = /404.html {
      internal;
  }
}
EOF
