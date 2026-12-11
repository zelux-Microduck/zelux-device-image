#!/usr/bin/env bash
# Exercise the packaged backup writer and rollback CLI in the ARM64 smoke container.
set -euo pipefail
previous=$(realpath "$1")
candidate=$(realpath "$2")
report=$3
if [[ ! -f /.dockerenv || -e /run/systemd/system || -e /opt/robot || -e /var/lib/zelux/backup ]]; then
    echo 'This check requires a fresh disposable container without a service manager.' >&2
    exit 1
fi

install_components() {
    local pkg=$1
    python3 "$candidate/tools/robotd_component.py" install --root / --source "$pkg/robotd" --lock "$pkg/components.lock.yaml"
    python3 "$candidate/tools/policy_component.py" install --root / --source "$pkg/policies" --robotd "$pkg/robotd" \
        --lock "$pkg/components.lock.yaml" --seed-default
}

install_components "$previous"
runtime=/opt/robot/daemon/current
policies=/opt/robot/policies/current
config=/etc/robot/robotd.toml
printf '\n# calibration preserved during rollback\n' >> "$config"
old_runtime=$(readlink "$runtime")
old_models=$(readlink "$policies")
control_files=( "$config" /etc/systemd/system/robotd.service /usr/local/bin/robotctl "$runtime/bin/robotd" )
before=$(sha256sum "${control_files[@]}")
(
    set --
    source "$candidate/install.sh"
    mkdir -p "$BACKUP"
    backup_motion_components
)
install_components "$candidate"
[[ $(readlink "$runtime") != "$old_runtime" ]]
bash "$candidate/install.sh" --rollback-last --yes
[[ $(readlink "$runtime") == "$old_runtime" && $(readlink "$policies") == "$old_models" ]]
[[ $(sha256sum "${control_files[@]}") == "$before" ]]
python3 - "$previous/VERSION" "$candidate/VERSION" "$report" <<'PY'
import json
from pathlib import Path
import sys

previous, candidate, report = map(Path, sys.argv[1:])
report.write_text(json.dumps(dict(previous=previous.read_text().strip(), candidate=candidate.read_text().strip(),
                                rollback_cli_passed=True, runtime_and_service_restored=True,
                                config_and_model_selection_preserved=True, services_started=False,
                                motor_io=False), indent=2) + '\n')
PY
