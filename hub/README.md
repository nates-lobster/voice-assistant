# Optional Remote Sync Hub (Phase 5B)

Minimal zero-dependency HTTP/JSON sync hub intended to sit behind a TLS reverse proxy (Caddy or Nginx) for multi-device remote caregiver access.

- **Environment:** Set `HUB_TOKEN_SECRET` to a strong random secret before running in production (never commit secrets).
- **Database:** Local WAL SQLite file (`caregiver_users`, `devices`, `caregiver_device_access`, `synced_events`, `pending_device_updates`).
- **Auth & RBAC:** Caregiver passwords use salted `scrypt`; device tokens are stored as SHA-256 digests; every caregiver endpoint checks `caregiver_device_access`.
- **TLS (Caddy example):**

```caddy
sync.example.com {
    reverse_proxy 127.0.0.1:8787
}
```

The device core voice loop never depends on this server and continues operating offline whenever `ENABLE_SYNC=false` or the hub is unreachable.
