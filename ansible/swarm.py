import re
import time

from pyinfra.facts.server import Command
from pyinfra.operations import python, server

from pyinfra import host, inventory

SWARM_FMT = (
    "{{.Swarm.LocalNodeState}}|"
    "{{.Swarm.ControlAvailable}}|"
    "{{if .Swarm.Cluster}}{{.Swarm.Cluster.ID}}{{end}}|"
    "{{.Swarm.NodeID}}"
)


def get_swarm_info(target_host):
    """Return (state, control_available, cluster_id, node_id) for the given host."""
    raw = target_host.get_fact(
        Command,
        command=f"docker info --format '{SWARM_FMT}'",
        _sudo=True,
    )
    if not raw:
        return "inactive", False, "", ""
    parts = raw.strip().split("|")
    state = parts[0] if len(parts) > 0 else "inactive"
    is_manager = parts[1].lower() == "true" if len(parts) > 1 else False
    cluster_id = parts[2] if len(parts) > 2 else ""
    node_id = parts[3] if len(parts) > 3 else ""
    return state, is_manager, cluster_id, node_id


def check_membership(manager, role):
    for _ in range(10):
        node_id = get_swarm_info(host)[3]
        if re.fullmatch("[a-z0-9]+", node_id):
            status = manager.get_fact(
                Command,
                command="docker node inspect --format '{{.Spec.Role}} {{.Status.State}}' "
                + node_id
                + " 2>/dev/null || true",
                _sudo=True,
            )
            if status == role + " ready":
                return
        time.sleep(3)
    raise RuntimeError(f"{host.name} is not a ready {role} on {manager.name}")


managers = inventory.get_group("swarm_managers")
if managers and ("swarm_managers" in host.groups or "swarm_workers" in host.groups):
    first_mgr = managers[0]
    first_mgr_ip = first_mgr.data.get("ssh_hostname") or first_mgr.name
    advertise_addr = host.data.get("ssh_hostname") or host.name

    local_state, local_is_mgr, local_cluster_id, local_node_id = get_swarm_info(host)

    # 1. First manager: initialize the Swarm if inactive
    if host.name == first_mgr.name:
        if local_state == "active" and not local_is_mgr:
            raise RuntimeError("The first manager is already a Swarm worker")
        if local_state != "active":
            server.shell(
                name="Init a new swarm on first manager",
                commands=[
                    f"docker swarm init --advertise-addr {advertise_addr} --listen-addr 0.0.0.0:2377 >/dev/null"
                ],
                _sudo=True,
            )

    # 2. Additional managers: validate Cluster ID and join
    elif "swarm_managers" in host.groups:
        src_state, _, src_cluster_id, _ = get_swarm_info(first_mgr)

        if src_state != "active":
            print(
                f"[{host.name}] First manager ({first_mgr.name}) is not active yet. "
                "Re-run pyinfra after the init finishes."
            )
        else:
            is_already_our_manager = (
                local_state == "active"
                and local_is_mgr
                and local_cluster_id == src_cluster_id
            )
            if local_state != "inactive" and not is_already_our_manager:
                raise RuntimeError(
                    f"{host.name} has Swarm state {local_state}. "
                    f"It must be inactive or already be a manager of the Swarm on {first_mgr.name}."
                )

            if local_state == "inactive":
                join_token = first_mgr.get_fact(
                    Command,
                    command="docker swarm join-token manager -q",
                    _sudo=True,
                ).strip()

                wait_cmd = (
                    "for i in $(seq 1 10); do "
                    f"info=$(docker info --format '{SWARM_FMT}'); "
                    f'case "$info" in "active|true|{src_cluster_id}|"*) exit 0 ;; esac; '
                    "sleep 3; "
                    "done; exit 1"
                )

                server.shell(
                    name="Join Swarm as manager and wait for readiness",
                    commands=[
                        f"read -r token && docker swarm join --advertise-addr {advertise_addr} "
                        f'--token "$token" {first_mgr_ip}:2377 && ' + wait_cmd,
                    ],
                    _stdin=join_token,
                    _sudo=True,
                )

    # 3. Workers (proxy + odoo)
    elif "swarm_workers" in host.groups:
        src_state, _, _, _ = get_swarm_info(first_mgr)

        if src_state != "active":
            print(
                f"[{host.name}] First manager ({first_mgr.name}) is not active yet. "
                "Re-run pyinfra after the init finishes."
            )
        else:
            # On workers, `docker info` does not expose Cluster.ID, so we check
            # that the node is active and not a manager.
            is_already_our_worker = local_state == "active" and not local_is_mgr
            if local_state != "inactive" and not is_already_our_worker:
                raise RuntimeError(
                    f"{host.name} has Swarm state {local_state}. "
                    f"It must be inactive or already be a worker of the Swarm on {first_mgr.name}."
                )

            if local_state == "inactive":
                worker_token = first_mgr.get_fact(
                    Command,
                    command="docker swarm join-token worker -q",
                    _sudo=True,
                ).strip()

                wait_worker_cmd = (
                    "for i in $(seq 1 10); do "
                    f"info=$(docker info --format '{SWARM_FMT}'); "
                    'case "$info" in "active|false|"*) exit 0 ;; esac; '
                    "sleep 3; "
                    "done; exit 1"
                )

                server.shell(
                    name="Join Swarm as worker and wait for readiness",
                    commands=[
                        f"read -r token && docker swarm join --advertise-addr {advertise_addr} "
                        f'--token "$token" {first_mgr_ip}:2377 && ' + wait_worker_cmd,
                    ],
                    _stdin=worker_token,
                    _sudo=True,
                )

    python.call(
        name="Verify node role and readiness on first manager",
        function=check_membership,
        manager=first_mgr,
        role="manager" if "swarm_managers" in host.groups else "worker",
    )
