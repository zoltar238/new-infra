from io import StringIO

from pyinfra.operations import files, server, systemd

from pyinfra import host

users = host.data.get("users", [])

server.group(
    name="Ensure group for allowed SSH users",
    group="sshusers",
    present=True,
    _sudo=True,
)

server.group(
    name="Ensure group for admins with sudo",
    group="sysadmins",
    present=True,
    _sudo=True,
)

# Add ansible user to sshusers
server.user(
    name="Add ansible to the allowed SSH group",
    user="ansible",
    groups=["sshusers"],
    append=True,
    _sudo=True,
)

# 3. Crear usuarios y sus authorized_keys (modo exclusivo)
for u in users:
    username = u["name"]
    ssh_key = u["sshKey"].strip()

    server.user(
        name=f"Create system user {username}",
        user=username,
        shell="/bin/bash",
        create_home=True,
        groups=["sshusers", "sysadmins"],
        append=True,
        _sudo=True,
    )

    files.directory(
        name=f"Ensure .ssh directory for {username}",
        path=f"/home/{username}/.ssh",
        user=username,
        group=username,
        mode="700",
        _sudo=True,
    )

    # files.put reemplaza todo el archivo (equivalente a exclusive: true)
    files.put(
        name=f"Install exclusive authorized_keys for {username}",
        src=StringIO(f"{ssh_key}\n"),
        dest=f"/home/{username}/.ssh/authorized_keys",
        user=username,
        group=username,
        mode="600",
        _sudo=True,
    )

# 4. Configurar sudoers para sysadmins (con validación visudo)
sudoers_content = "%sysadmins ALL=(ALL) NOPASSWD:ALL\n"
sudoers_op = files.put(
    name="Allow sudo for the sysadmins group",
    src=StringIO(sudoers_content),
    dest="/etc/sudoers.d/sysadmins",
    user="root",
    group="root",
    mode="0440",
    _sudo=True,
)

if sudoers_op.changed:
    server.shell(
        name="Validate sudoers configuration",
        commands=["/usr/sbin/visudo -cf /etc/sudoers.d/sysadmins"],
        _sudo=True,
    )

# 5. Hardening de sshd (con validación y reload tipo handler)
sshd_config = """\
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
AllowGroups sshusers
MaxAuthTries 3
LogLevel VERBOSE
"""

sshd_op = files.put(
    name="Harden sshd",
    src=StringIO(sshd_config),
    dest="/etc/ssh/sshd_config.d/00-hardening.conf",
    user="root",
    group="root",
    mode="0644",
    _sudo=True,
)

if sshd_op.changed:
    server.shell(
        name="Validate sshd configuration",
        commands=["/usr/sbin/sshd -t -f /etc/ssh/sshd_config.d/00-hardening.conf"],
        _sudo=True,
    )
    systemd.service(
        name="Reload sshd",
        service="ssh",
        reloaded=True,
        _sudo=True,
    )

# 6. Eliminar authorized_keys de root y bloquear su contraseña
files.file(
    name="Remove root authorized_keys",
    path="/root/.ssh/authorized_keys",
    present=False,
    _sudo=True,
)

server.shell(
    name="Lock the root password",
    commands=["passwd -l root"],
    _sudo=True,
)
