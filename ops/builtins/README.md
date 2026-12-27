# Local 9Drive image workers

Install on the CPU host, not in the web image. Requires a user systemd manager
with lingering, uv, Python 3.12, Docker Compose access to the deployment and a
trusted loopback backend at `127.0.0.1:4000` (here: an SSH port forward).
Enable AI in the application build and runtime. Add `AI_CLOUD_CLOCK=external`
to the deployment `.env` before recreating the backend to use this host's timer.
The [environment example](../../.env.example) binds SigLIP (768) and the one
supported face pipeline (512). Use the private Qdrant overlay and fresh storage
as described in [People](../../9drive/docs/people.md). Never reuse another
release's face collection. The verified EdgeFace export and trusted release lock
are mandatory for these six grants; do not proceed with an unverified model.

```sh
base=$HOME/.local/share/9drive
uv venv --python 3.12 "$base/runtime"
py=$base/runtime/bin/python
cd 9drive/worker
uv pip install --python "$py" -r requirements-detection.txt -r requirements-florence.txt -r requirements-siglip.txt
for m in detection florence siglip face; do "$py" "scripts/download_$m.py" || exit 1; done
# Before enrollment, perform the authorized offline export described below.
# Install the approved edgeface-release.lock.json next to face_artifacts.py,
# and edgeface_s_gamma_05.onnx in "$base/models/face/" beside YuNet.
cd ../..
python3 ops/builtins/install.py --enable
# Only when AI_CLOUD_CLOCK=external, independently of model provisioning:
python3 ops/builtins/install.py --cloud-clock-only
```

Follow the [model release gate](../../9drive/worker/examples/real_models/FACE_MODELS.md)
in a separate trusted build environment. The face downloader fetches only YuNet.
EdgeFace weights are CC BY-NC-SA 4.0. Keep the checkpoint, exported graph,
trusted lock, runtime environment and credentials out of source control.

If more than one administrator is active pass `--owner UUID`. One installation
serves one owner. The installer tests bundled fixtures before registration, then
rotates worker credentials and restarts the service. Run without `--enable` to
preserve switches on upgrade (new entries default to paused). Upgrade while the
queue is idle; interrupted leases are retried under normal queue limits. The
private credentials file stays under `$base`, outside both repositories.
Change plugins and revision IDs in `9drive/worker/nine_drive_worker/builtins.py`,
then reinstall. Installed snapshots do not track checkout edits automatically.

```sh
systemctl --user status 9drive-builtins.service 9drive-face.service
systemctl --user list-timers 9drive-cloud-clock.timer
journalctl --user -u 9drive-builtins.service -n 30
```

The face grant has a dedicated user service with its own credential file, one
job at a time, two CPU cores of quota, two intra-op threads, one inter-op thread,
and a 2 GiB memory ceiling. The other five grants share a separate service.
Turning on workers does not create jobs or grant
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
then disable the units with `systemctl --user disable --now 9drive-builtins.service 9drive-face.service 9drive-cloud-clock.timer`.


Installing the Python workers never enables a cloud timer. The normal `internal` clock needs no systemd timer. External-only deployments reject both managed execution paths. Stop and disable the two user services and the timer separately on the host that runs them before the confirmed switch; a Compose release does not manage systemd units.
