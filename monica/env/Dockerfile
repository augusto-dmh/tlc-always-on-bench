FROM php:8.5-cli
COPY --from=ghcr.io/mlocati/php-extension-installer /usr/bin/install-php-extensions /usr/local/bin/
RUN install-php-extensions intl bcmath gd zip pdo_sqlite pdo_pgsql pdo_mysql pcntl exif sockets gmp redis \
 && apt-get update && apt-get install -y --no-install-recommends git unzip curl ca-certificates ripgrep jq sqlite3 \
 && curl -fsSL https://deb.nodesource.com/setup_24.x | bash - && apt-get install -y nodejs \
 && rm -rf /var/lib/apt/lists/*
COPY --from=composer:2 /usr/bin/composer /usr/bin/composer
ENV COMPOSER_ALLOW_SUPERUSER=1 XDEBUG_MODE=off
RUN git config --system --add safe.directory '*'
WORKDIR /work
RUN npm install -g bun@1.4.5 && bun --version
