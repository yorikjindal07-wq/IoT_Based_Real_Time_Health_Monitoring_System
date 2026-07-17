# Deployment checklist

The local app is ready at port 8000. Do not expose it publicly with its local SQLite database or without authentication.

1. Copy `.env.example` to `.env` and set a new secret and your allowed HTTPS domain.
2. Use PostgreSQL (the `DATABASE_URL` is a deployment placeholder; migrate data before going live).
3. Deploy the container behind HTTPS with a reverse proxy such as Caddy, Nginx, or a managed host.
4. Add a real identity provider (for example Auth0, Clerk, or Keycloak) with patient and doctor roles before granting Internet access.
5. Enable backups, audit logging, consent handling, and security testing.

Run locally with Docker after creating `.env`:

```powershell
docker compose up --build
```

This educational application is not a medical device and must not be used for diagnosis or emergency dispatch.
