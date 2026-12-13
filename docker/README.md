# Docker

- `docker-compose.yml` runs Marvin itself; the comments at the top of the file say how.
- `docker-compose.dev.yml` runs support services for development: `task dev:services:start` and `task dev:services:stop`.

## Development services

| Service | Host ports | Notes |
| --- | --- | --- |
| mailpit | 1025 (SMTP), 8025 (web) | Accepts any username and password. |
| postgres | 127.0.0.1:5434 | User and password `default`. Kept in the `postgres_data` volume. |
| apprise | 8000 | Target for `marvin-integration-apprise`. Config under `docker/config/`. |
| httpbin | 8084 | HTTP testing. |
| webhook-tester | 8083 | Shows the requests a webhook sends. |
| openldap | 1389 (LDAP), 1636 (LDAPS) | Base DN `dc=example,dc=com`, admin `cn=admin,dc=example,dc=com` / `adminpassword`. No users preloaded. |
| phpldapadmin | 8081 | Web UI for openldap. |
| vault | 8200 | Dev mode: token `root-token-for-dev`, nothing is kept across restarts. |
