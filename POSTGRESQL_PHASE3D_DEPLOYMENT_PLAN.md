# Phase 3D deployment plan

**Recommendation, conditional on measured capacity and approval:** keep Next.js on Vercel; move API execution to two fixed FastAPI processes and one separately managed worker on existing approved owned-server capacity, using existing centralized PostgreSQL18. No new database, permanent proxy/pooler, paid capacity or unrelated service change. Production automation remains disabled until Phase 3C gates close. No deployment or provisioning executed.

## Evidence and unresolved requirements

Local Dockerfile runs as uid10001, production/no-dotenv/no-startup-migration, default web workers1, graceful shutdown20s. It currently builds/serves a static frontend too; reusing that image is possible without moving the Vercel frontend. `vercel.json` currently routes API/webhooks/admin/health/readiness to Vercel's app service; **it does not yet route to an owned backend**. `frontend/next.config.js` has static export/basePath=/app and development-only API proxying. No live Vercel configuration was read or changed.

No server CPU/RAM/disk/IO/cgroup, CloudPanel/Nginx vhost or other-services load evidence was supplied/found. A PG snapshot with one client and max_connections100 is not server capacity proof. Existing app worker/role separation, maintenance middleware, healthz/readyz and startup schema-head checks exist; actual deployment routing, resource isolation, restart and shutdown remain untested. No readiness PASS or safe sharing with LMS/CRM is claimed.

## Exact next capacity evidence commands (operator on approved Linux host)

Read-only; keep output in a private operator directory. Do not include `docker inspect` environment fields, nginx full config, process arguments or secrets.

```sh
umask 077
capacity_dir=$(mktemp -d /tmp/didm-capacity.XXXXXXXX)
lscpu > "$capacity_dir/cpu.txt"
free -m > "$capacity_dir/memory.txt"
df -h > "$capacity_dir/disk.txt"
vmstat 1 10 > "$capacity_dir/load.txt"
docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}} {{.MemPerc}} {{.BlockIO}} {{.PIDs}}' > "$capacity_dir/containers.txt"
docker ps --format '{{.Names}} {{.Status}} {{.Ports}}' > "$capacity_dir/processes.txt"
```

Also obtain authorized, redacted vhost upstream/path/header routing and measured peak-load headroom for existing services. Confirm Docker daemon rootless/rootful isolation, existing network reachability and cgroup support. Static snapshots alone do not establish peak capacity. Do not change LMS/CRM/MongoDB allocations. No new host access is performed by the agent.

## Deployment contract to finalize locally after capacity review

- Fixed two web processes total, either one supervised container workers2 or two workers1 containers; never both. One worker process in a separate service. No autoscaling, reload workers, rolling surge or uncontrolled restart contenders. Dockerfile remains workers1 until this configuration is approved. See Phase 3C budget: steady10, planned ceiling12, role15.
- Assign explicit per-service CPU quota, memory hard limit, pids_limit, log rotation and bounded stop grace from measured workload. Resource values are **TBD and deployment-blocking**, not fabricated from database limits. Confirm limits in effective container inspect/cgroup output before traffic. Proposed service names and loopback ports must be checked for collision; never bind an unauthenticated API/admin listener publicly.
- Local artifact requirements: nonroot image pinned by digest, read-only root filesystem where supported, capped tmpfs for required temporary work, approved persistent mounts only for existing recordings/local data, read-only mounted maintained CA, protected secret-manager injected environment. No Mac CA path in Linux image/config. Runtime settings: DIDM_ENV=production, DIDM_LOAD_DOTENV=false, MIGRATE_ON_START=false, DB_POOL_SIZE=2, DB_MAX_OVERFLOW=0, DB_POOL_TIMEOUT=5, DB_CONNECT_TIMEOUT=5; mandatory verify-full/channel_binding=require/gssencmode=disable. app policy does not currently force require_auth=scram-sha-256 for all production engines; verified server HBA SCRAM is a deployment requirement, and any client-policy change needs its own tested review. Do not claim deployed authentication from local harness success.
- Web: DIDM_EXECUTION_ROLE=web, DIDM_WORKER_ENABLED=false. Worker service initially **not started**; its eventual role=worker requires explicit enabled flag and unique owner ID. WHATSAPP_ENABLED=false, AUTO_DIAL_MINUTES=0, DRY_RUN=true, maintenance/access restrictions and provider egress denial during acceptance. Startup/readiness must not silently migrate. CLI/maintenance processes count in the connection allocation.
- Existing CloudPanel/Nginx HTTPS vhost should proxy exact API/webhook/admin paths to the bounded backend via loopback/private network. Preserve methods, query strings, forwarded scheme/host, request size, webhook signature bytes and timeout behavior; trust forwarded headers only from the existing proxy. Use current TLS certificates/renewal; do not edit shared global nginx settings. Establish per-vhost rollback before change.
- Prepare a separately reviewed Vercel routing diff replacing existing app-service destinations with the approved HTTPS backend origin for /api, /webhooks, /admin, /healthz and /readyz. Preserve /app frontend routing and backend path shape (no accidental /app/api prefix). Pin actual domains only after operator approval. Existing Vercel backend must be drained/disabled to prevent retained pools or duplicate automation. No Vercel environment or routing change is executed here.
- Preserve PUBLIC_BASE_URL/PUBLIC_APP_URL and callback URLs through cutover. Authentication uses Secure/HttpOnly/session SameSite=Lax path=/ host cookies; CSRF cookie is readable, state-changing APIs verify x-csrf-token against stored hash. Browser must use the Vercel same-origin API route; verify Set-Cookie host behavior, login/logout/session expiry, valid and invalid CSRF, tenant isolation and unauthenticated denials through the full proxy. Do not “fix” routing by disabling Secure/CSRF or broad CORS.
- Callback acceptance uses fake signed callback fixtures only, with dispatch paths disabled. Preserve signature/encryption keys and exact payload bytes; reject invalid callbacks. Confirm durable enqueue versus inline handler configuration: webhooks can trigger automation even without the scheduler, so worker_enabled=false alone is insufficient containment.
- Liveness /healthz is DB-free. /readyz/schema readiness must fail on wrong revision or blocked DB and recover within pool bounds. Worker restart must stop new claims, drain jobs with a measured bound, close owner/fence/ordinary pools and reconcile uncertain provider results. Current scheduler shutdown(wait=True) can outlast Uvicorn20s; set final supervisor grace only after measured tests, never assume forced kill is safe. No restart loop on authentication/TLS failures.
- Disable old generation before replacement; observe zero retained sessions/dispatch before new generation. Snapshot rollback image/config plus preserved keys/data paths. Real deployed-image PostgreSQL verification is required from the approved container environment (driver/libpq/CA may differ from local Python3.13); execute equivalent protected one-attempt read-only verification before routing traffic. Current Dockerfile does not copy scripts, so provide the reviewed verifier through a temporary read-only approved mount or a reviewed image change; do not assume it is already present.

Until host resources, actual HBA, domains/vhost routing, container bounds, maintenance/callback containment, deployed TLS, concurrency tests and approval are supplied, this architecture is a recommendation, **not approved deployment configuration**. No speculative permanent compose stack or nginx changes were installed.
