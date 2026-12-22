# Tiny Tapeout's precheck environment (tt-gds-action/precheck@ttihp27a):
# Python 3.11 with precheck/requirements.txt, and KLayout and Magic from the
# nixpkgs revisions precheck/default.nix pins. Nix lives only in this image,
# so the host needs none. harden/precheck.sh builds and runs it.
FROM python:3.11-bookworm
RUN mkdir -m 0755 /nix /etc/nix \
 && printf 'build-users-group =\nsandbox = false\n' > /etc/nix/nix.conf \
 && curl -fsSL https://nixos.org/nix/install | sh -s -- --no-daemon --no-channel-add
ENV PATH=/root/.nix-profile/bin:$PATH USER=root
COPY default.nix requirements.txt /env/
RUN pip install --no-cache-dir -r /env/requirements.txt
RUN nix-shell /env/default.nix --run 'klayout -v; magic --version'
