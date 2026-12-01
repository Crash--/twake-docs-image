# syntax=docker/dockerfile:1
# The front of Docs built from the feat/docs-in-drive-docs branch (Twake bar,
# share dialog of the Workplace, intent service page), served by the nginx of
# the upstream front image. Build context: the `out/` directory of
# `NEXT_PUBLIC_TWAKE_PLATFORM=true yarn build` in src/frontend/apps/impress;
# without that variable the build is a plain Docs, with no Twake bar.
FROM lasuite/impress-frontend:v6.0.4
COPY --chown=1000:1000 . /app/

# The origins that may frame the share page (`frame-ancestors` sources, such
# as `https://*.example.com`). Empty: the https siblings of the host of Docs
# (docs.example.com -> https://*.example.com).
ENV TWAKE_SHARE_FRAME_ANCESTORS=""

# The base entrypoint runs nginx directly, without the templates of the nginx
# image: the value is written here before nginx starts. A command that starts
# nginx itself keeps the default file, the https siblings.
COPY --chmod=666 <<'EOF' /tmp/twake-ancestors.conf
map "" $twake_configured_ancestors { default ""; }
EOF
COPY --chmod=755 <<'EOF' /usr/local/bin/twake-front
#!/bin/sh
set -e
cr=$(printf '\r')
nl='
'
case "$TWAKE_SHARE_FRAME_ANCESTORS" in
  *[\"\;\\\$\{\},]* | *"$cr"* | *"$nl"*)
    echo "TWAKE_SHARE_FRAME_ANCESTORS takes origins only" >&2
    exit 1
    ;;
esac
printf 'map "" $twake_configured_ancestors { default "%s"; }\n' \
  "$TWAKE_SHARE_FRAME_ANCESTORS" > /tmp/twake-ancestors.conf
exec nginx -g 'daemon off;'
EOF
CMD ["twake-front"]

# The upstream server, plus the share page of the SHARE intent, which Drive
# frames: every other page still refuses any frame.
COPY <<'EOF' /etc/nginx/conf.d/default.conf
include /tmp/twake-ancestors.conf;

map $host $twake_sibling_ancestors {
  "~^[^.]+\.(?<parent>.+)$" "https://*.$parent";
  default "'none'";
}

map $twake_configured_ancestors $twake_share_ancestors {
  "" $twake_sibling_ancestors;
  default $twake_configured_ancestors;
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
