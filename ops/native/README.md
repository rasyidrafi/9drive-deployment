# Native external worker limits

Install `app-9driveworkers.slice` with the transfer worker and tunnel units in the worker's user systemd manager. Put all native 9Drive executors on that host in this slice, including any site-local units not in this directory, using a drop-in:

```ini
[Service]
Slice=app-9driveworkers.slice
```

The template caps the whole group at 6 CPU cores and 10 GiB RAM; size it below the host capacity left after other services. Transfer's queues share its 180% CPU / 2 GiB child cgroup. Leave that allowance and overhead for the SSH tunnels out of the media lease budget (no more than 4 cores / 8 GiB with these templates). Keeping transfer out of media lease admission prevents a media backlog from delaying upload verification and archives. The slice catches aggregate load that per-job estimates miss. The SSH tunnels belong to the same group.

Before enabling the transfer unit, mount a dedicated, capacity-limited filesystem at `TRANSFER_DIRECTORY`, owned by the worker user with mode `0700`. Allow at least 5 GiB usable for one maximum-size ZIP and filesystem headroom. The unit refuses to start on a missing mount; binding an ordinary directory from the host filesystem at this path does not provide a real cap. Place other media scratch under separate hard quotas or dedicated filesystems, and cap the aggregate disk allocation below the host's reserved headroom. Keep credentials, application releases and coordination files outside scratch. See the [worker budget guide](../../9drive/docs/worker-budgets.md) for additional sizing and Compose setup.
