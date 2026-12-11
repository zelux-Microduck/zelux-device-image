#!/bin/bash
# =============================================================================
# ZELUX Duck Studio —— 公共 ARM64 运行时增量安装（按板卡档案选择接线）
#
# 跑在哪：ARM64 Debian 系 Linux；瑞莎使用现有档案，其他板卡须明确已验证的接线。宿主机 x86 上只能 --pack。
# 要什么权限：root（写 /etc、/usr/local、/opt，安装依赖，重启服务）。
# 会改动什么：
#   /etc/**（systemd 单元、NetworkManager 连接、zelux.toml、udev/polkit/tmpfiles）
#   /usr/local/bin|sbin（7 个脚本）
#   /opt/zelux/**（软件 + venv）
#   /var/lib/zelux/backup/<时间戳>/**（被改文件的备份，回滚用）
#   systemd：enable + restart zeluxd / zelux-fand
# 不会动：分区表、bootloader、已有用户的其它配置、别人的 NetworkManager 连接。
#
# 用法：
#   sudo ./install.sh                     # 安装/升级 Studio；在 HAT 页挂载 D1 后自动准备扬声器
#   sudo ./install.sh --dev               # 开发模式：/opt/zelux/current 指向仓库，改代码即生效
#   sudo ./install.sh --offline [pkg.tar.gz]  # 现场没网：从本地包装（默认找 ./zelux-duck-<ver>-arm64.tar.gz）
#   ./install.sh --pack                   # 在开发机上打离线包（不需要 root）
#   sudo ./install.sh --dry-run           # 只打印会改哪些文件
#   sudo ./install.sh --no-deps --no-restart
#   sudo ./install.sh --image-firstboot    # explicitly authorize full image provisioning, not an upgrade
#   sudo ./install.sh --servo-port /dev/ttyUSB0  # detected Board; verified custom UART
#   sudo ./install.sh --board radxa-zero3w  # compatibility: assert detected identity, never override
#   sudo ./install.sh --camera imx219-cam1  # opt-in Orange Pi CAM1 kernel module preparation
#   ./install.sh --list-boards             # read-only, no root or components needed
#   ./install.sh --prepare-board --dry-run # read-only board preparation preview
#   sudo ./install.sh --prepare-board --servo-power-disconnected --reboot
#   sudo ./install.sh --with-d1-audio      # 维护用：安装时提前准备 D1 音频
#   sudo ./install.sh --prepare-audio      # 只准备 D1 音频，可加 --dry-run 预览
#   sudo ./install.sh --rollback-audio     # 撤销音频安装器添加的启动配置与驱动
#   sudo ./install.sh --rollback-last     # 手工回滚到上一次安装前的状态
#
# 幂等性：所有写操作都是"覆盖/链接"，重复跑结果一致；已存在的 auth.json 永不覆盖。
# 失败时：自动把 /etc 下改过的文件按备份还原、把本次新 enable 的服务关掉、恢复旧软链。
# =============================================================================
set -euo pipefail

readonly PROG="${0##*/}"
readonly SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
readonly REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
readonly COMPONENT_ROOT="${ZELUX_COMPONENT_ROOT:-$SCRIPT_DIR/components}"
readonly STATE_DIR="/var/lib/zelux"
readonly BACKUP_ROOT="$STATE_DIR/backup"
readonly OPT_ROOT="/opt/zelux"
readonly UNITS_ENABLED="zeluxd zelux-fand zelux-pwm-setupd zelux-robot-configd zelux-firstboot"
readonly -a HAT_AUDIO_UNITS=(zelux-hat-audio.path zelux-hat-audio.service)
readonly D1_AUDIO_ROOT="/usr/share/zelux/d1-audio"
readonly D1_AUDIO_OFFLINE="/etc/zelux/d1-audio-offline"

MODE="install"          # install | pack | rollback
DEV_MODE=0
OFFLINE=0
DEV_PACKAGE=0
OFFLINE_PKG=""
DO_DEPS=1
DO_RESTART=1
DO_FIRSTBOOT=0
DRY_RUN=0
ASSUME_YES=0
BOARD="auto"
BOARD_SERVO_PORT=""
BOARD_I2C_BUS=""
BOARD_ID=""
CAMERA=""
WITH_D1_AUDIO=0
PREPARE_POWER_ACK=0
PREPARE_REBOOT=0

board_args() {
    BOARD_ARGS=(--profiles "$SRC_ROOT/profiles/boards" --board "$BOARD")
    [ -z "$BOARD_SERVO_PORT" ] || BOARD_ARGS+=(--servo-port "$BOARD_SERVO_PORT")
    [ -z "$BOARD_I2C_BUS" ] || BOARD_ARGS+=(--i2c-bus "$BOARD_I2C_BUS")
}

board_check() {
    board_args
    local result
    result="$(python3 "$SRC_OVERLAY/usr/local/lib/zelux/board_profile.py" "${BOARD_ARGS[@]}" --check-identity)" || die "板卡配置预检失败；未写入配置"
    BOARD_ID="$(printf '%s' "$result" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')"
    log "板卡配置：$BOARD_ID（业务程序共用；本机配置不覆盖）"
}

TS="$(date +%Y%m%d-%H%M%S)"
BACKUP="$BACKUP_ROOT/$TS"
MANIFEST="$BACKUP/manifest.tsv"

SRC_ROOT=""             # 源根：仓库根，或解包后的包根
SRC_OVERLAY=""
SRC_UNITS=""
SRC_SOFTWARE=""
VERSION=""

TMP_EXTRACT=""
ROLLBACK_ARMED=0

log()  { printf '\033[1;36m[install]\033[0m %s\n' "$*" >&2; }
warn() { printf '\033[1;33m[install] !!\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[install] xx\033[0m %s\n' "$*" >&2; exit 1; }
step() { printf '\n\033[1;32m== %s\033[0m\n' "$*" >&2; }

usage() { sed -n '2,/^# 幂等性/{ /^# 幂等性/!p; }' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0; }

cleanup() {
    local rc=$?
    set +e
    # 只删自己 mktemp 出来的那种目录（防止变量被污染后删到别处）
    case "${TMP_EXTRACT:-}" in
        */zelux-offline.*) rm -rf --one-file-system -- "$TMP_EXTRACT" 2>/dev/null || true ;;
    esac
    if [ "$rc" -ne 0 ] && [ "$ROLLBACK_ARMED" -eq 1 ]; then
        printf '\033[1;31m[install] xx\033[0m 安装失败（%s），开始回滚…\n' "$rc" >&2
        do_rollback "$BACKUP" || warn "回滚没完整成功，备份在 $BACKUP（手工拷回去）"
    fi
    exit "$rc"
}
trap cleanup EXIT INT TERM

# ---------------------------------------------------------------- 参数
need_val() { [ "$2" -ge 2 ] || die "$1 需要一个值（看 --help）"; }

while [ $# -gt 0 ]; do
    case "$1" in
        --dev) DEV_MODE=1; shift ;;
        --offline)
            OFFLINE=1
            if [ $# -ge 2 ] && [ "${2#-}" = "$2" ]; then OFFLINE_PKG="$2"; shift; fi
            shift
            ;;
        --pack) MODE=pack; shift ;;
        --pack-dev) MODE=pack; DEV_PACKAGE=1; shift ;;
        --list-boards) MODE=boards; shift ;;
        --prepare-board) MODE=prepare-board; shift ;;
        --prepare-audio) MODE=prepare-audio; shift ;;
        --rollback-audio) MODE=rollback-audio; shift ;;
        --with-d1-audio) WITH_D1_AUDIO=1; shift ;;
        --servo-power-disconnected) PREPARE_POWER_ACK=1; shift ;;
        --reboot) PREPARE_REBOOT=1; shift ;;
        --rollback-last) MODE=rollback; shift ;;
        --no-deps) DO_DEPS=0; shift ;;
        --no-restart) DO_RESTART=0; shift ;;
        --no-firstboot) DO_FIRSTBOOT=0; shift ;;
        --image-firstboot) DO_FIRSTBOOT=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        --yes|-y) ASSUME_YES=1; shift ;;
        --board) need_val "$1" $#; BOARD="$2"; shift 2 ;;
        --camera) need_val "$1" $#; CAMERA="$2"; shift 2 ;;
        --servo-port) need_val "$1" $#; BOARD_SERVO_PORT="$2"; shift 2 ;;
        --i2c-bus) need_val "$1" $#; BOARD_I2C_BUS="$2"; shift 2 ;;
        -h|--help) usage ;;
        *) die "不认识的参数：$1（--help 看全部）" ;;
    esac
done

# ---------------------------------------------------------------- 源解析
resolve_src() {
    if [ "$OFFLINE" -eq 1 ]; then
        local pkg="$OFFLINE_PKG"
        if [ -z "$pkg" ]; then
            # 没给路径：按约定在脚本目录/当前目录找一个
            local v
            v="$(tr -d '[:space:]' < "$REPO_ROOT/image/VERSION" 2>/dev/null || true)"
            for cand in "$SCRIPT_DIR/zelux-duck-${v}-arm64.tar.gz" \
                        "./zelux-duck-${v}-arm64.tar.gz" \
                        "$SCRIPT_DIR/zelux-duck-"*"-arm64.tar.gz"; do
                if [ -n "$cand" ] && [ -f "$cand" ]; then pkg="$cand"; break; fi
            done
        elif [ ! -f "$pkg" ] && [ -f "$SCRIPT_DIR/$pkg" ]; then
            pkg="$SCRIPT_DIR/$pkg"
        fi
        [ -n "$pkg" ] && [ -f "$pkg" ] || die "--offline 但找不到离线包（试着给全路径：--offline ./zelux-duck-<ver>-arm64.tar.gz）"

        if [ -f "${pkg}.sha256" ]; then
            local want got
            want="$(awk '{print $1}' "${pkg}.sha256" | head -1)"
            got="$(sha256sum "$pkg" | awk '{print $1}')"
            [ "$want" = "$got" ] || die "离线包 sha256 不对（期望 $want，实际 $got）"
            log "离线包校验通过：$(basename "$pkg")"
        else
            warn "没有 ${pkg}.sha256，跳过校验（自己确认来源）"
        fi

        TMP_EXTRACT="$(mktemp -d "${TMPDIR:-/tmp}/zelux-offline.XXXXXX")"
        tar -xzf "$pkg" -C "$TMP_EXTRACT" || die "解包失败"
        local cand2
        cand2="$(find "$TMP_EXTRACT" -maxdepth 2 -type d -name overlay | head -1)"
        [ -n "$cand2" ] || die "包里没有 overlay/ 目录（包结构不对）"
        SRC_ROOT="$(dirname "$cand2")"
        log "离线源：$SRC_ROOT"
    else
        local cand3
        for cand3 in "$SCRIPT_DIR" "$REPO_ROOT" "$REPO_ROOT/image"; do
            if [ -d "$cand3/overlay" ]; then SRC_ROOT="$cand3"; break; fi
        done
        [ -n "$SRC_ROOT" ] || die "找不到 overlay 目录。请在仓库的 image/ 目录里跑，或用 --offline ./zelux-duck-<ver>-arm64.tar.gz"
    fi

    SRC_OVERLAY="$SRC_ROOT/overlay"
    [ -d "$SRC_OVERLAY" ] || die "找不到 $SRC_OVERLAY"

    # 单元目录：仓库里在 software/systemd，包里在 units/
    SRC_UNITS="$SRC_ROOT/units"
    [ -d "$SRC_UNITS" ] || SRC_UNITS="$COMPONENT_ROOT/software/systemd"
    [ -d "$SRC_UNITS" ] || SRC_UNITS="$SRC_ROOT/../software/systemd"
    [ -d "$SRC_UNITS" ] || die "找不到 systemd 单元目录（units/ 或 software/systemd）"

    # 软件目录：包里 $SRC_ROOT/software，仓库里 $SRC_ROOT/../software
    SRC_SOFTWARE="$SRC_ROOT/software"
    [ -d "$SRC_SOFTWARE" ] || SRC_SOFTWARE="$COMPONENT_ROOT/software"
    [ -d "$SRC_SOFTWARE" ] || SRC_SOFTWARE="$SRC_ROOT/../software"
    [ -d "$SRC_SOFTWARE" ] || die "找不到 software 目录"

    VERSION=""
    for cand3 in "$SRC_ROOT/VERSION" "$SRC_ROOT/../image/VERSION" "$SCRIPT_DIR/VERSION"; do
        if [ -f "$cand3" ]; then VERSION="$(tr -d '[:space:]' < "$cand3")"; break; fi
    done
    [ -n "$VERSION" ] || die "找不到 VERSION 文件"
}

# ---------------------------------------------------------------- 打包（开发机用）
do_pack() {
    if [ "$DEV_PACKAGE" -eq 0 ]; then
        [ -f "$COMPONENT_ROOT/full-release.json" ] || die "标准发行包必须包含模型、依赖和发布清单；维护者请运行 python3 tools/full_release.py（不完整开发包使用 --pack-dev）"
        "${ZELUX_PYTHON:-python3}" "$SCRIPT_DIR/tools/full_release.py" --verify "$COMPONENT_ROOT"
    fi
    "${ZELUX_PYTHON:-python3}" "$SCRIPT_DIR/tools/robotd_component.py" verify --source "$COMPONENT_ROOT/robotd" --lock "$COMPONENT_ROOT/components.lock.yaml"
    "${ZELUX_PYTHON:-python3}" "$SCRIPT_DIR/tools/policy_component.py" verify --source "$COMPONENT_ROOT/policies" --robotd "$COMPONENT_ROOT/robotd" --lock "$COMPONENT_ROOT/components.lock.yaml"
    [ -d "$SCRIPT_DIR/overlay" ] || die "--pack 要在镜像仓库里跑（找不到 overlay）"
    [ -d "$COMPONENT_ROOT/software/zeluxd" ] || die "缺少 components；先运行 tools/assemble-components.sh"
    VERSION="$(tr -d '[:space:]' < "$SCRIPT_DIR/VERSION")"
    local stage name out
    stage="$(mktemp -d "${TMPDIR:-/tmp}/zelux-pack.XXXXXX")"
    name="zelux-duck-${VERSION}"
    mkdir -p "$stage/$name"
    mkdir -p "$stage/$name/overlay"
    tar -C "$SCRIPT_DIR/overlay" --exclude=__pycache__ --exclude='*.pyc' -cf - . | tar -C "$stage/$name/overlay" -xf -
    # Board setup also runs from the extracted offline archive.
    mkdir -p "$stage/$name/tools" "$stage/$name/device-tree"
    cp "$SCRIPT_DIR/tools/robotd_component.py" "$SCRIPT_DIR/tools/prepare-robot-sounds.py" "$stage/$name/tools/"
    cp "$SCRIPT_DIR/tools/policy_component.py" "$stage/$name/tools/"
    cp "$SCRIPT_DIR/tools/full_release.py" "$stage/$name/tools/"
    cp "$SCRIPT_DIR/tools/collect-board-info.py" "$stage/$name/tools/"
    cp "$SCRIPT_DIR/tools/prepare-orangepi-uart.py" "$stage/$name/tools/"
    cp "$SCRIPT_DIR/tools/migrate-board-config.py" "$stage/$name/tools/"
    cp "$SCRIPT_DIR/tools/repair-policy-config.py" "$stage/$name/tools/"
    cp "$SCRIPT_DIR/tools/prepare-camera.py" "$stage/$name/tools/"
    cp "$SCRIPT_DIR/tools/camera-diagnostics.py" "$stage/$name/tools/"
    cp "$SCRIPT_DIR/tools/check-audio-owner.py" "$stage/$name/tools/"
    install -Dm0644 "$SCRIPT_DIR/config/camera/imx219-sunxi.modules" "$stage/$name/config/camera/imx219-sunxi.modules"
    cp "$SCRIPT_DIR/tools/stage-d1-audio.py" "$stage/$name/tools/"
    "${ZELUX_PYTHON:-python3}" "$SCRIPT_DIR/tools/stage-d1-audio.py" --output "$stage/$name"
    mkdir -p "$stage/$name/docs"
    for doc in full-release.md board-initialization.md orangepi-camera.md hat-layer-implementation.md "release-notes-$VERSION.md"; do
        cp "$SCRIPT_DIR/docs/$doc" "$stage/$name/docs/"
    done
    mkdir -p "$stage/$name/profiles"
    cp -a "$SCRIPT_DIR/profiles/boards" "$stage/$name/profiles/boards"
    cp -a "$SCRIPT_DIR/profiles/hats" "$stage/$name/profiles/hats"
    cp "$COMPONENT_ROOT/components.lock.yaml" "$stage/$name/components.lock.yaml"
    cp -a "$COMPONENT_ROOT/robotd" "$stage/$name/robotd"
    if [ -d "$COMPONENT_ROOT/policies" ]; then
        cp -a "$COMPONENT_ROOT/policies" "$stage/$name/policies"
    fi
    install -m 0755 "$SCRIPT_DIR/tools/build-pwm-overlays.sh" "$stage/$name/tools/build-pwm-overlays.sh"
    cp -a "$SCRIPT_DIR/device-tree/overlays/." "$stage/$name/device-tree/overlays/"
    if [ "$DEV_PACKAGE" -eq 0 ]; then
        mkdir -p "$stage/$name/overlay/opt/zelux/wheels"
        cp "$COMPONENT_ROOT/wheels/"*.whl "$stage/$name/overlay/opt/zelux/wheels/"
    fi
    # Normalize Linux boot executables in the artifact, leaving the source checkout untouched.
    for script in "$stage/$name/overlay/usr/local/bin/"* "$stage/$name/overlay/usr/local/sbin/"*; do
        [ ! -f "$script" ] || sed -i 's/\r$//' "$script"
    done
    cp -a "$COMPONENT_ROOT/software/systemd" "$stage/$name/units"
    mkdir -p "$stage/$name/software"
    # 不带 __pycache__ / 本地状态：包里只放要跑的东西
    tar -C "$COMPONENT_ROOT/software" \
        --exclude='__pycache__' --exclude='*.pyc' --exclude='.pytest_cache' --exclude='var' \
        -cf - . | tar -C "$stage/$name/software" -xf -
    printf '%s\n' "$VERSION" > "$stage/$name/VERSION"
    cp "$SCRIPT_DIR/install.sh" "$stage/$name/install.sh" 2>/dev/null || true
    chmod 755 "$stage/$name/install.sh" 2>/dev/null || true
    if [ "$DEV_PACKAGE" -eq 0 ]; then
        "${ZELUX_PYTHON:-python3}" "$SCRIPT_DIR/tools/full_release.py" --seal-package "$stage/$name" \
            --provenance "$COMPONENT_ROOT/full-release.json"
    else
        printf 'Developer package: not a complete end-user release.\n' > "$stage/$name/DEVELOPMENT-PACKAGE.txt"
    fi
    out="$PWD/${name}-arm64.tar.gz"
    [ "$DEV_PACKAGE" -eq 0 ] || out="$PWD/${name}-dev-arm64.tar.gz"
    tar -C "$stage" -czf "$out" "$name" || die "打包失败"
    ( cd "$(dirname "$out")" && sha256sum "$(basename "$out")" > "$(basename "$out").sha256" )
    case "$stage" in
        */zelux-pack.*) rm -rf --one-file-system -- "$stage" 2>/dev/null || true ;;
    esac
    log "打包完成：$out"
    log "校验：$(cat "$out.sha256")"
    log "现场用法：sudo ./install.sh --offline $out"
}

# Standard releases ship application wheels. OS packages are installed on demand,
# never fetched in --offline or --dry-run mode, and never on an active robot.
release_prerequisites() {
    [ "$(uname -m)" = aarch64 ] || die "标准安装包仅支持 ARM64"
    [ -r /etc/os-release ] || die "无法识别目标系统"
    local os_id os_version
    os_id="$(. /etc/os-release; printf '%s' "${ID:-}")"
    os_version="$(. /etc/os-release; printf '%s' "${VERSION_ID:-}")"
    [ "$os_id" = debian ] && [ "$os_version" = 13 ] || die "本标准包仅验收 Debian 13 / Armbian trixie；不会向其他系统强装依赖"
    [ "$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')" = 3.13 ] || die "标准包需要系统 Python 3.13"
    if systemctl is-active --quiet robotd.service; then
        die "robotd 正在运行；请先安全停机，不会自动停止机器人来安装系统依赖"
    fi
    local missing=() package
    for package in python3-venv python3-pip rsync binutils psmisc device-tree-compiler libudev1 libssl3t64 libstdc++6 ffmpeg v4l-utils; do
        if ! dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -qx 'install ok installed'; then
            missing+=("$package")
        fi
    done
    [ "${#missing[@]}" -gt 0 ] || return 0
    if [ "$OFFLINE" -eq 1 ] || [ "$DRY_RUN" -eq 1 ] || [ "$DO_DEPS" -eq 0 ]; then
        die "缺少基础系统依赖：${missing[*]}。离线、预览和 --no-deps 模式需预装依赖"
    fi
    confirm "安装基础系统依赖（需要联网，不编译源码）：${missing[*]}？" || die "已取消"
    apt-get update
    apt-get install -y --no-install-recommends "${missing[@]}"
}

prepare_power_authority() {
    local mode=install
    if [ "$DRY_RUN" -eq 1 ] || [ "$DO_DEPS" -eq 0 ]; then
        mode=check
    elif [ "$OFFLINE" -eq 1 ]; then
        mode=offline
    fi
    python3 "$SRC_OVERLAY/usr/local/sbin/zelux-power-deps" "$mode" || \
        warn "Studio 主控重启和关机暂不可用；可在主控联网后运行 sudo /usr/local/sbin/zelux-power-deps install"
}

# ---------------------------------------------------------------- 前置检查
check_preflight() {
    [ "$(id -u)" -eq 0 ] || die "要 root：sudo $PROG"
    [ -d /run/systemd/system ] || die "这台机器不是 systemd 启动的（容器？），装不了服务"
    command -v systemctl >/dev/null 2>&1 || die "没有 systemctl"
    command -v rsync >/dev/null 2>&1 || die "没有 rsync：apt install rsync"
    command -v readelf >/dev/null 2>&1 || die "robotd 依赖验证需要 readelf：apt install binutils"

    local arch
    arch="$(uname -m)"
    case "$arch" in
        aarch64|arm64) ;;
        *) die "当前架构是 $arch；公共运行时仅支持 aarch64/arm64" ;;
    esac
    if [ -r /etc/os-release ]; then
        # 注意：必须在子 shell 里读。/etc/os-release 也有 VERSION=，直接 source 会把
        # 安装版本号覆盖成 "13 (trixie)" 这种系统版本，版本目录名跟着变形。
        local os_id os_pretty
        os_id="$(. /etc/os-release 2>/dev/null; printf '%s' "${ID:-}")"
        os_pretty="$(. /etc/os-release 2>/dev/null; printf '%s' "${PRETTY_NAME:-未知}")"
        [ "$os_id" = "debian" ] || warn "系统是 $os_pretty，不是 Debian（脚本按 bookworm 写）"
    fi

    # 全新板子上 /opt/zelux/current 不存在，注意不能让它把 set -e 触发成静默退出
    if [ -d "$OPT_ROOT" ] && [ -e "$OPT_ROOT/current" ]; then
        log "检测到已有安装，按升级处理（旧版本目录会保留）"
    fi
}

confirm() {
    [ "$ASSUME_YES" -eq 1 ] && return 0
    printf '%s [y/N] ' "$1" >&2
    local ans=""
    read -r ans || true
    case "$ans" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

# ---------------------------------------------------------------- 备份 / 回滚
record_absent() {
    local path="$1"
    printf 'absent\t%s\n' "$path" >> "$MANIFEST"
}

backup_file() {
    local path="$1"
    # The board renderer runs before the overlay; retain the original backup exactly once.
    if [ -f "$MANIFEST" ] && awk -F '\t' -v p="$path" '$2 == p {found=1} END {exit !found}' "$MANIFEST"; then
        return 0
    fi
    if [ -e "$path" ] || [ -L "$path" ]; then
        mkdir -p "$BACKUP$(dirname "$path")"
        cp -a "$path" "$BACKUP$path" || die "备份 $path 失败"
        printf 'file\t%s\n' "$path" >> "$MANIFEST"
    else
        record_absent "$path"
    fi
}

# 只允许回滚 /etc /usr/local /opt/zelux /var/lib/zelux-fan 下的路径（防手滑）
path_allowed() {
    case "$1" in
        /etc/*|/usr/local/*|/usr/share/zelux/boards/*|/usr/share/zelux/hats/*|"$D1_AUDIO_ROOT"/*|"$OPT_ROOT"/*|/var/lib/zelux-fan/*|/opt/robot/daemon/current|/opt/robot/policies/current|/usr/lib/sysusers.d/zelux-robot.conf) return 0 ;;
        *) return 1 ;;
    esac
}

backup_motion_components() {
    backup_file /opt/robot/daemon/current
    backup_file /etc/systemd/system/robotd.service
    backup_file /etc/systemd/system/robotd.service.d/20-zelux-runtime.conf
    backup_file /usr/local/bin/robotctl
    backup_file /etc/robot/robotd.toml
    backup_file /opt/robot/policies/current
    backup_file /usr/lib/sysusers.d/zelux-robot.conf
}

# Snapshot enablement separately from whether a unit is running. Field two can
# be "enabled-runtime", in which case rollback must not persist it across boots.
save_audio_unit() {
    local unit="$1" enabled active=no
    enabled="$(systemctl is-enabled "$unit" 2>/dev/null)" || true
    if systemctl is-active --quiet "$unit"; then active=yes; fi
    printf '%s %s\n' "${enabled:-not-found}" "$active" > "$BACKUP/$unit.state"
}

retire_audio_unit() {
    local unit="$1" enabled active
    read -r enabled active < "$BACKUP/$unit.state"
    case "$enabled" in
        enabled) systemctl disable "$unit" || die "无法禁用 $unit" ;;
        enabled-runtime) systemctl disable --runtime "$unit" || die "无法禁用临时单元 $unit" ;;
    esac
    if [ "$active" = yes ]; then systemctl stop "$unit" || die "无法停止 $unit"; fi
}

migrate_audio_units() {
    [ -f "$SRC_SOFTWARE/zeluxd/host_audio.py" ] || return 0
    save_audio_unit zeluxd.service
    save_audio_unit zelux-wakeword.service
    save_audio_unit zelux-local-ai.service
    retire_audio_unit zelux-wakeword.service
    # The reference stack used this same name for a different HTTP supervisor.
    local fragment
    fragment="$(systemctl show -p FragmentPath --value zelux-local-ai.service 2>/dev/null)" || true
    if [ -f "$fragment" ] && grep -Fq zelux_local_ai_supervisor.py "$fragment"; then
        retire_audio_unit zelux-local-ai.service
    fi
}

restore_audio_unit() {
    local unit="$1" state="$2" enabled active
    [ -f "$state" ] || return 0
    read -r enabled active < "$state"
    case "$enabled" in
        enabled) systemctl enable "$unit" || return 1 ;;
        enabled-runtime) systemctl enable --runtime "$unit" || return 1 ;;
        disabled|not-found)
            if systemctl is-enabled --quiet "$unit" 2>/dev/null; then
                systemctl disable "$unit" || return 1
            fi ;;
    esac
    if [ "$active" = yes ]; then systemctl start "$unit" || return 1; fi
    return 0
}

do_rollback() {
    local backup="$1"
    local manifest="$backup/manifest.tsv"
    [ -f "$manifest" ] || { warn "没有备份清单：$manifest"; return 1; }
    local kind path u restore_failed=0
    if [ -f "$backup/zeluxd.service.state" ]; then
        if systemctl is-active --quiet robotd.service; then
            warn "回滚前请先按维护流程停止 robotd.service，避免两个版本同时运行"
            return 1
        fi
        for u in zeluxd.service zelux-local-ai.service; do
            if systemctl is-active --quiet "$u"; then systemctl stop "$u" || return 1; fi
        done
        # A user may have enabled the newly installed optional model server.
        # Remove its wants link while the unit file still exists.
        if grep -Eq '^(disabled|not-found) ' "$backup/zelux-local-ai.service.state" &&
            systemctl is-enabled --quiet zelux-local-ai.service 2>/dev/null; then
            systemctl disable zelux-local-ai.service || return 1
        fi
    fi
    if [ -f "$backup/hat-audio-enabled-before.txt" ]; then
        for u in "${HAT_AUDIO_UNITS[@]}"; do
            if ! grep -Fxq "$u" "$backup/hat-audio-enabled-before.txt"; then
                systemctl disable --now "$u" >/dev/null 2>&1 || true
            fi
        done
    fi
    # 倒序还原：先还原后写的，语义上更接近"退回原样"
    while IFS=$'\t' read -r kind path; do
        [ -n "${path:-}" ] || continue
        path_allowed "$path" || { warn "跳过不在白名单里的路径：$path"; continue; }
        case "$kind" in
            file)
                if [ -e "$backup$path" ] || [ -L "$backup$path" ]; then
                    mkdir -p "$(dirname "$path")"
                    # 先删：目标可能是个指向目录的软链，cp -a 会顺着它往里拷
                    rm -f -- "$path"
                    if ! cp -a "$backup$path" "$path"; then warn "还原 $path 失败"; restore_failed=1; fi
                else
                    warn "备份文件缺失 $path"
                    restore_failed=1
                fi
                ;;
            absent)
                if [ -f "$path" ] || [ -L "$path" ]; then
                    if rm -f -- "$path"; then log "已删除新增文件 $path"; else restore_failed=1; fi
                fi
                ;;
            *)
                warn "清单里有不认识的类型：$kind"
                ;;
        esac
    done < <(tac "$manifest" 2>/dev/null || cat "$manifest")
    [ "$restore_failed" -eq 0 ] || return 1
    # 本次新 enable 的服务要关掉（原来就开着的就别动）
    if [ -f "$backup/enabled-before.txt" ]; then
        local u
        for u in $UNITS_ENABLED; do
            if ! grep -qx "$u" "$backup/enabled-before.txt" 2>/dev/null; then
                systemctl disable --now "$u.service" >/dev/null 2>&1 || true
                log "已关闭本次新开的服务：$u"
            fi
        done
    fi
    systemctl daemon-reload 2>/dev/null || true
    if [ -f "$backup/zeluxd.service.state" ]; then
        systemctl daemon-reload || return 1
        restore_audio_unit zelux-local-ai.service "$backup/zelux-local-ai.service.state" || return 1
        restore_audio_unit zeluxd.service "$backup/zeluxd.service.state" || return 1
        restore_audio_unit zelux-wakeword.service "$backup/zelux-wakeword.service.state" || return 1
        python3 "$SCRIPT_DIR/tools/prepare-robot-sounds.py" rollback --receipt "$backup/sounds-created.json" || return 1
    fi
    log "回滚完成（备份留在 $backup）"
    return 0
}

# ---------------------------------------------------------------- 安装
install_files() {
    local rel
    step "备份将被覆盖的文件"
    mkdir -p "$BACKUP" "$BACKUP_ROOT"
    touch "$MANIFEST"
    chmod 700 "$BACKUP_ROOT" "$BACKUP" 2>/dev/null || true

    # overlay 里所有文件 + 单元文件，逐个记进清单
    ( cd "$SRC_OVERLAY" && find . -type f -print ) | while IFS= read -r rel; do
        rel="${rel#./}"
        case "$rel" in
            opt/zelux/README.md) continue ;;    # 占位说明，不用备份
            */__pycache__/*|*.pyc) continue ;;
        esac
        printf '%s\n' "/$rel"
    done > "$BACKUP/planned.txt"
    local f
    for f in "$SRC_UNITS"/*.service; do
        [ -e "$f" ] || continue
        printf '%s\n' "/etc/systemd/system/$(basename "$f")" >> "$BACKUP/planned.txt"
    done
    python3 "$SRC_ROOT/tools/stage-d1-audio.py" --list | sed "s#^#$D1_AUDIO_ROOT/#" >> "$BACKUP/planned.txt"
    printf '%s\n' "$D1_AUDIO_OFFLINE" >> "$BACKUP/planned.txt"

    while IFS= read -r rel; do
        [ -n "$rel" ] || continue
        backup_file "$rel"
    done < "$BACKUP/planned.txt"
    # Backup fan inventory for migration rollback
    backup_file "/var/lib/zelux-fan/inventory.json"
    backup_file "/usr/local/sbin/zelux-board-init"
    backup_file "/usr/local/sbin/zelux-config-migrate"
    backup_file "/etc/zelux/image-firstboot.enabled"
    for f in "$SRC_ROOT/profiles/boards/"*.json; do
        backup_file "/usr/share/zelux/boards/$(basename "$f")"
    done
    for f in "$SRC_ROOT/profiles/hats/"*.json; do
        backup_file "/usr/share/zelux/hats/$(basename "$f")"
    done
    ROLLBACK_ARMED=1
    log "已备份 $(grep -c '^file' "$MANIFEST" 2>/dev/null || echo 0) 个文件到 $BACKUP"

    step "写入 overlay（/etc /usr/local）"
    # Exclude zelux.toml from rsync to preserve user PWM mappings during upgrade.
    # The template config is installed below only if the file doesn't already exist.
    rsync -aHAX --chown=0:0 --chmod=go-w \
        --exclude 'opt/zelux/README.md' \
        --exclude 'etc/NetworkManager/system-connections/' \
        --exclude 'etc/zelux/zelux.toml' \
        --exclude 'etc/udev/rules.d/99-zelux.rules' \
        --exclude '__pycache__/' --exclude '*.pyc' \
        "$SRC_OVERLAY/" "/"
    # A package may have been assembled from a Windows checkout. Normalize installed copies so
    # a subsequent service start cannot fail because of a CRLF shebang.
    for script in "$SRC_OVERLAY/usr/local/bin/"* "$SRC_OVERLAY/usr/local/sbin/"*; do
        [ ! -f "$script" ] || sed -i 's/\r$//' "/${script#"$SRC_OVERLAY/"}"
    done
    install -D -m 0755 "$SRC_ROOT/tools/build-pwm-overlays.sh" /usr/local/libexec/zelux-build-pwm-overlays
    install -D -m 0755 "$SRC_ROOT/tools/prepare-orangepi-uart.py" /usr/local/sbin/zelux-board-init
    sed -i 's/\r$//' /usr/local/sbin/zelux-board-init
    install -D -m 0755 "$SRC_ROOT/tools/migrate-board-config.py" /usr/local/sbin/zelux-config-migrate
    sed -i 's/\r$//' /usr/local/sbin/zelux-config-migrate
    mkdir -p /usr/share/zelux/boards
    cp "$SRC_ROOT/profiles/boards/"*.json /usr/share/zelux/boards/
    mkdir -p /usr/share/zelux/hats
    cp "$SRC_ROOT/profiles/hats/"*.json /usr/share/zelux/hats/
    python3 "$SRC_ROOT/tools/stage-d1-audio.py" --output "$D1_AUDIO_ROOT"
    if [ "$OFFLINE" -eq 1 ] || [ "$DO_DEPS" -eq 0 ]; then
        install -m 0644 /dev/null "$D1_AUDIO_OFFLINE"
    else
        rm -f -- "$D1_AUDIO_OFFLINE"
    fi

    # Install template config only for brand-new installs (preserve existing user config)
    if [ ! -f "/etc/zelux/zelux.toml" ]; then
        mkdir -p /etc/zelux
        if [ -f "$SRC_OVERLAY/etc/zelux/zelux.toml" ]; then
            install -D -m 0644 "$SRC_OVERLAY/etc/zelux/zelux.toml" "/etc/zelux/zelux.toml"
            log "已安装默认配置 /etc/zelux/zelux.toml"
        fi
    else
        log "保留现有配置 /etc/zelux/zelux.toml（升级不覆盖）"
    fi

    step "写入 systemd 单元（以 software/systemd 为准）"
    for f in "$SRC_UNITS"/*.service; do
        [ -e "$f" ] || continue
        install -D -m 0644 "$f" "/etc/systemd/system/$(basename "$f")"
    done

    step "安装软件到 $OPT_ROOT/releases/$VERSION"
    local rel_dir="$OPT_ROOT/releases/$VERSION"
    mkdir -p "$rel_dir/software" "$OPT_ROOT/releases"
    rsync -aHAX --numeric-ids \
        --exclude '__pycache__/' --exclude '*.pyc' --exclude '.pytest_cache/' --exclude 'var/' \
        "$SRC_SOFTWARE/" "$rel_dir/software/"
    if { [ "$BOARD_ID" = "radxa-zero3w" ] || [ "$BOARD_ID" = "orangepi-zero3w" ]; } && [ -d "$SRC_ROOT/device-tree/overlays" ] && [ -f /boot/armbianEnv.txt ]; then
        command -v dtc >/dev/null 2>&1 || die "设备树配置需要 dtc；请先安装 device-tree-compiler"
        /usr/local/libexec/zelux-build-pwm-overlays /boot / "$SRC_ROOT/device-tree/overlays"
    fi
    if [ ! -d "$rel_dir/software/web" ]; then
        mkdir -p "$rel_dir/software/web"
        printf '<!doctype html><meta charset="utf-8"><title>ZELUX</title><body style="font:16px system-ui;background:#0B0F14;color:#F6F8FA;padding:40px"><h1 style="color:#00D8A0">ZELUX Duck Studio</h1><p>后端在跑，但这台机器上没有前端文件（software/web）。</p></body>\n' \
            > "$rel_dir/software/web/index.html"
        warn "没有 software/web，放了占位页"
    fi
    backup_file "$OPT_ROOT/VERSION"
    printf '%s\n' "$VERSION" > "$OPT_ROOT/VERSION"

    if [ "$DEV_MODE" -eq 1 ]; then
        # 开发模式：current 指向真实仓库，改一行代码 restart 就能看到
        backup_file "$OPT_ROOT/current"
        mkdir -p "$OPT_ROOT/dev"
        ln -sfn "$SRC_SOFTWARE" "$OPT_ROOT/dev/software"
        ln -sfn "$OPT_ROOT/dev" "$OPT_ROOT/current"
        log "开发模式：$OPT_ROOT/current -> $SRC_SOFTWARE"
    else
        backup_file "$OPT_ROOT/current"
        ln -sfn "releases/$VERSION" "${OPT_ROOT}/current"
    fi
}

apply_perms() {
    local f
    chmod 755 /usr/local/bin /usr/local/sbin 2>/dev/null || true
    for f in /usr/local/bin/* /usr/local/sbin/*; do
        [ -f "$f" ] || continue
        chmod 755 "$f"
    done
    chmod 644 /etc/zelux/zelux.toml 2>/dev/null || true
    for f in /etc/systemd/system/*.service; do
        [ -f "$f" ] && chmod 644 "$f"
    done
    for f in /etc/NetworkManager/system-connections/*.nmconnection; do
        [ -f "$f" ] || continue
        chmod 600 "$f"
        chown 0:0 "$f" 2>/dev/null || true
    done
    chmod 644 /etc/udev/rules.d/99-zelux.rules 2>/dev/null || true
    chmod 644 /etc/polkit-1/rules.d/49-zelux.rules 2>/dev/null || true
    chmod 644 /etc/tmpfiles.d/zelux.conf 2>/dev/null || true
}

ensure_user() {
    step "用户与分组"
    # Shared IPC group used by robotd's IMU socket. Create it here too so the Studio service
    # remains startable when the device image is installed before the separate robotd release.
    if ! getent group robot >/dev/null 2>&1; then
        groupadd -r robot 2>/dev/null || warn "创建 robot 组失败；robotd IMU IPC 将不可用"
    fi
    if id zelux >/dev/null 2>&1; then
        log "zelux 用户已存在"
    else
        useradd --user-group --shell /bin/bash --comment "ZELUX Duck Studio" --create-home zelux \
            || die "建用户 zelux 失败"
        log "已建 zelux 用户（暂时没有口令，首启会设）"
    fi
    local g
    for g in gpio i2c spi dialout video audio netdev plugdev; do
        if getent group "$g" >/dev/null 2>&1; then
            usermod -a -G "$g" zelux 2>/dev/null || warn "加组 $g 失败"
        else
            groupadd -r "$g" 2>/dev/null && usermod -a -G "$g" zelux 2>/dev/null || true
        fi
    done
    mkdir -p "$STATE_DIR/models" "$STATE_DIR/shots" "$STATE_DIR/backup"
    chown zelux:zelux "$STATE_DIR" "$STATE_DIR/models" "$STATE_DIR/shots" 2>/dev/null || true
    chmod 750 "$STATE_DIR"
    chmod 700 "$STATE_DIR/backup" 2>/dev/null || true
    # Fan inventory directory (root-owned, managed by zelux-fand)
    mkdir -p /var/lib/zelux-fan
    chmod 755 /var/lib/zelux-fan 2>/dev/null || true
    mkdir -p /var/lib/zelux-pwm-setup
    chown root:root /var/lib/zelux-pwm-setup
    chmod 700 /var/lib/zelux-pwm-setup
}

configure_network() {
    if [ "$DO_FIRSTBOOT" -eq 0 ]; then
        log "增量安装：保留现有网络连接与主机名，不执行镜像网络初始化"
        return 0
    fi
    local connection
    for connection in "$SRC_OVERLAY/etc/NetworkManager/system-connections/"*.nmconnection; do
        [ -f "$connection" ] || continue
        if [ ! -e "/etc/NetworkManager/system-connections/$(basename "$connection")" ]; then
            install -D -m 0600 "$connection" "/etc/NetworkManager/system-connections/$(basename "$connection")"
        fi
    done
    if ! command -v nmcli >/dev/null 2>&1; then
        warn "没有 nmcli：跳过热点连接文件（WiFi 兜底不可用）"
        return 0
    fi
    step "让 NetworkManager 认新连接"
    nmcli connection reload 2>/dev/null || warn "nmcli connection reload 失败"
    if ! nmcli -t -f NAME connection show 2>/dev/null | grep -qx 'zelux-ap'; then
        warn "zelux-ap 没被加载：检查 /etc/NetworkManager/system-connections/zelux-ap.nmconnection 权限（要 0600）"
    fi
    if ! command -v dnsmasq >/dev/null 2>&1; then
        warn "没有 dnsmasq-base：热点开了也不会发 IP。apt install -y dnsmasq-base（有网时）"
    fi
}

enable_services() {
    step "打开服务"
    systemctl daemon-reload || die "daemon-reload 失败"
    local u
    # 记下装之前的状态：回滚时只关掉"本次新开"的，别把用户原来开着的服务关了
    : > "$BACKUP/enabled-before.txt"
    for u in $UNITS_ENABLED; do
        if systemctl is-enabled --quiet "$u.service" 2>/dev/null; then
            printf '%s\n' "$u" >> "$BACKUP/enabled-before.txt"
        fi
    done
    for u in $UNITS_ENABLED; do
        if [ "$u" = "zelux-firstboot" ] && [ "$DO_FIRSTBOOT" -eq 0 ]; then continue; fi
        systemctl enable "$u.service" >/dev/null 2>&1 || warn "enable $u 失败"
    done
    : > "$BACKUP/hat-audio-enabled-before.txt"
    for u in "${HAT_AUDIO_UNITS[@]}"; do
        if systemctl is-enabled --quiet "$u"; then
            printf '%s\n' "$u" >> "$BACKUP/hat-audio-enabled-before.txt"
        fi
    done
    systemctl enable "${HAT_AUDIO_UNITS[@]}" || die "无法启用 D1 音频部署服务"
    systemctl restart zelux-fand.service || warn "zelux-fand 起不来（风扇会不转，看 journal）"
    systemctl restart zelux-pwm-setupd.service || warn "zelux-pwm-setupd 起不来（Studio 不能自动配置 PWM overlay）"
    systemctl restart zelux-robot-configd.service || warn "zelux-robot-configd 起不来（Studio 不能离线配置舵机协议）"
    if [ "$DO_RESTART" -eq 1 ]; then
        systemctl restart zeluxd.service || warn "zeluxd 重启失败"
    fi
}

run_firstboot() {
    [ "$DO_FIRSTBOOT" -eq 1 ] || { log "--no-firstboot：跳过"; return 0; }
    if [ -e "$STATE_DIR/.initialized" ]; then
        log "已经初始化过，跳过首启逻辑"
        return 0
    fi
    step "显式镜像初始化（口令 / hostname / 扩容 / WiFi 兜底）"
    touch /etc/zelux/image-firstboot.enabled
    if [ -x /usr/local/bin/zelux-firstboot ]; then
        ZELUX_FIRSTBOOT_SKIP_POWER_DEPS=1 ZELUX_FIRSTBOOT_START_AGENT=0 /usr/local/bin/zelux-firstboot || die "首启初始化未完成，请检查日志与备份"
    fi
}

verify() {
    [ "$DO_RESTART" -eq 1 ] || { log "--no-restart：跳过健康检查"; return 0; }
    step "健康检查"
    local i
    for i in $(seq 1 25); do
        if systemctl is-active --quiet zeluxd.service; then
            log "zeluxd 在跑"
            break
        fi
        sleep 1
        if [ "$i" -eq 25 ]; then
            warn "zeluxd 25 秒内没起来，最近日志："
            journalctl -u zeluxd.service -n 30 --no-pager 2>/dev/null >&2 || true
            return 1
        fi
    done
    if command -v curl >/dev/null 2>&1; then
        local port
        port="$(/usr/local/bin/zeluxd-run --print-env 2>/dev/null | awk -F= '/^ZELUX_PORT=/{print $2}')"
        port="${port:-8000}"
        if curl -fsS --max-time 5 "http://127.0.0.1:${port}/" >/dev/null 2>&1; then
            log "HTTP :${port} 有响应"
        else
            warn "HTTP :${port} 没响应（可能是前端缺文件，或还在启动）"
        fi
    fi
    return 0
}

summary() {
    local ip port
    ip="$(ip -4 -o addr show scope global 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -1 || true)"
    port="$(/usr/local/bin/zeluxd-run --print-env 2>/dev/null | awk -F= '/^ZELUX_PORT=/{print $2}')"
    port="${port:-8000}"
    cat >&2 <<EOF

================== 安装完成 ==================
版本      : $VERSION
软件目录  : $OPT_ROOT/current -> $(readlink -f "$OPT_ROOT/current" 2>/dev/null || echo "?")
备份      : $BACKUP
服务      : systemctl status zeluxd zelux-fand
网页      : $(if [ -n "$ip" ]; then echo "http://${ip}:${port}"; else echo "还没拿到 IP：zelux-wifi status"; fi)
口令      : 见 /etc/zelux/zelux.toml 的 [system].password（默认 zelux，登录后请改）
风扇      : fanctl --status    （root 助手：/run/zelux/fan.sock）
ToF       : zelux-tof-install  （只是想看：加 --check 效果一样，默认就是诊断）
升级      : sudo zelux-deps && sudo systemctl restart zeluxd
回滚      : sudo $PROG --rollback-last
==============================================
EOF
}

# ---------------------------------------------------------------- 主流程
run_audio() {
    local source="$1"
    shift
    local audio_args=("$@")
    [ "$OFFLINE" -eq 0 ] && [ "$DO_DEPS" -eq 1 ] || audio_args+=(--no-deps)
    "${ZELUX_PYTHON:-python3}" "$source/tools/install-orangepi-audio.py" "${audio_args[@]}"
}

main() {
    [ -z "$CAMERA" ] || { [ "$CAMERA" = "imx219-cam1" ] && [ "$MODE" = "install" ]; } || die "--camera 仅支持安装时选择 imx219-cam1"
    [ "$WITH_D1_AUDIO" -eq 0 ] || [ "$MODE" = install ] || die "--with-d1-audio 只用于完整安装"
    if [ "$WITH_D1_AUDIO" -eq 1 ] || [ "$MODE" = prepare-audio ] || [ "$MODE" = rollback-audio ]; then
        [ "$BOARD" = auto ] || [ "$BOARD" = orangepi-zero3w ] || die "本音频配置仅支持 Orange Pi Zero 3W"
    fi
    if [ "$MODE" != "prepare-board" ] && [ "$MODE" != "prepare-audio" ] && { [ "$PREPARE_POWER_ACK" -eq 1 ] || [ "$PREPARE_REBOOT" -eq 1 ]; }; then
        die "--servo-power-disconnected / --reboot 只用于 --prepare-board 或 --prepare-audio"
    fi
    if [ "$MODE" = prepare-audio ] || [ "$MODE" = rollback-audio ]; then
        local audio_source="$SCRIPT_DIR" audio_args=()
        if [ -n "$OFFLINE_PKG" ]; then resolve_src; audio_source="$SRC_ROOT"; fi
        [ "$DRY_RUN" -eq 0 ] || audio_args+=(--dry-run)
        [ "$MODE" != rollback-audio ] || audio_args+=(--rollback)
        [ "$PREPARE_POWER_ACK" -eq 0 ] || audio_args+=(--servo-power-disconnected)
        [ "$PREPARE_REBOOT" -eq 0 ] || audio_args+=(--reboot)
        run_audio "$audio_source" "${audio_args[@]}"
        return 0
    fi
    if [ "$MODE" = "prepare-board" ]; then
        [ "$BOARD" = "auto" ] || [ "$BOARD" = "orangepi-zero3w" ] || die "当前自动初始化仅支持 Orange Pi Zero 3W"
        [ "$OFFLINE" -eq 0 ] && [ "$DEV_MODE" -eq 0 ] || die "先解压安装包，再运行 --prepare-board"
        local prepare_args=()
        if [ "$DRY_RUN" -eq 0 ]; then
            prepare_args+=(--apply)
            [ "$PREPARE_POWER_ACK" -eq 0 ] || prepare_args+=(--servo-power-disconnected)
            [ "$PREPARE_REBOOT" -eq 0 ] || prepare_args+=(--reboot)
        else
            [ "$PREPARE_REBOOT" -eq 0 ] && [ "$PREPARE_POWER_ACK" -eq 0 ] || die "预览不能同时申请重启或确认硬件操作"
        fi
        "${ZELUX_PYTHON:-python3}" "$SCRIPT_DIR/tools/prepare-orangepi-uart.py" "${prepare_args[@]}"
        return 0
    fi
    if [ "$MODE" = "boards" ]; then
        "${ZELUX_PYTHON:-python3}" "$SCRIPT_DIR/overlay/usr/local/lib/zelux/board_profile.py" \
            --profiles "$SCRIPT_DIR/profiles/boards" --list
        return 0
    fi
    if [ "$MODE" = "pack" ]; then
        do_pack
        return 0
    fi

    [ "$(id -u)" -eq 0 ] || die "要 root：sudo $PROG"

    if [ "$MODE" = "rollback" ]; then
        local last=""
        last="$(ls -1d "$BACKUP_ROOT"/*/ 2>/dev/null | sort | tail -1 || true)"
        [ -n "$last" ] || die "没有备份可回滚（$BACKUP_ROOT 是空的）"
        last="${last%/}"
        log "回滚到：$last"
        confirm "确认把 /etc、/usr/local、/opt/zelux 恢复到 $last 的状态？" || die "已取消"
        do_rollback "$last"
        return 0
    fi

    resolve_src
    if [ -f "$SRC_ROOT/full-release.json" ]; then
        python3 "$SRC_ROOT/tools/full_release.py" --verify-package "$SRC_ROOT"
        release_prerequisites
    fi
    check_preflight
    board_check
    if [ "$WITH_D1_AUDIO" -eq 1 ]; then
        [ "$BOARD_ID" = orangepi-zero3w ] || die "D1 扬声器安装仅支持 Orange Pi Zero 3W"
        run_audio "$SRC_ROOT" --dry-run
    fi
    if [ -n "$CAMERA" ]; then
        python3 "$SRC_ROOT/tools/prepare-camera.py" --board "$BOARD_ID"
    fi

    log "版本 $VERSION    源 $SRC_ROOT"
    if [ "$DRY_RUN" -eq 1 ]; then
        prepare_power_authority
        step "DRY RUN：以下是会写入/覆盖的路径（没有真写）"
        ( cd "$SRC_OVERLAY" && find . -type f -print ) | sed 's#^\./##' | sed 's#^#/#' >&2
        printf '/etc/systemd/system/{zeluxd,zelux-fand,zelux-firstboot,zelux-update}.service\n' >&2
        printf '/usr/share/zelux/d1-audio/**\n/etc/systemd/system/zelux-hat-audio.{path,service}\n' >&2
        printf '/usr/local/sbin/zelux-board-init\n' >&2
        [ -z "$CAMERA" ] || printf '/etc/modules-load.d/zelux-camera-imx219.conf（并加载 imx219、vin_v4l2）\n' >&2
        printf '%s/releases/%s/software/**\n' "$OPT_ROOT" "$VERSION" >&2
        printf '%s/current -> releases/%s\n' "$OPT_ROOT" "$VERSION" >&2
        printf '\n会重启：zelux-fand, zeluxd（--no-restart 可跳过）\n' >&2
        printf '备份目录：%s\n' "$BACKUP" >&2
        return 0
    fi

    step "确认"
    if ! confirm "把 ZELUX $VERSION 装到这台机器（会重启 zeluxd，备份在 $BACKUP）？"; then
        die "已取消"
    fi
    if [ "$WITH_D1_AUDIO" -eq 1 ]; then run_audio "$SRC_ROOT" --ensure-deps; fi

    local robot_source="$COMPONENT_ROOT/robotd" robot_lock="$COMPONENT_ROOT/components.lock.yaml"
    if [ -d "$SRC_ROOT/robotd" ]; then
        robot_source="$SRC_ROOT/robotd"
        robot_lock="$SRC_ROOT/components.lock.yaml"
    fi
    python3 "$SCRIPT_DIR/tools/robotd_component.py" verify --source "$robot_source" --lock "$robot_lock"
    local policy_source="$(dirname -- "$robot_source")/policies"
    python3 "$SCRIPT_DIR/tools/policy_component.py" verify --source "$policy_source" --robotd "$robot_source" --lock "$robot_lock"
    if systemctl is-active --quiet robotd.service; then
        die "robotd 正在运行；请先通过现有流程安全停机并停止 robotd.service，再安装（不会自动停机或发运动指令）"
    fi
    # Initialize the shared manifest before recording robotd backup entries.
    mkdir -p "$BACKUP" "$BACKUP_ROOT"
    : > "$MANIFEST"
    chmod 700 "$BACKUP_ROOT" "$BACKUP" 2>/dev/null || true

    backup_motion_components
    backup_file /etc/zelux/board.json
    backup_file /etc/zelux/zelux.toml
    backup_file /etc/udev/rules.d/99-zelux.rules
    ROLLBACK_ARMED=1
    board_args
    migrate_audio_units
    python3 "$SRC_OVERLAY/usr/local/lib/zelux/board_profile.py" "${BOARD_ARGS[@]}" \
        --check-identity --apply --agent-template "$SRC_OVERLAY/etc/zelux/zelux.toml" \
        --robot-template "$robot_source/config/robotd.toml" >/dev/null
    python3 "$SCRIPT_DIR/tools/robotd_component.py" install --source "$robot_source" --root / --lock "$robot_lock"
    if [ -x /opt/robot/daemon/current/bin/sounds ]; then
        python3 "$SCRIPT_DIR/tools/prepare-robot-sounds.py" prepare --config /etc/robot/robotd.toml \
            --sounds /opt/robot/daemon/current/bin/sounds --receipt "$BACKUP/sounds-created.json" || warn "主控音库生成失败，机器人音效暂不可用"
    fi
    python3 "$SCRIPT_DIR/tools/policy_component.py" install --source "$policy_source" --robotd "$robot_source" --root / --lock "$robot_lock"
    if [ -f "$SRC_ROOT/full-release.json" ]; then
        python3 "$SCRIPT_DIR/tools/policy_component.py" install --source "$policy_source" --robotd "$robot_source" \
            --root / --lock "$robot_lock" --seed-default
    fi
    install_files
    if [ -n "$CAMERA" ]; then
        backup_file /etc/modules-load.d/zelux-camera-imx219.conf
        python3 "$SRC_ROOT/tools/prepare-camera.py" --board "$BOARD_ID" --apply
    fi
    apply_perms
    ensure_user
    configure_network

    prepare_power_authority
    if [ "$DO_DEPS" -eq 1 ]; then
        step "Python 依赖"
        if /usr/local/bin/zelux-deps --check >/dev/null 2>&1; then
            log "依赖已就绪"
        else
            if [ -f "$SRC_ROOT/full-release.json" ] || [ "$OFFLINE" -eq 1 ]; then
                /usr/local/bin/zelux-deps --offline || die "安装包 Python 依赖安装失败，不能当作安装成功"
            else
                /usr/local/bin/zelux-deps || die "依赖安装失败，请修复后重新安装"
            fi
        fi
    else
        log "--no-deps：跳过依赖安装"
    fi

    systemd-tmpfiles --create /etc/tmpfiles.d/zelux.conf || die "无法创建 ZELUX 运行目录和 HAT 部署请求文件"
    udevadm control --reload-rules >/dev/null 2>&1 || true
    udevadm trigger --subsystem-match=tty >/dev/null 2>&1 || true

    run_firstboot
    enable_services

    if ! verify; then
        ROLLBACK_ARMED=1
        die "健康检查没过（已自动回滚，备份见 $BACKUP）"
    fi

    if [ "$WITH_D1_AUDIO" -eq 1 ]; then run_audio "$SRC_ROOT"; fi
    if [ "$DO_RESTART" -eq 1 ]; then
        systemctl start --no-block "${HAT_AUDIO_UNITS[@]}" || die "无法启动 D1 音频部署服务"
    fi
    ROLLBACK_ARMED=0
    summary
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    main "$@"
fi
