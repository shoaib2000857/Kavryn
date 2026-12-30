# Recipes

Starting points to adapt. Run `kavryn drill <action>` against something disposable before you rely on one.

## PostgreSQL migration

```toml
[actions.migrate]
summary = "Upgrade the development database"
target  = "db:dev"
match   = ["alembic upgrade"]
capture = ["python", "ops/db.py", "dump"]
run     = ["alembic", "upgrade", "{revision}"]
undo    = ["python", "ops/db.py", "restore"]
params.revision = { pattern = "[a-z0-9_]+", default = "head" }

[[actions.migrate.check]]
name    = "schema matches models"
command = ["alembic", "check"]

[[actions.migrate.undo_check]]
name    = "restored data matches the dump"
command = ["python", "ops/db.py", "compare"]
```

`ops/db.py` wraps your own tools: `pg_dump` into `$KAVRYN_STATE_DIR`, a restore into a clean schema, and a comparison such as row counts and the migration version. Restoring a dump discards writes made since the capture, so use this where nobody else is writing.

## SQLite

One file, so the built-in capture is enough. Stop anything that has it open first.

```toml
[actions.migrate]
target  = "db:local"
match   = ["python manage.py migrate"]
capture = { files = ["db.sqlite3", "db.sqlite3-wal", "db.sqlite3-shm"] }
run     = ["python", "manage.py", "migrate"]

[[actions.migrate.check]]
name    = "no migrations are waiting"
command = ["python", "manage.py", "migrate", "--check"]
```

## Container deployment

```toml
[actions.deploy]
target  = "service:staging"
match   = ["kubectl apply", "kubectl set image"]
run     = ["kubectl", "set", "image", "deployment/web", "{image}"]
undo    = ["kubectl", "rollout", "undo", "deployment/web"]
network = true
timeout = "5m"
params.image = { pattern = "web=registry\\.example\\.com/web:[a-z0-9.-]+" }

[[actions.deploy.check]]
name    = "rollout finished"
command = ["kubectl", "rollout", "status", "deployment/web", "--timeout=120s"]

[[actions.deploy.check]]
name   = "the site answers"
http   = "https://staging.example.com/health"
within = "60s"

[[actions.deploy.undo_check]]
name    = "old version is running"
command = ["kubectl", "rollout", "status", "deployment/web", "--timeout=120s"]
```

`rollout undo` goes back one revision each time, so **running it twice is not safe**. For something you depend on, capture the current image into `$KAVRYN_STATE_DIR` and restore exactly that.

## Bulk file changes

```toml
[actions.prune-assets]
target  = "files:assets"
match   = ["rm -rf assets"]
capture = { files = ["assets/**"] }
run     = ["python", "scripts/prune_assets.py"]

[[actions.prune-assets.check]]
name    = "every referenced asset exists"
command = ["python", "scripts/check_assets.py"]
```

## Something with no undo

```toml
[actions.send-newsletter]
target = "email:subscribers"
match  = ["python send_newsletter.py"]
run    = ["python", "send_newsletter.py", "{issue}"]
params.issue = { pattern = "[0-9]{4}-[0-9]{2}" }

[[actions.send-newsletter.check]]
name    = "provider reports the campaign as sent"
command = ["python", "check_campaign.py", "{issue}"]
```

With no `undo`, a person approves each run.
