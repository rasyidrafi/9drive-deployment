# Local 9Drive image workers

Install on the CPU host, not in the web image. Requires a user systemd manager
with lingering, uv, Python 3.12, Docker Compose access to the deployment and a
trusted loopback backend at `127.0.0.1:4000` (here: an SSH port forward).
Enable AI in the application build and runtime. Add `AI_CLOUD_CLOCK=external`
to the deployment `.env` before recreating the backend to use this host's timer.
Add the SigLIP grant with `dimension: 768` to `AI_VECTOR_SPACES` when using
Qdrant. Keep old spaces for existing vectors; changing models doesn't re-index.

```sh
base=$HOME/.local/share/9drive
uv venv --python 3.12 "$base/runtime"
py=$base/runtime/bin/python
cd 9drive/worker
uv pip install --python "$py" -r requirements-detection.txt -r requirements-florence.txt -r requirements-siglip.txt
for m in detection florence siglip face; do "$py" "scripts/download_$m.py" || exit 1; done
cd ../..
python3 ops/builtins/install.py --enable
```

If more than one administrator is active pass `--owner UUID`. One installation
serves one owner. The installer tests bundled fixtures before registration, then
rotates worker credentials and restarts the service. Run without `--enable` to
preserve switches on upgrade (new entries default to paused). Upgrade while the
queue is idle; interrupted leases are retried under normal queue limits. The
private credentials file stays under `$base`, outside both repositories.
Change plugins and revision IDs in `9drive/worker/nine_drive_worker/builtins.py`,
then reinstall. Installed snapshots do not track checkout edits automatically.

```sh
systemctl --user status 9drive-builtins.service
systemctl --user list-timers 9drive-cloud-clock.timer
journalctl --user -u 9drive-builtins.service -n 30
```

The six grants use separate sessions. Fast jobs share a single inference lock;
captions have their own. Turning on workers does not create jobs or grant
library, upload, vector or face processing permissions. Paused grants cannot
obtain sessions. Allow a short delay for the next heartbeat after resuming.

Cloud is off until an administrator saves a provider schedule. The local UTC
clock invokes the backend via the configured Docker context hourly; only due
schedules claim jobs, with a 100-job limit and no catch-up. An active schedule
reserves all queued image classification for cloud, even if a local switch
is on. Disable it in Workers to restore local routing. Previews up to 384px,
not originals, and taxonomy questions go to the provider. Requests already sent
cannot be recalled. No credentials are printed or returned by the settings API.
Custom endpoints must accept HTTPS System One `/v1/systemone` with Bearer auth,
`model`, `state`, inline `images` data URLs and `questions`, and return
`answers` with choice probabilities. Provider errors stop the batch.

Before uninstalling, disable the cloud schedule and local workers in the UI,
then disable both units with `systemctl --user disable --now 9drive-builtins.service 9drive-cloud-clock.timer`.
